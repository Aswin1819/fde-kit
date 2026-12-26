"""Typed connector errors. Callers catch these, never raw httpx exceptions."""

from __future__ import annotations


class ConnectorError(Exception):
    """Base class for every connector failure."""

    def __init__(
        self, message: str, *, status: int | None = None, body: str | None = None, request_id: str | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.body = body
        self.request_id = request_id


class ConfigError(ConnectorError):
    """Missing/invalid configuration (usually an env var). Never retried."""


class AuthError(ConnectorError):
    """401/403: bad or missing credentials, or insufficient scope."""


class NotFoundError(ConnectorError):
    """404."""


class ClientError(ConnectorError):
    """Other 4xx: the request is wrong; retrying will not help."""


class RateLimitedError(ConnectorError):
    """429 (or 403 with an exhausted rate-limit window) that persisted through every retry."""


class ServerError(ConnectorError):
    """5xx that persisted through every retry."""


class TransportError(ConnectorError):
    """Network-level failure (DNS, connect, timeout) after retries."""


class UnexpectedResponseError(ConnectorError):
    """A 2xx answer that is not the JSON the endpoint promised (HTML login page, proxy error)."""


class FixtureMissingError(ConnectorError):
    """Replay mode found no recorded response for this request."""


def error_for_status(status: int, message: str, **kwargs) -> ConnectorError:
    if status in (401, 403):
        return AuthError(message, status=status, **kwargs)
    if status == 404:
        return NotFoundError(message, status=status, **kwargs)
    if status == 429:
        return RateLimitedError(message, status=status, **kwargs)
    if status >= 500:
        return ServerError(message, status=status, **kwargs)
    return ClientError(message, status=status, **kwargs)
