import os
import stat
from unittest.mock import MagicMock

import pytest
import requests

import vnbrokers
from vnbrokers.config import (
    CONFIG_DIR_ENV,
    GMAIL_TOKEN_ENV,
    default_dnse_auth_dir,
    default_gmail_token_path,
    get_config_dir,
    write_secret_file,
)
from vnbrokers.exceptions import (
    BrokerAPIError,
    BrokerAuthError,
    BrokerNetworkError,
    BrokerOrderError,
)
from vnbrokers.http import DEFAULT_TIMEOUT, create_session, request_json


def _make_response(status_code: int = 200, json_data=None, text: str = "") -> MagicMock:
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    if json_data is not None:
        resp.json.return_value = json_data
        resp.content = b"{}"
        resp.text = str(json_data)
    else:
        resp.json.side_effect = ValueError("not json")
        resp.content = text.encode("utf-8")
        resp.text = text
    return resp


def test_version():
    assert vnbrokers.__version__ == "1.2.0"


def test_create_session_only_retries_idempotent_methods():
    session = create_session()
    try:
        adapter = session.get_adapter("https://services.entrade.com.vn")
        allowed = adapter.max_retries.allowed_methods
        assert "GET" in allowed
        assert "HEAD" in allowed
        assert "OPTIONS" in allowed
        assert "POST" not in allowed
        assert "PATCH" not in allowed
        assert "DELETE" not in allowed
    finally:
        session.close()


def test_request_json_success_sets_timeout_and_content_type():
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _make_response(200, {"ok": True})

    result = request_json(session, "POST", "https://example.com/order", json={"a": 1})

    assert result == {"ok": True}
    _, kwargs = session.request.call_args
    assert kwargs["timeout"] == DEFAULT_TIMEOUT
    assert kwargs["headers"]["Content-Type"] == "application/json"
    assert "ContentType" not in kwargs["headers"]


def test_request_json_raises_auth_error_on_401():
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _make_response(401, {"message": "Unauthorized"})

    with pytest.raises(BrokerAuthError) as exc_info:
        request_json(session, "GET", "https://example.com/deals")

    assert exc_info.value.status_code == 401


def test_request_json_handles_non_json_502_html():
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _make_response(502, text="<html>Bad Gateway</html>")

    with pytest.raises(BrokerOrderError) as exc_info:
        request_json(session, "POST", "https://example.com/orders", error_cls=BrokerOrderError)

    assert exc_info.value.status_code == 502
    assert "Bad Gateway" in exc_info.value.response_body


def test_request_json_raises_network_error_on_timeout():
    session = MagicMock(spec=requests.Session)
    session.request.side_effect = requests.Timeout("timed out")

    with pytest.raises(BrokerNetworkError):
        request_json(session, "GET", "https://example.com/deals", timeout=3.0)


def test_request_json_raises_on_invalid_json_200():
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _make_response(200, text="<html>not json</html>")

    with pytest.raises(BrokerAPIError):
        request_json(session, "GET", "https://example.com/deals")


def test_config_dir_and_secret_file_permissions(tmp_path, monkeypatch):
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "cfg"))
    monkeypatch.delenv(GMAIL_TOKEN_ENV, raising=False)

    assert get_config_dir() == tmp_path / "cfg"
    assert default_dnse_auth_dir() == tmp_path / "cfg" / "dnse"
    assert default_gmail_token_path() == tmp_path / "cfg" / "dnse" / "gmail_token.json"

    secret_file = tmp_path / "cfg" / "dnse" / "jwt_token.txt"
    write_secret_file(secret_file, "secret-jwt")

    assert secret_file.read_text() == "secret-jwt"
    if os.name == "posix":
        mode = stat.S_IMODE(secret_file.stat().st_mode)
        assert mode == 0o600
