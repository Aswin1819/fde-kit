"""The customer workflow. TODO(fde): replace this example with the real one.

Example shape every workflow should keep: fetch -> redact -> LLM -> validate
-> return a plain dict (easy to eval, log and render).
"""

from __future__ import annotations

import json
from typing import Any

from .llm import LLMClient, complete_json, get_llm
from .observability import span
from .pii import redact

SYSTEM = (
    "You summarise customer records for an operations team. Reply with JSON only: "
    '{"summary": "<one sentence, max 160 chars>", "category": "<billing|bug|account|other>"}'
)
CATEGORIES = ("billing", "bug", "account", "other")


def fake_responder(system: str, prompt: str) -> str:
    """Heuristic stand-in for Claude so the pipeline and evals run offline."""
    if "strict evaluator" in system:
        return json.dumps({"score": 4, "reason": "fake judge: plausible summary"})
    text = prompt.split("RECORD:", 1)[-1].strip()
    lower = text.lower()
    category = (
        "billing"
        if any(w in lower for w in ("invoice", "charge", "refund", "payment"))
        else "bug"
        if any(w in lower for w in ("error", "crash", "broken", "500"))
        else "account"
        if any(w in lower for w in ("login", "password", "account", "email"))
        else "other"
    )
    return json.dumps({"summary": text.split(".")[0][:160], "category": category})


#: The answer must be an object with these keys; complete_json retries once otherwise.
SUMMARY_SCHEMA = {
    "type": "object",
    "required": ["summary", "category"],
    "properties": {"summary": {"type": "string"}, "category": {"type": "string"}},
}


def clip(text: str, limit: int = 160) -> str:
    """Shorten to ``limit`` chars at a word boundary, ending in "...". Models overrun length limits."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 3].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "..."


def summarize_record(record: dict[str, Any], llm: LLMClient | None = None) -> dict[str, Any]:
    llm = llm or get_llm(fake_responder)
    with span("workflow.summarize_record", record_id=record.get("id")):
        clean = redact(str(record.get("text") or ""))
        if not clean.strip():  # nothing to summarise: no LLM call
            return {"id": record.get("id"), "summary": "", "category": "other"}
        result = complete_json(llm, system=SYSTEM, prompt=f"RECORD:\n{clean}", max_tokens=2000, schema=SUMMARY_SCHEMA)
        category = str(result.get("category", "other")).lower()
        return {
            "id": record.get("id"),
            "summary": clip(redact(str(result.get("summary", "")))),
            "category": category if category in CATEGORIES else "other",
        }
