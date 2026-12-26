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
from .errors import ConnectorError, TransportError, UnexpectedResponseError, error_for_status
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
    """Deterministic key from the request content.

    Not the default: two deliberate identical writes (the same note twice) would share a
    key and the server would drop the second. Pass it as ``idempotency_key=`` when a
    re-run of the same job must not write twice.
    """
    raw = json.dumps([method.upper(), path, body], sort_keys=True, default=str).encode()
    return str(uuid.UUID(hashlib.sha256(raw).hexdigest()[:32]))


class RestConnector:
    #: Override in subclasses.
    name: ClassVar[str] = "rest"
    base_url: str = ""
    auth: Auth = NoAuth()
    paginator: Paginator = NoPagination()
    retry: RetryPolicy = RetryPolicy()
    timeout: float = 30.0
    requests_per_second: float | None = None
    idempotency_header: str | None = "Idempotency-Key"
    # TODO(fde): your repo URL, so the API owner can reach you.
    user_agent: str = "__SLUG__-fde/0.1 (+https://github.com/your-handle)"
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
        # One key per logical call, reused across its retries, so a retried write is applied once.
        keyed = method in _WRITE_METHODS and bool(self.idempotency_header)
        if keyed and self.idempotency_header:
            hdrs[self.idempotency_header] = idempotency_key or str(uuid.uuid4())
        # POST/PATCH without an idempotency key may already have been applied when a 5xx or
        # timeout comes back: retrying could write twice. 429 is safe (the server refused it).
        unsafe_to_replay = method in _WRITE_METHODS and not keyed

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
                    if policy.retry_transport_errors and not unsafe_to_replay and attempt < policy.max_attempts:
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

                # GitHub and others signal an exhausted rate limit with 403 + remaining=0: treat it as 429,
                # not as bad credentials.
                status = 429 if response.status_code == 403 and info.remaining == 0 else response.status_code
                retryable = status in policy.retry_statuses and (status == 429 or not unsafe_to_replay)
                if retryable and attempt < policy.max_attempts:
                    delay = self._retry_delay(status, info, attempt)
                    if delay > policy.max_delay:
                        # Retrying sooner than the server asked only burns attempts on more 429s.
                        raise error_for_status(
                            status,
                            f"{method} {_path_only(path)} -> HTTP {response.status_code}: the server asked to wait "
                            f"{delay:.0f}s, longer than RetryPolicy.max_delay ({policy.max_delay:.0f}s).",
                            request_id=response.headers.get("x-request-id"),
                        )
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
                    status,
                    f"{method} {_path_only(path)} -> HTTP {response.status_code}: {body[:200]}",
                    body=body,
                    request_id=response.headers.get("x-request-id"),
                )
        raise AssertionError("unreachable")  # pragma: no cover

    def _retry_delay(self, status: int, info: RateLimitInfo, attempt: int) -> float:
        """The server's own wait (which may exceed ``max_delay``), else capped backoff."""
        if info.retry_after is not None:
            return float(info.retry_after)
        if status == 429 and info.reset_after is not None:
            return float(info.reset_after)
        return self.retry.backoff(attempt)

    # -- helpers -------------------------------------------------------------
    def get_json(self, path: str, params: Params | None = None) -> Any:
        return _json(self.request("GET", path, params=params), "GET", path)

    def post_json(self, path: str, body: Any, *, idempotency_key: str | None = None) -> Any:
        return _json(self.request("POST", path, json_body=body, idempotency_key=idempotency_key), "POST", path)

    def paginate(
        self,
        path: str,
        params: Params | None = None,
        *,
        paginator: Paginator | None = None,
        max_pages: int | None = None,
        max_items: int | None = None,
    ) -> Iterator[Any]:
        """Yield items across pages. Always set a cap when exploring an unknown API.

        Raises ``ConnectorError`` if the server sends the walk back to a page it already
        returned (a repeated cursor or next link), or points a next link at another host,
        which would otherwise leak the auth headers there.
        """
        pager = paginator or self.paginator
        url, query = path, pager.first(params or {})
        pages = items = 0
        seen: set[tuple[str, str]] = set()
        while True:
            key = (url, repr(sorted(query.items()) if isinstance(query, Mapping) else list(query)))
            if key in seen:
                raise ConnectorError(f"Pagination loop: the server repeated the request for {_path_only(url)}.")
            seen.add(key)
            response = self.request("GET", url, params=query)
            payload = _json(response, "GET", path)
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
            next_host = httpx.URL(url).host
            if next_host and next_host != httpx.URL(self.base_url).host:
                raise ConnectorError(f"Refusing to follow a next link to another host ({next_host}).")


def _json(response: httpx.Response, method: str, path: str) -> Any:
    """The body as JSON, or UnexpectedResponseError naming what came back (an SSO page, a proxy error...)."""
    try:
        return response.json()
    except ValueError as exc:
        ctype = response.headers.get("content-type", "?").split(";")[0]
        snippet = " ".join(response.text[:120].split())
        raise UnexpectedResponseError(
            f"{method} {_path_only(path)} -> HTTP {response.status_code} but the body is not JSON ({ctype}): "
            f"{snippet!r}. A login page or proxy error usually means a wrong base_url or a network gateway.",
            status=response.status_code,
            body=response.text[:500],
            request_id=response.headers.get("x-request-id"),
        ) from exc


def _path_only(path: str) -> str:
    """Strip the query string so tokens in URLs never reach logs."""
    return path.split("?", 1)[0]
