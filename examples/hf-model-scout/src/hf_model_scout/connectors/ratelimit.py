"""Rate-limit header parsing, backoff policy and a client-side throttle.

APIs signal limits in at least four incompatible ways; ``parse_rate_limit``
normalises all of them into seconds:

* ``Retry-After: 30`` or ``Retry-After: <HTTP date>`` (RFC 9110)
* ``X-RateLimit-Remaining`` / ``X-RateLimit-Reset`` (GitHub style; reset is
  an epoch timestamp *or* a delta, depending on the vendor)
* ``RateLimit-Remaining`` / ``RateLimit-Reset`` (IETF draft <= 07)
* ``RateLimit: "api";r=497;t=47`` (IETF draft 08+, structured field; used by
  Hugging Face among others)
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime

_EPOCH_CUTOFF = 1_000_000_000  # values above this are absolute epoch seconds


@dataclass
class RateLimitInfo:
    remaining: int | None = None
    reset_after: float | None = None  # seconds until the window resets
    retry_after: float | None = None  # seconds the server asked us to wait
    limit: int | None = None


def _to_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value.strip())
    except ValueError:
        return None


def _parse_retry_after(value: str | None, now: float) -> float | None:
    if not value:
        return None
    seconds = _to_float(value)
    if seconds is not None:
        return max(0.0, seconds)
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - now)
    except (TypeError, ValueError):
        return None


def _reset_to_delta(value: float | None, now: float) -> float | None:
    if value is None:
        return None
    return max(0.0, value - now) if value > _EPOCH_CUTOFF else max(0.0, value)


def parse_rate_limit(headers: Mapping[str, str], now: float | None = None) -> RateLimitInfo:
    now = time.time() if now is None else now
    h = {k.lower(): v for k, v in headers.items()}
    info = RateLimitInfo(retry_after=_parse_retry_after(h.get("retry-after"), now))

    structured = h.get("ratelimit")
    if structured and ";" in structured:
        r = re.search(r"(?:^|;)\s*r=(\d+)", structured)
        t = re.search(r"(?:^|;)\s*t=(\d+)", structured)
        if r:
            info.remaining = int(r.group(1))
        if t:
            info.reset_after = float(t.group(1))
        q = re.search(r"q=(\d+)", h.get("ratelimit-policy", ""))
        if q:
            info.limit = int(q.group(1))
        return info

    for prefix in ("x-ratelimit-", "ratelimit-"):
        rem = _to_float(h.get(prefix + "remaining"))
        if rem is not None:
            info.remaining = int(rem)
            info.reset_after = _reset_to_delta(_to_float(h.get(prefix + "reset")), now)
            lim = _to_float(h.get(prefix + "limit"))
            info.limit = int(lim) if lim is not None else None
            break
    return info


@dataclass
class RetryPolicy:
    max_attempts: int = 5
    base_delay: float = 0.5
    max_delay: float = 30.0
    retry_statuses: frozenset[int] = field(default_factory=lambda: frozenset({408, 425, 429, 500, 502, 503, 504}))
    retry_transport_errors: bool = True
    jitter: bool = True

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("RetryPolicy.max_attempts must be at least 1 (1 means no retries).")

    def backoff(self, attempt: int, rng: Callable[[], float] = random.random) -> float:
        """Delay before retry number ``attempt`` (1-based). Full jitter by default."""
        cap = min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))
        return cap * rng() if self.jitter else cap


class Throttle:
    """Spaces requests to at most ``rps`` per second and honours server blocks."""

    def __init__(
        self,
        rps: float | None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval = 1.0 / rps if rps else 0.0
        self.clock = clock
        self.sleep = sleep
        self._last = float("-inf")
        self._blocked_until = float("-inf")

    def block_for(self, seconds: float) -> None:
        self._blocked_until = max(self._blocked_until, self.clock() + seconds)

    def wait(self) -> float:
        now = self.clock()
        target = max(self._last + self.min_interval, self._blocked_until)
        waited = 0.0
        if target > now:
            waited = target - now
            self.sleep(waited)
        self._last = self.clock()
        return waited
