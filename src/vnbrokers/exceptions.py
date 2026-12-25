from typing import Any


class BrokerError(Exception):
    """Base exception for all vnbrokers errors."""


class BrokerValidationError(BrokerError):
    """Raised when input parameters or broker state are invalid."""


class BrokerConfigError(BrokerError):
    """Raised when configuration, credentials, or OTP retrieval fails."""


class BrokerNetworkError(BrokerError):
    """Raised on network failures or HTTP timeouts."""


class BrokerAPIError(BrokerError):
    """Raised when a broker HTTP API returns an error or invalid payload."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        response_body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class BrokerAuthError(BrokerAPIError):
    """Raised on HTTP 401/403 authentication or authorization failures."""


class BrokerOrderError(BrokerAPIError):
    """Raised when placing or cancelling an order fails."""
