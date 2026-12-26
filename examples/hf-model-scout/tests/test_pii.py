import pytest

from hf_model_scout.pii import (
    contains_pii,
    find_pii,
    iban_ok,
    luhn_ok,
    redact,
    redact_obj,
)

# Built by concatenation so secret scanners (and `fde-kit doctor`) don't flag test data.
FAKE_ANTHROPIC_KEY = "sk-ant-" + "api03-" + "x" * 24
FAKE_GH_TOKEN = "ghp_" + "A1b2" * 9


@pytest.mark.parametrize(
    "text,kind",
    [
        ("write to jane.doe+test@acme.co.uk today", "EMAIL"),
        ("call +1 415-555-0199 now", "PHONE"),
        ("call (020) 7946 0958", "PHONE"),
        ("card 4111 1111 1111 1111 exp 12/29", "CREDIT_CARD"),
        ("card 4111-1111-1111-1111", "CREDIT_CARD"),
        ("IBAN GB82 WEST 1234 5698 7654 32 please", "IBAN"),
        ("ssn 123-45-6789", "SSN"),
        ("from 192.168.10.254", "IP_ADDRESS"),
        (f"key={FAKE_ANTHROPIC_KEY}", "API_KEY"),
        (f"token {FAKE_GH_TOKEN}", "API_KEY"),
    ],
)
def test_detects(text, kind):
    assert kind in {m.kind for m in find_pii(text)}
    assert kind not in redact(text) or f"[{kind}]" in redact(text)


@pytest.mark.parametrize(
    "text",
    [
        "order 1234 shipped on 2026-12-24",
        "version 1.10.3 released",
        "4111 1111 1111 1112",  # fails Luhn
        "GB00 WEST 1234 5698 7654 32",  # fails mod-97
        "999.300.1.1",  # not an IPv4
        "model has 7000000000 parameters",
    ],
)
def test_no_false_positives(text):
    assert find_pii(text) == [], find_pii(text)


def test_redact_modes():
    text = "mail ana@example.com card 4111111111111111"
    assert redact(text) == "mail [EMAIL] card [CREDIT_CARD]"
    masked = redact(text, mode="mask")
    assert masked.endswith("1111") and "ana@" not in masked
    h1 = redact("ana@example.com", mode="hash", salt="s")
    assert h1 == redact("ana@example.com", mode="hash", salt="s")  # stable pseudonym
    assert h1 != redact("bob@example.com", mode="hash", salt="s")
    with pytest.raises(ValueError):
        redact(text, mode="nope")


def test_redact_obj_recurses_and_blanks_sensitive_keys():
    obj = {"note": "ping ana@example.com", "password": "hunter2", "items": [{"phone": "x"}, "ip 10.0.0.1"]}
    out = redact_obj(obj)
    assert out == {
        "note": "ping [EMAIL]",
        "password": "[REDACTED]",
        "items": [{"phone": "[REDACTED]"}, "ip [IP_ADDRESS]"],
    }


def test_checksums():
    assert luhn_ok("4111111111111111") and not luhn_ok("4111111111111112")
    assert iban_ok("DE89370400440532013000") and not iban_ok("DE00370400440532013000")


def test_overlaps_prefer_longest_and_keep_text():
    text = "a 192.168.100.200 b"
    assert redact(text) == "a [IP_ADDRESS] b"
    assert not contains_pii("nothing to see here")


@pytest.mark.parametrize(
    "secret",
    [
        "sk-proj-" + "A1b2C3d4" * 4,
        "sk_live_" + "a1B2c3D4" * 3,
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
        "Bearer abcdefghijklmnopqrstuvwxyz123456",
    ],
)
def test_common_key_formats_are_redacted(secret):
    assert secret not in redact(f"config: {secret} end")


def test_timestamps_are_not_cards():
    assert redact("created_at_ms=1700000000006") == "created_at_ms=1700000000006"
