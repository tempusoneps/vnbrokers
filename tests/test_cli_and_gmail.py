import base64
import os
import stat
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from vnbrokers.cli import cli
from vnbrokers.config import CONFIG_DIR_ENV
from vnbrokers.dnse.gmail.get_otp import fetch_latest_otp, get_otp, load_credentials
from vnbrokers.exceptions import BrokerConfigError


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def test_get_otp_strips_html_and_ignores_css_and_year():
    html_email = """
    <html>
      <head><style>.box { width: 1200px; color: #123456; }</style></head>
      <body>
        <p>&copy; 2026 DNSE Securities</p>
        <p>Mã xác thực OTP của Quý khách là: <b>849201</b></p>
      </body>
    </html>
    """
    assert get_otp(html_email) == "849201"


def test_get_otp_avoids_year_fallback():
    text = "Copyright 2026 DNSE. Your code is 4921."
    assert get_otp(text) == "4921"


def test_load_credentials_raises_clear_error_when_missing(tmp_path):
    with pytest.raises(BrokerConfigError, match="dnse-gmail-quickstart"):
        load_credentials(
            token_path=tmp_path / "missing_token.json",
            credentials_path=tmp_path / "missing_creds.json",
        )


def test_fetch_latest_otp_skips_stale_emails_and_picks_fresh(tmp_path):
    requested_at = 1_700_000_100.0
    stale_ms = str(int((requested_at - 120) * 1000))
    fresh_ms = str(int((requested_at + 3) * 1000))

    mock_service = MagicMock()
    mock_messages = mock_service.users.return_value.messages.return_value
    mock_messages.list.return_value.execute.return_value = {
        "messages": [{"id": "old-msg"}, {"id": "new-msg"}]
    }
    mock_messages.get.return_value.execute.side_effect = [
        {
            "id": "old-msg",
            "internalDate": stale_ms,
            "payload": {"body": {"data": _b64("OTP: 111111")}},
        },
        {
            "id": "new-msg",
            "internalDate": fresh_ms,
            "payload": {"body": {"data": _b64("Mã OTP của bạn là: 654321")}},
        },
    ]

    out_path = tmp_path / "email_otp.txt"
    with (
        patch("vnbrokers.dnse.gmail.get_otp.load_credentials", return_value=MagicMock()),
        patch("vnbrokers.dnse.gmail.get_otp.build", return_value=mock_service),
    ):
        otp = fetch_latest_otp(
            output=out_path,
            requested_at=requested_at,
            wait_seconds=0,
            poll_attempts=1,
            poll_interval=0,
        )

    assert otp == "654321"
    assert out_path.read_text() == "654321"
    if os.name == "posix":
        assert stat.S_IMODE(out_path.stat().st_mode) == 0o600


def test_fetch_latest_otp_raises_when_only_stale_email_exists(tmp_path):
    requested_at = 1_700_000_100.0
    stale_ms = str(int((requested_at - 60) * 1000))

    mock_service = MagicMock()
    mock_messages = mock_service.users.return_value.messages.return_value
    mock_messages.list.return_value.execute.return_value = {"messages": [{"id": "old-msg"}]}
    mock_messages.get.return_value.execute.return_value = {
        "id": "old-msg",
        "internalDate": stale_ms,
        "payload": {"body": {"data": _b64("OTP: 111111")}},
    }

    with (
        patch("vnbrokers.dnse.gmail.get_otp.load_credentials", return_value=MagicMock()),
        patch("vnbrokers.dnse.gmail.get_otp.build", return_value=mock_service),
        pytest.raises(BrokerConfigError, match="Fresh OTP not found"),
    ):
        fetch_latest_otp(
            output=tmp_path / "email_otp.txt",
            requested_at=requested_at,
            wait_seconds=0,
            poll_attempts=1,
            poll_interval=0,
        )


def test_cli_version_and_quickstart_help():
    runner = CliRunner()
    res = runner.invoke(cli, ["--version"])
    assert res.exit_code == 0
    assert "1.2.0" in res.output

    help_res = runner.invoke(cli, ["dnse-gmail-quickstart", "--help"])
    assert help_res.exit_code == 0
    assert "token.json" in help_res.output
    assert "extracted OTP" not in help_res.output


def test_cli_entrade_token_writes_to_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "cfg"))
    runner = CliRunner()

    with patch("vnbrokers.cli.request_json", return_value={"token": "jwt-abc"}) as mock_req:
        res = runner.invoke(
            cli,
            ["token", "--broker", "entrade"],
            env={
                "VNBROKERS_USERNAME": "user1",
                "VNBROKERS_PASSWORD": "secret",
                CONFIG_DIR_ENV: str(tmp_path / "cfg"),
            },
        )

    assert res.exit_code == 0, res.output
    mock_req.assert_called_once()
    token_file = tmp_path / "cfg" / "entrade" / "jwt_token.txt"
    assert token_file.read_text() == "jwt-abc"
    if os.name == "posix":
        assert stat.S_IMODE(token_file.stat().st_mode) == 0o600


def test_cli_dnse_token_passes_gmail_token_and_saves_both_tokens(tmp_path):
    runner = CliRunner()
    out_jwt = tmp_path / "custom" / "dnse_jwt.txt"
    gmail_tok = tmp_path / "my_gmail_token.json"

    with (
        patch(
            "vnbrokers.cli.request_json",
            side_effect=[
                {"token": "dnse-jwt-1"},
                {},
                {"tradingToken": "dnse-trade-2"},
            ],
        ),
        patch("vnbrokers.dnse.gmail.get_otp.fetch_latest_otp", return_value="998877") as mock_otp,
    ):
        res = runner.invoke(
            cli,
            [
                "token",
                "--broker",
                "dnse",
                "--username",
                "user1",
                "--gmail-token",
                str(gmail_tok),
                "-o",
                str(out_jwt),
            ],
            env={"VNBROKERS_PASSWORD": "secret"},
        )

    assert res.exit_code == 0, res.output
    assert out_jwt.read_text() == "dnse-jwt-1"
    assert (out_jwt.parent / "trading_token.txt").read_text() == "dnse-trade-2"
    otp_kwargs = mock_otp.call_args.kwargs
    assert otp_kwargs["token_path"] == gmail_tok
    assert isinstance(otp_kwargs["requested_at"], float)


def test_gmail_quickstart_writes_secret_token_file(tmp_path):
    from vnbrokers.dnse.gmail.quickstart import run as quickstart_run

    creds_file = tmp_path / "credentials.json"
    creds_file.write_text("{}")
    out_token = tmp_path / "custom_gmail_token.json"

    fake_creds = MagicMock()
    fake_creds.to_json.return_value = '{"token": "abc"}'

    with patch("vnbrokers.dnse.gmail.quickstart.load_credentials", return_value=fake_creds):
        saved = quickstart_run(creds_file, out_token)

    assert saved == out_token
    assert out_token.read_text() == '{"token": "abc"}'
    if os.name == "posix":
        assert stat.S_IMODE(out_token.stat().st_mode) == 0o600
