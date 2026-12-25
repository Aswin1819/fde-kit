"""Structured logging and lightweight tracing, stdlib only.

* ``configure_logging()`` -> one JSON object per line (or readable text with
  ``LOG_FORMAT=text``), every line carries the current trace/span id, and
  messages + string fields are PII-redacted by default.
* ``span("name", **attrs)`` -> a context manager that times a unit of work,
  nests (parent/child ids), records errors, and keeps the last 1000 spans in
  ``SPAN_SINK`` so tests and the eval report can inspect them.
* If ``opentelemetry`` is installed and ``OTEL_EXPORTER_OTLP_ENDPOINT`` is
  set, each span is mirrored to an OTel span too, so the same code ships
  traces to Langfuse/Honeycomb/Datadog in the customer's environment.
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import secrets
import sys
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from .pii import redact, redact_obj

_trace_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)
_span_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("span_id", default=None)

_STD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


def current_trace_id() -> str | None:
    return _trace_id.get()


class JsonFormatter(logging.Formatter):
    def __init__(self, redact_pii: bool = True) -> None:
        super().__init__()
        self.redact_pii = redact_pii

    def _clean(self, value: Any) -> Any:
        """Redact strings, including those nested in dicts/lists passed via ``extra=``."""
        if self.redact_pii and isinstance(value, (str, dict, list, tuple)):
            return redact_obj(value)
        return value

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": self._clean(record.getMessage()),
        }
        if tid := _trace_id.get():
            payload["trace_id"] = tid
            payload["span_id"] = _span_id.get()
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                payload[key] = self._clean(value)
        if record.exc_info:
            payload["exc"] = self._clean(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


class TextFormatter(JsonFormatter):
    def format(self, record: logging.LogRecord) -> str:
        data = json.loads(super().format(record))
        head = f"{data.pop('ts')} {data.pop('level'):<7} {data.pop('logger')}: {data.pop('msg')}"
        return head + ("  " + " ".join(f"{k}={v}" for k, v in data.items()) if data else "")


def configure_logging(level: str | None = None, fmt: str | None = None, redact_pii: bool = True) -> None:
    """Idempotent. LOG_LEVEL / LOG_FORMAT env vars are the defaults."""
    level = (level or os.environ.get("LOG_LEVEL", "INFO")).upper()
    fmt = (fmt or os.environ.get("LOG_FORMAT", "json")).lower()
    root = logging.getLogger("hf_model_scout")
    root.setLevel(level)
    for h in list(root.handlers):
        if getattr(h, "_fde", False):
            root.removeHandler(h)
    handler = logging.StreamHandler(sys.stderr)
    handler._fde = True  # type: ignore[attr-defined]
    handler.setFormatter(TextFormatter(redact_pii) if fmt == "text" else JsonFormatter(redact_pii))
    root.addHandler(handler)
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"hf_model_scout.{name}")


@dataclass
class SpanRecord:
    name: str
    trace_id: str
    span_id: str
    parent_id: str | None
    start: float
    end: float | None = None
    status: str = "ok"
    error: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float | None:
        return None if self.end is None else round((self.end - self.start) * 1000, 2)

    def set(self, **attrs: Any) -> None:
        self.attributes.update(attrs)


class SpanSink:
    def __init__(self, maxlen: int = 1000) -> None:
        self.spans: deque[SpanRecord] = deque(maxlen=maxlen)

    def add(self, record: SpanRecord) -> None:
        self.spans.append(record)

    def clear(self) -> None:
        self.spans.clear()

    def named(self, name: str) -> list[SpanRecord]:
        return [s for s in self.spans if s.name == name]


SPAN_SINK = SpanSink()
_log = get_logger("trace")


def _otel_tracer():
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return None
    try:
        from opentelemetry import trace  # type: ignore
    except ImportError:
        return None
    return trace.get_tracer("hf_model_scout")


def _safe_extra(attributes: dict[str, Any]) -> dict[str, Any]:
    """Rename span attributes that clash with LogRecord fields (``module``, ``args``...).

    ``logging`` raises KeyError when ``extra`` overwrites a LogRecord attribute.
    """
    return {(f"attr_{k}" if k in _STD_ATTRS else k): v for k, v in attributes.items()}


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[SpanRecord]:
    parent = _span_id.get()
    trace_id = _trace_id.get() or secrets.token_hex(16)
    record = SpanRecord(
        name=name,
        trace_id=trace_id,
        span_id=secrets.token_hex(8),
        parent_id=parent,
        start=time.perf_counter(),
        attributes=dict(attributes),
    )
    t_token = _trace_id.set(trace_id)
    s_token = _span_id.set(record.span_id)
    tracer = _otel_tracer()
    otel_cm = (
        tracer.start_as_current_span(name, attributes={k: str(v) for k, v in attributes.items()}) if tracer else None
    )
    if otel_cm:
        otel_cm.__enter__()
    try:
        yield record
    except BaseException as exc:
        record.status = "error"
        record.error = f"{type(exc).__name__}: {redact(str(exc))[:300]}"
        raise
    finally:
        record.end = time.perf_counter()
        if otel_cm:
            otel_cm.__exit__(None, None, None)
        SPAN_SINK.add(record)
        _log.debug(
            "span",
            extra={
                "span": name,
                "duration_ms": record.duration_ms,
                "status": record.status,
                "parent_id": parent,
                **_safe_extra(record.attributes),
            },
        )
        _span_id.reset(s_token)
        _trace_id.reset(t_token)
