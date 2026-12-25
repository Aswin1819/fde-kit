"""RestConnector: the one base class every customer integration subclasses.

What you get by subclassing (set class attributes, write thin methods):

* auth from env vars (``auth = BearerTokenEnv("ACME_TOKEN")``)
* retries with exponential backoff + full jitter on 408/425/429/5xx and
  network errors, honouring ``Retry-After`` and rate-limit reset headers
* a client-side throttle (``requests_per_second``) and a proactive pause when
  the server says the window is exhausted (``remaining == 0``)
* idempotency keys on POST/PATCH, stable across retries, so a retried write
  is not applied twice (if the API honours the header)
* pagination via a pluggable strategy (``paginate()`` yields items)
* recorded-fixture record/replay for offline tests (``FDE_FIXTURES``)
* a trace span + structured log line per attempt, with secrets never logged
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar

import httpx

from ..observability import get_logger, span
from .auth import Auth, NoAuth
from .errors import ConnectorError, TransportError, error_for_status
from .fixtures import FixtureMode, FixtureTransport
from .pagination import NoPagination, Paginator
from .ratelimit import RateLimitInfo, RetryPolicy, Throttle, parse_rate_limit

log = get_logger("connector")

_WRITE_METHODS = frozenset({"POST", "PATCH"})
#: Query params: a dict, or a list of (key, value) pairs when a key repeats (``filter=a&filter=b``).
Params = Mapping[str, Any] | Sequence[tuple[str, Any]]


def merge_params(params: Params | None, extra: Mapping[str, Any]) -> list[tuple[str, Any]]:
    items = list(params.items()) if isinstance(params, Mapping) else list(params or [])
    return items + list(extra.items())


DEFAULT_FIXTURE_DIR = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "cassettes"


def derive_idempotency_key(method: str, path: str, body: Any) -> str:
    """Deterministic key from the request content: the same logical write gets the same key."""
    raw = json.dumps([method.upper(), path, body], sort_keys=True, default=str).encode()
    return str(uuid.UUID(hashlib.sha256(raw).hexdigest()[:32]))


class RestConnector:
    #: Override in subclasses.
    name: ClassVar[str] = "rest"
    base_url: ClassVar[str] = ""
    auth: Auth = NoAuth()
    paginator: Paginator = NoPagination()
    retry: RetryPolicy = RetryPolicy()
    timeout: float = 30.0
    requests_per_second: float | None = None
    idempotency_header: str | None = "Idempotency-Key"
    user_agent: str = "hugging-face-hub-fde/0.1 (+https://github.com/your-handle/hugging-face-hub-fde)"
    #: Query params that should not affect fixture matching (timestamps, nonces).
    fixture_ignore_params: tuple[str, ...] = ()

    def __init__(
        self,
        *,
        base_url: str | None = None,
        auth: Auth | None = None,
        transport: httpx.BaseTransport | None = None,
        fixture_mode: str | None = None,
        fixtures_dir: str | Path | None = None,
        retry: RetryPolicy | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_url = base_url or self.base_url
        if not self.base_url:
            raise ConnectorError(f"{type(self).__name__} needs a base_url.")
        if auth is not None:
            self.auth = auth
        if retry is not None:
            self.retry = retry
        self.sleep = sleep
        self.throttle = Throttle(self.requests_per_second, clock=clock, sleep=sleep)
        self.last_rate_limit = RateLimitInfo()
        self.request_count = 0

        mode = FixtureMode(fixture_mode or os.environ.get("FDE_FIXTURES", "off"))
        self.fixture_transport: FixtureTransport | None = None
        if mode is not FixtureMode.OFF:
            self.fixture_transport = FixtureTransport(
                fixtures_dir or DEFAULT_FIXTURE_DIR,
                mode,
                inner=transport,
                ignore_params=self.fixture_ignore_params,
            )
            self.fixture_transport.before_network = self.throttle.wait
            transport = self.fixture_transport
        self._client = httpx.Client(
            base_url=self.base_url,
            transport=transport,
            timeout=self.timeout,
            headers={"User-Agent": self.user_agent, "Accept": "application/json"},
        )

    # -- lifecycle ---------------------------------------------------------
    def check_config(self) -> None:
        """Raise ConfigError now if a required env var is missing."""
        self.auth.check()

    def close(self) -> None:
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- core request loop -------------------------------------------------
    def request(
        self,
        method: str,
        path: str,
        *,
        params: Params | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> httpx.Response:
        method = method.upper()
        hdrs = {**self.auth.headers(), **(headers or {})}
        query = merge_params(params, self.auth.params())
        if method in _WRITE_METHODS and self.idempotency_header:
            hdrs[self.idempotency_header] = idempotency_key or derive_idempotency_key(method, path, json_body)

        policy = self.retry
        for attempt in range(1, policy.max_attempts + 1):
            if self.fixture_transport is None:  # with fixtures, the transport throttles real calls only
                self.throttle.wait()
            with span(
                "connector.request", connector=self.name, method=method, path=_path_only(path), attempt=attempt
            ) as sp:
                started = time.perf_counter()
                try:
                    self.request_count += 1
                    response = self._client.request(method, path, params=query or None, json=json_body, headers=hdrs)
                except httpx.TransportError as exc:  # includes timeouts
                    sp.set(error=type(exc).__name__)
                    if policy.retry_transport_errors and attempt < policy.max_attempts:
                        delay = policy.backoff(attempt)
                        log.warning(
                            "transport error, retrying",
                            extra={
                                "connector": self.name,
                                "attempt": attempt,
                                "delay_s": round(delay, 3),
                                "error": type(exc).__name__,
                            },
                        )
                        self.sleep(delay)
                        continue
                    raise TransportError(f"{method} {_path_only(path)} failed: {exc}") from exc

                elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
                info = parse_rate_limit(response.headers)
                self.last_rate_limit = info
                sp.set(status=response.status_code, latency_ms=elapsed_ms, rl_remaining=info.remaining)

                if response.status_code < 400:
                    if info.remaining == 0 and info.reset_after:
                        # Window exhausted: pause before the *next* call instead of eating a 429.
                        self.throttle.block_for(min(info.reset_after, policy.max_delay))
                    return response

                retryable = response.status_code in policy.retry_statuses
                if retryable and attempt < policy.max_attempts:
                    delay = self._retry_delay(response.status_code, info, attempt)
                    log.warning(
                        "retryable status",
                        extra={
                            "connector": self.name,
                            "status": response.status_code,
                            "attempt": attempt,
                            "delay_s": round(delay, 3),
                        },
                    )
                    self.sleep(delay)
                    continue

                body = response.text[:500]
                raise error_for_status(
                    response.status_code,
                    f"{method} {_path_only(path)} -> HTTP {response.status_code}: {body[:200]}",
                    body=body,
                    request_id=response.headers.get("x-request-id"),
                )
        raise AssertionError("unreachable")  # pragma: no cover

    def _retry_delay(self, status: int, info: RateLimitInfo, attempt: int) -> float:
        if info.retry_after is not None:
            delay = info.retry_after
        elif status == 429 and info.reset_after is not None:
            delay = info.reset_after
        else:
            delay = self.retry.backoff(attempt)
        return min(delay, self.retry.max_delay)

    # -- helpers -------------------------------------------------------------
    def get_json(self, path: str, params: Params | None = None) -> Any:
        return self.request("GET", path, params=params).json()

    def post_json(self, path: str, body: Any, *, idempotency_key: str | None = None) -> Any:
        return self.request("POST", path, json_body=body, idempotency_key=idempotency_key).json()

    def paginate(
        self,
        path: str,
        params: Params | None = None,
        *,
        paginator: Paginator | None = None,
        max_pages: int | None = None,
        max_items: int | None = None,
    ) -> Iterator[Any]:
        """Yield items across pages. Always set a cap when exploring an unknown API."""
        pager = paginator or self.paginator
        url, query = path, pager.first(params or {})
        pages = items = 0
        while True:
            response = self.request("GET", url, params=query)
            payload = response.json()
            for item in pager.items(payload):
                yield item
                items += 1
                if max_items is not None and items >= max_items:
                    return
            pages += 1
            if max_pages is not None and pages >= max_pages:
                return
            nxt = pager.next(response, url, query, payload)
            if nxt is None:
                return
            url, query = nxt


def _path_only(path: str) -> str:
    """Strip the query string so tokens in URLs never reach logs."""
    return path.split("?", 1)[0]
