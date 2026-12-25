"""PII redaction: find and replace personal data before it is logged or sent to an LLM.

Regex + checksum detectors, no ML, no network. That makes it fast,
deterministic and testable, and honest about its limits: it catches
structured identifiers (emails, phones, cards, IBANs, SSNs, IPs, API keys),
not names or street addresses. For those, add a NER model (e.g. Presidio)
behind the same ``find_pii`` interface; see fde-kit's docs/LEARNING.md.

    >>> redact("Mail jane.doe@acme.io or call +1 415-555-0199")
    'Mail [EMAIL] or call [PHONE]'
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PIIMatch:
    kind: str
    start: int
    end: int
    value: str


def luhn_ok(number: str) -> bool:
    """Card-number check: 13-19 digits, a real issuer prefix (2-6), valid Luhn checksum.

    The prefix check keeps Luhn-valid IDs and millisecond timestamps (which start
    with 1) from being redacted as cards.
    """
    digits = [int(c) for c in number if c.isdigit()]
    if not 13 <= len(digits) <= 19 or digits[0] not in (2, 3, 4, 5, 6):
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def iban_ok(value: str) -> bool:
    s = re.sub(r"\s+", "", value).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    rearranged = s[4:] + s[:4]
    numeric = "".join(str(int(c, 36)) for c in rearranged)
    return int(numeric) % 97 == 1


def _ipv4_ok(value: str) -> bool:
    return all(0 <= int(p) <= 255 for p in value.split("."))


# Order matters only for documentation; overlaps are resolved by span length.
_DETECTORS: list[tuple[str, re.Pattern[str], Callable[[str], bool] | None]] = [
    (
        "API_KEY",
        re.compile(
            r"\b(?:sk-ant-[A-Za-z0-9_\-]{16,}|sk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,}"
            r"|(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}"
            r"|hf_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9\-]{10,}"
            r"|eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})"
            r"|(?i:\bbearer)\s+[A-Za-z0-9._~+/\-]{16,}=*"
        ),
        None,
    ),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), None),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ \-]?){12,18}\d\b"), luhn_ok),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b"), iban_ok),
    ("SSN", re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"), None),
    # Phones: +country-code forms, "(area) xxx xxxx" forms, and NANP 415-555-0199. Bare digit
    # groups separated by spaces are NOT phones (that's how card/IBAN fragments look).
    (
        "PHONE",
        re.compile(
            r"(?<![\w+])(?<!\d[ .\-])(?:"
            r"\+\d{1,3}[ .\-]?(?:\(?\d{1,4}\)?[ .\-]?){1,4}\d{2,4}"
            r"|\(\d{2,4}\)[ .\-]?\d{3,4}[ .\-]?\d{3,4}"
            r"|\d{3}[.\-]\d{3}[.\-]\d{4}"
            r")(?![ .\-]?\d)"
        ),
        lambda v: 8 <= sum(c.isdigit() for c in v) <= 15,
    ),
    ("IP_ADDRESS", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), _ipv4_ok),
]

#: Dict keys whose values are always redacted by ``redact_obj``, whatever they contain.
SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "authorization",
        "ssn",
        "credit_card",
        "card_number",
        "email",
        "phone",
        "dob",
        "date_of_birth",
    }
)


def find_pii(text: str, kinds: Iterable[str] | None = None) -> list[PIIMatch]:
    """Return non-overlapping matches, preferring the longest span when detectors overlap."""
    wanted = set(kinds) if kinds else None
    candidates: list[PIIMatch] = []
    for kind, pattern, validator in _DETECTORS:
        if wanted and kind not in wanted:
            continue
        for m in pattern.finditer(text):
            value = m.group(0)
            if validator is None or validator(value):
                candidates.append(PIIMatch(kind, m.start(), m.end(), value))
    candidates.sort(key=lambda c: (c.start, -(c.end - c.start)))
    result: list[PIIMatch] = []
    last_end = -1
    for cand in candidates:
        if cand.start >= last_end:
            result.append(cand)
            last_end = cand.end
        elif (
            result and (cand.end - cand.start) > (result[-1].end - result[-1].start) and cand.start == result[-1].start
        ):
            result[-1] = cand
            last_end = cand.end
    return result


def _replacement(match: PIIMatch, mode: str, salt: str) -> str:
    if mode == "tag":
        return f"[{match.kind}]"
    if mode == "mask":
        keep = match.value[-4:] if match.kind in {"CREDIT_CARD", "IBAN", "PHONE"} else ""
        return "*" * max(4, len(match.value) - len(keep)) + keep
    if mode == "hash":
        digest = hashlib.sha256((salt + match.value).encode()).hexdigest()[:10]
        return f"[{match.kind}:{digest}]"
    raise ValueError(f"Unknown redaction mode {mode!r} (use tag, mask or hash)")


def redact(text: str, *, mode: str = "tag", kinds: Iterable[str] | None = None, salt: str = "") -> str:
    """Replace PII in ``text``.

    mode="tag"  -> "[EMAIL]"           (default; best for LLM prompts)
    mode="mask" -> "************0199"  (keeps last 4 of cards/phones/IBANs)
    mode="hash" -> "[EMAIL:3f2a...]"   (stable pseudonym: joins still work)
    """
    if not text:
        return text
    out, cursor = [], 0
    for m in find_pii(text, kinds):
        out.append(text[cursor : m.start])
        out.append(_replacement(m, mode, salt))
        cursor = m.end
    out.append(text[cursor:])
    return "".join(out)


def redact_obj(obj: Any, *, mode: str = "tag", salt: str = "") -> Any:
    """Recursively redact strings in dicts/lists; values under SENSITIVE_KEYS are fully replaced."""
    if isinstance(obj, str):
        return redact(obj, mode=mode, salt=salt)
    if isinstance(obj, dict):
        return {
            k: (
                "[REDACTED]"
                if isinstance(k, str) and k.lower() in SENSITIVE_KEYS and v not in (None, "")
                else redact_obj(v, mode=mode, salt=salt)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return type(obj)(redact_obj(v, mode=mode, salt=salt) for v in obj)
    return obj


def contains_pii(text: str) -> bool:
    return bool(find_pii(text))
