"""Recorded-fixture testing: record real HTTP responses once, replay offline forever.

Modes (``FDE_FIXTURES`` env var or ``fixture_mode=`` argument):

* ``off``    - normal network calls (production default)
* ``record`` - call the real API and save every response as JSON
* ``replay`` - serve saved responses; a request with no recording raises
               ``FixtureMissingError`` (so tests never touch the network)
* ``auto``   - replay if recorded, otherwise record

Each request maps to one file named from method, host, path and a hash of the
sorted query + body. Credentials are stripped before anything touches disk:
sensitive headers are dropped and sensitive query params are replaced with
``REDACTED`` (and excluded from the hash, so recordings made with one key
replay with another).
"""

from __future__ import annotations

import base64
import enum
import hashlib
import json
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from ..pii import SENSITIVE_KEYS
from .auth import SENSITIVE_HEADERS, SENSITIVE_PARAMS
from .errors import FixtureMissingError

# Headers that describe the wire encoding of the original body; the stored
# body is already decoded, so replaying them would corrupt the response.
_DROP_RESPONSE_HEADERS = frozenset({"content-encoding", "content-length", "transfer-encoding", "connection"})


def _scrub(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: ("REDACTED" if str(k).lower() in SENSITIVE_KEYS else _scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


def scrub_body(text: str) -> str:
    """Replace values under sensitive JSON keys (tokens, passwords, emails...) before a body is committed.

    Only JSON bodies are scrubbed, and only by key, so recorded data stays realistic.
    Review new cassettes for customer data the keys do not cover before committing them.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return text
    scrubbed = _scrub(data)
    return text if scrubbed == data else json.dumps(scrubbed, ensure_ascii=False)


class FixtureMode(enum.StrEnum):
    OFF = "off"
    RECORD = "record"
    REPLAY = "replay"
    AUTO = "auto"


def _clean_params(url: httpx.URL, ignore: Iterable[str]) -> list[tuple[str, str]]:
    ignore = {p.lower() for p in ignore}
    out = []
    for key, value in url.params.multi_items():
        k = key.lower()
        if k in ignore:
            continue
        out.append((key, "REDACTED" if k in SENSITIVE_PARAMS else value))
    return sorted(out)


def request_key(request: httpx.Request, ignore_params: Iterable[str] = ()) -> str:
    params = [(k, v) for k, v in _clean_params(request.url, ignore_params) if v != "REDACTED"]
    digest = hashlib.sha256()
    digest.update(request.method.encode())
    digest.update(request.url.host.encode())
    digest.update(request.url.path.encode())
    digest.update(urlencode(params).encode())
    digest.update(request.content or b"")
    slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{request.url.host}{request.url.path}").strip("_")[:80]
    return f"{request.method}_{slug}_{digest.hexdigest()[:12]}"


def _safe_url(request: httpx.Request, ignore_params: Iterable[str]) -> str:
    query = urlencode(_clean_params(request.url, ()))
    base = f"{request.url.scheme}://{request.url.host}{request.url.path}"
    return f"{base}?{query}" if query else base


class FixtureTransport(httpx.BaseTransport):
    def __init__(
        self,
        cassette_dir: str | Path,
        mode: FixtureMode | str = FixtureMode.REPLAY,
        inner: httpx.BaseTransport | None = None,
        ignore_params: Iterable[str] = (),
    ) -> None:
        self.cassette_dir = Path(cassette_dir)
        self.mode = FixtureMode(mode)
        self._inner = inner  # built lazily: creating an SSL context costs ~0.5 s, wasted on pure replay
        self.ignore_params = tuple(ignore_params)
        self.hits: list[str] = []  # keys served, useful in tests
        #: Called right before a request really goes to the network (the connector's throttle),
        #: so replayed fixtures are served instantly.
        self.before_network: Callable[[], object] | None = None

    @property
    def inner(self) -> httpx.BaseTransport:
        if self._inner is None:
            self._inner = httpx.HTTPTransport()
        return self._inner

    def close(self) -> None:
        if self._inner is not None:
            self._inner.close()

    def path_for(self, request: httpx.Request) -> Path:
        return self.cassette_dir / f"{request_key(request, self.ignore_params)}.json"

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = self.path_for(request)
        if self.mode in (FixtureMode.REPLAY, FixtureMode.AUTO) and path.exists():
            self.hits.append(path.stem)
            return self._load(path, request)
        if self.mode == FixtureMode.REPLAY:
            raise FixtureMissingError(
                f"No recorded fixture for {request.method} {_safe_url(request, self.ignore_params)} "
                f"(expected {path.name}). Re-run with FDE_FIXTURES=record against the real API."
            )
        if self.before_network:
            self.before_network()
        response = self.inner.handle_request(request)
        response.read()
        self._save(path, request, response)
        return httpx.Response(
            response.status_code,
            headers=self._clean_headers(response.headers),
            content=response.content,
            request=request,
        )

    @staticmethod
    def _clean_headers(headers: httpx.Headers) -> dict[str, str]:
        return {
            k: v
            for k, v in headers.items()
            if k.lower() not in SENSITIVE_HEADERS and k.lower() not in _DROP_RESPONSE_HEADERS
        }

    def _save(self, path: Path, request: httpx.Request, response: httpx.Response) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            body: dict = {"text": scrub_body(response.content.decode("utf-8"))}
        except UnicodeDecodeError:
            body = {"base64": base64.b64encode(response.content).decode()}
        record = {
            "request": {"method": request.method, "url": _safe_url(request, self.ignore_params)},
            "response": {"status": response.status_code, "headers": self._clean_headers(response.headers), **body},
        }
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    @staticmethod
    def _load(path: Path, request: httpx.Request) -> httpx.Response:
        record = json.loads(path.read_text(encoding="utf-8"))["response"]
        content = base64.b64decode(record["base64"]) if "base64" in record else record.get("text", "").encode("utf-8")
        return httpx.Response(record["status"], headers=record.get("headers", {}), content=content, request=request)
