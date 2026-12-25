import base64
import html
import logging
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from vnbrokers.config import (
    default_dnse_auth_dir,
    default_gmail_credentials_path,
    default_gmail_token_path,
    write_secret_file,
)
from vnbrokers.exceptions import BrokerConfigError

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
DNSE_OTP_SENDER = "noreply@mail.dnse.com.vn"

_STYLE_SCRIPT_RE = re.compile(r"<(style|script)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CONTEXT_OTP_RE = re.compile(
    r"(?:mã\s*(?:xác\s*thực|otp)|otp|verification\s*code|passcode|code)\s*[:\-]?\s*(\d{4,8})\b",
    re.IGNORECASE,
)
_SIX_DIGIT_RE = re.compile(r"\b(\d{6})\b")
_GENERIC_OTP_RE = re.compile(r"\b(\d{4,8})\b")


def _strip_html(text: str) -> str:
    cleaned = _STYLE_SCRIPT_RE.sub(" ", text)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    return html.unescape(cleaned)


def get_otp(message_body: str) -> str | None:
    """Extract an OTP code from email text/HTML while avoiding CSS/HTML noise and year numbers."""
    if not message_body:
        return None

    cleaned = _strip_html(message_body)

    context_match = _CONTEXT_OTP_RE.search(cleaned)
    if context_match:
        return context_match.group(1)

    six_digit_match = _SIX_DIGIT_RE.search(cleaned)
    if six_digit_match:
        return six_digit_match.group(1)

    candidates = _GENERIC_OTP_RE.findall(cleaned)
    if not candidates:
        return None

    non_years = [c for c in candidates if not (len(c) == 4 and 2000 <= int(c) <= 2099)]
    return non_years[0] if non_years else candidates[0]


def load_credentials(
    token_path: Path | None = None,
    credentials_path: Path | None = None,
) -> Credentials:
    resolved_token = (token_path or default_gmail_token_path()).expanduser()
    creds = None

    if resolved_token.exists():
        creds = Credentials.from_authorized_user_file(str(resolved_token), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        write_secret_file(resolved_token, creds.to_json())
        return creds

    resolved_creds = (credentials_path or default_gmail_credentials_path()).expanduser()
    if not resolved_creds.exists():
        raise BrokerConfigError(
            f"Gmail token not found or expired at {resolved_token}, and credentials file "
            f"does not exist at {resolved_creds}. Run "
            "'vnbrokers dnse-gmail-quickstart --credentials <path>' first."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(resolved_creds), SCOPES)
    creds = flow.run_local_server(port=0)
    write_secret_file(resolved_token, creds.to_json())
    return creds


def decode_message_part(part: dict[str, Any]) -> str | None:
    body = part.get("body", {}).get("data", "")
    if not body:
        return None
    padding = "=" * (-len(body) % 4)
    return base64.urlsafe_b64decode(body + padding).decode("utf-8", errors="ignore")


def iter_message_texts(payload: dict[str, Any]) -> Iterator[str]:
    direct = decode_message_part(payload)
    if direct:
        yield direct

    for part in payload.get("parts", []):
        decoded = decode_message_part(part)
        if decoded:
            yield decoded

        nested = part.get("parts", [])
        if nested:
            yield from iter_message_texts({"parts": nested})

    snippet = payload.get("snippet")
    if snippet:
        yield snippet


def _extract_otp_from_message(msg: dict[str, Any]) -> str | None:
    payload = msg.get("payload", {})
    for content in iter_message_texts(payload):
        otp = get_otp(content)
        if otp:
            return otp

    snippet = msg.get("snippet")
    if snippet:
        return get_otp(snippet)
    return None


def fetch_latest_otp(
    output: Path | None = None,
    token_path: Path | None = None,
    credentials_path: Path | None = None,
    requested_at: float | None = None,
    wait_seconds: int = 5,
    poll_attempts: int = 12,
    poll_interval: int = 5,
    clock_skew_seconds: int = 5,
) -> str:
    """Poll Gmail for a DNSE OTP email received after ``requested_at``."""
    creds = load_credentials(token_path=token_path, credentials_path=credentials_path)
    cutoff_ts = requested_at if requested_at is not None else time.time()
    min_internal_date_ms = int((cutoff_ts - clock_skew_seconds) * 1000)
    after_epoch = max(0, int(cutoff_ts) - 60)

    target_path = (output or (default_dnse_auth_dir() / "email_otp.txt")).expanduser()

    try:
        service = build("gmail", "v1", credentials=creds)
        if wait_seconds > 0:
            time.sleep(wait_seconds)

        otp: str | None = None
        query = f"from:{DNSE_OTP_SENDER} after:{after_epoch}"

        for attempt in range(max(1, poll_attempts)):
            result = (
                service.users()
                .messages()
                .list(userId="me", q=query, maxResults=5)
                .execute()
            )
            messages = result.get("messages", [])
            for item in messages:
                msg = (
                    service.users()
                    .messages()
                    .get(userId="me", id=item["id"])
                    .execute()
                )
                internal_date_ms = int(msg.get("internalDate", 0))
                if internal_date_ms < min_internal_date_ms:
                    logger.debug(
                        "Skipping stale OTP email id=%s internalDate=%s < cutoff=%s",
                        item["id"],
                        internal_date_ms,
                        min_internal_date_ms,
                    )
                    continue

                otp = _extract_otp_from_message(msg)
                if otp:
                    break

            if otp:
                break

            if attempt < poll_attempts - 1:
                time.sleep(poll_interval)

        if not otp:
            raise BrokerConfigError(
                "Fresh OTP not found in Gmail after polling; check that DNSE sent the email."
            )

        write_secret_file(target_path, otp)
        logger.info("DNSE OTP saved to %s", target_path)
        return otp

    except HttpError as error:
        raise BrokerConfigError(f"Gmail API error: {error}") from error
