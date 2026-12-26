import json
import logging

import pytest

from hf_model_scout.observability import (
    SPAN_SINK,
    JsonFormatter,
    configure_logging,
    current_trace_id,
    get_logger,
    span,
)


def test_spans_nest_and_share_trace_id():
    with span("outer", a=1) as outer:
        with span("inner") as inner:
            assert current_trace_id() == outer.trace_id
        assert inner.parent_id == outer.span_id and inner.trace_id == outer.trace_id
    assert current_trace_id() is None
    assert [s.name for s in SPAN_SINK.spans] == ["inner", "outer"]
    assert outer.duration_ms is not None and outer.duration_ms >= 0


def test_span_records_errors_without_pii():
    with pytest.raises(ValueError), span("boom"):
        raise ValueError("bad input from ana@example.com")
    rec = SPAN_SINK.named("boom")[0]
    assert rec.status == "error" and "ana@example.com" not in rec.error and "[EMAIL]" in rec.error


def test_json_log_lines_carry_trace_and_redact(capsys):
    configure_logging(level="INFO", fmt="json")
    log = get_logger("test")
    with span("req") as sp:
        log.info("user ana@example.com logged in", extra={"customer_phone": "+1 415-555-0199", "n": 3})
    line = capsys.readouterr().err.strip().splitlines()[-1]
    data = json.loads(line)
    assert data["trace_id"] == sp.trace_id
    assert data["msg"] == "user [EMAIL] logged in"
    assert data["customer_phone"] == "[PHONE]" and data["n"] == 3


def test_formatter_can_disable_redaction():
    rec = logging.LogRecord("x", logging.INFO, "", 0, "ana@example.com", None, None)
    assert json.loads(JsonFormatter(redact_pii=False).format(rec))["msg"] == "ana@example.com"


def test_nested_extra_is_redacted():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "msg", None, None)
    record.params = {"email": "jane@acme.io", "note": "call +1 415-555-0199"}
    out = json.loads(JsonFormatter().format(record))
    assert "jane@acme.io" not in json.dumps(out) and "415-555-0199" not in json.dumps(out)


def test_span_attributes_named_like_logrecord_fields_do_not_crash(caplog):
    with caplog.at_level(logging.DEBUG), span("x", module="billing", args="a"):
        pass
