import logging
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from vnbrokers.exceptions import (
    BrokerAPIError,
    BrokerAuthError,
    BrokerNetworkError,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 15.0
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Content-Type": "application/json",
}

# Only retry idempotent read methods; never auto-retry POST/PATCH/DELETE orders.
IDEMPOTENT_RETRY_METHODS = frozenset(["GET", "HEAD", "OPTIONS"])
RETRY_STATUS_CODES = (429, 500, 502, 503, 504)


def create_session(
    max_retries: int = 3,
    backoff_factor: float = 0.5,
) -> requests.Session:
    """Create a requests.Session with retries strictly limited to idempotent GET/HEAD/OPTIONS."""
    session = requests.Session()
    retry = Retry(
        total=max_retries,
        connect=max_retries,
        read=max_retries,
        status=max_retries,
        backoff_factor=backoff_factor,
        status_forcelist=RETRY_STATUS_CODES,
        allowed_methods=IDEMPOTENT_RETRY_METHODS,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def safe_json(response: requests.Response) -> Any:
    """Parse JSON body if valid; otherwise return raw text."""
    try:
        return response.json()
    except ValueError:
        return response.text


def request_json(
    session: requests.Session,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    expect_json: bool = True,
    error_cls: type[BrokerAPIError] = BrokerAPIError,
) -> Any:
    """Execute an HTTP request with timeout, status validation, and safe JSON decoding."""
    merged_headers = {**DEFAULT_HEADERS, **(headers or {})}
    try:
        response = session.request(
            method=method,
            url=url,
            headers=merged_headers,
            params=params,
            json=json,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        logger.error("HTTP %s %s failed: %s", method, url, exc)
        raise BrokerNetworkError(f"HTTP {method} {url} failed: {exc}") from exc

    body = safe_json(response)

    if response.status_code in (401, 403):
        logger.error("Auth error %s on %s %s", response.status_code, method, url)
        raise BrokerAuthError(
            f"Authentication failed ({response.status_code}) for {method} {url}: {body}",
            status_code=response.status_code,
            response_body=body,
        )

    if not (200 <= response.status_code < 300):
        logger.error("HTTP %s error on %s %s: %s", response.status_code, method, url, body)
        raise error_cls(
            f"HTTP {response.status_code} for {method} {url}: {body}",
            status_code=response.status_code,
            response_body=body,
        )

    if not expect_json:
        return body

    if not response.content:
        return {}

    try:
        return response.json()
    except ValueError as exc:
        logger.error("Invalid JSON response from %s %s: %s", method, url, response.text[:200])
        raise error_cls(
            f"Invalid JSON response from {method} {url}",
            status_code=response.status_code,
            response_body=response.text,
        ) from exc
