"""Auth strategies. Secrets always come from environment variables.

A strategy only reads the env var when a request is made, so importing a
connector never fails; call ``connector.check_config()`` at startup to fail
fast with a message that names the missing variable.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass

from .errors import ConfigError

#: Header names that must never be logged or written into a fixture.
SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
        "x-auth-token",
    }
)
#: Query parameter names that must never be logged or written into a fixture.
SENSITIVE_PARAMS = frozenset({"api_key", "apikey", "key", "token", "access_token", "client_secret"})


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"Environment variable {name} is not set. Add it to .env (see .env.example).")
    return value


class Auth:
    """Base strategy: no credentials."""

    env_vars: tuple[str, ...] = ()

    def headers(self) -> dict[str, str]:
        return {}

    def params(self) -> dict[str, str]:
        return {}

    def check(self) -> None:
        for name in self.env_vars:
            require_env(name)


class NoAuth(Auth):
    pass


@dataclass
class BearerTokenEnv(Auth):
    env_var: str

    @property
    def env_vars(self) -> tuple[str, ...]:  # type: ignore[override]
        return (self.env_var,)

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {require_env(self.env_var)}"}


@dataclass
class OptionalBearerTokenEnv(Auth):
    """Sends a bearer token only if the env var is set (public APIs with higher limits when authed)."""

    env_var: str

    def headers(self) -> dict[str, str]:
        value = os.environ.get(self.env_var, "").strip()
        return {"Authorization": f"Bearer {value}"} if value else {}


@dataclass
class ApiKeyHeaderEnv(Auth):
    env_var: str
    header: str = "X-API-Key"

    @property
    def env_vars(self) -> tuple[str, ...]:  # type: ignore[override]
        return (self.env_var,)

    def headers(self) -> dict[str, str]:
        return {self.header: require_env(self.env_var)}


@dataclass
class ApiKeyQueryEnv(Auth):
    env_var: str
    param: str = "api_key"

    @property
    def env_vars(self) -> tuple[str, ...]:  # type: ignore[override]
        return (self.env_var,)

    def params(self) -> dict[str, str]:
        return {self.param: require_env(self.env_var)}


@dataclass
class BasicAuthEnv(Auth):
    user_env: str
    password_env: str

    @property
    def env_vars(self) -> tuple[str, ...]:  # type: ignore[override]
        return (self.user_env, self.password_env)

    def headers(self) -> dict[str, str]:
        raw = f"{require_env(self.user_env)}:{require_env(self.password_env)}".encode()
        return {"Authorization": "Basic " + base64.b64encode(raw).decode()}
