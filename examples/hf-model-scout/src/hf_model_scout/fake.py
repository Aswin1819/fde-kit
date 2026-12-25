"""Heuristic stand-in for Claude, so the whole pipeline and its evals run offline.

It is deliberately *imperfect* (keyword rules, no real understanding) so the
offline eval exercises the scorers with realistic failures. Numbers produced
with it measure the pipeline and the Hub integration, not Claude; reports
label them "fake".
"""

from __future__ import annotations

import json
import re

from .scout import LANG_NAMES

# Order matters: more specific phrases first.
_TASK_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("text-to-speech", ("text to speech", "text-to-speech", "read aloud", "voice over", "synthesi")),
    ("automatic-speech-recognition", ("transcri", "speech to text", "speech-to-text", "call recording", "dictation")),
    ("text-ranking", ("rerank", "re-rank")),
    ("sentence-similarity", ("embedding", "semantic search", "similar", "retrieval", "rag ", "deduplicat")),
    ("summarization", ("summar", "tl;dr", "digest")),
    ("translation", ("translat",)),
    ("token-classification", ("named entit", "entities", "extract names", " ner ", "pii detect")),
    ("zero-shot-classification", ("zero-shot", "zero shot", "without training data")),
    ("image-classification", ("classify photos", "classify images", "image classif", "photo classif")),
    ("object-detection", ("detect objects", "object detect", "bounding box", "count people", "count cars")),
    ("image-to-text", ("caption", "alt text", "describe images", "describe photos")),
    ("text-to-image", ("generate images", "image generation", "product shots")),
    ("question-answering", ("answer questions from", "extractive qa", "find the answer in")),
    (
        "text-classification",
        (
            "classif",
            "triage",
            "sentiment",
            "categor",
            "route ",
            "routing",
            "spam",
            "intent",
            "toxic",
            "moderat",
            "label",
        ),
    ),
    ("text-generation", ("chat", "assistant", "generate", "draft", "write", "code", "agent", "reply")),
]
_DOMAIN_WORDS = (
    "legal",
    "medical",
    "clinical",
    "finance",
    "financial",
    "code",
    "biomedical",
    "news",
    "tweet",
    "review",
    "contract",
    "invoice",
    "support",
    "ticket",
)
_RESEARCH = (
    "research",
    "academic",
    "thesis",
    "personal project",
    "hobby",
    "non-commercial",
    "noncommercial",
    "university",
)
_SIZE = re.compile(
    r"(?:under|below|less than|max(?:imum)?|at most|<)\s*(\d+(?:\.\d+)?)\s*(b|billion|m|million)\b", re.I
)


def fake_requirements(use_case: str) -> dict:
    text = f" {use_case.lower()} "
    task = next((t for t, kws in _TASK_RULES if any(k in text for k in kws)), "text-generation")
    langs = [code for name, code in LANG_NAMES.items() if re.search(rf"\b{name}\b", text)]
    m = _SIZE.search(text)
    max_b = None
    if m:
        n = float(m.group(1))
        max_b = n if m.group(2).lower().startswith("b") else n / 1000
    keywords = [w for w in _DOMAIN_WORDS if re.search(rf"\b{w}\b", text)][:1]
    return {
        "task": task,
        "languages": langs,
        "commercial_use": not any(w in text for w in _RESEARCH),
        "max_params_b": max_b,
        "keywords": keywords,
        "summary": use_case.strip()[:120],
    }


def fake_rationale(prompt: str) -> dict:
    top_k = int(re.search(r"TOP_K: (\d+)", prompt).group(1))
    cands = json.loads(prompt.split("CANDIDATES:\n", 1)[1])
    picks = []
    for c in cands[:top_k]:
        size = f", {c['params_b']}B params" if c.get("params_b") else ""
        picks.append(
            {
                "id": c["id"],
                "why": f"{c['downloads']:,} downloads, {c['license']} license ({c['license_class']}){size}.",
                "risks": c.get("flags", [])[:2],
            }
        )
    return {"shortlist": picks}


def fake_judge(prompt: str) -> dict:
    """Rule-based stand-in for the LLM judge: checks that every 'why' cites the license and usage."""
    out = prompt.split("OUTPUT:\n", 1)[-1]
    try:
        shortlist = json.loads(out).get("shortlist", [])
    except json.JSONDecodeError:
        return {"score": 1, "reason": "unparseable output"}
    if not shortlist:
        return {"score": 2, "reason": "empty shortlist"}
    grounded = sum(("license" in s.get("why", "")) and ("downloads" in s.get("why", "")) for s in shortlist)
    score = 1 + round(4 * grounded / len(shortlist))
    return {"score": score, "reason": f"{grounded}/{len(shortlist)} rationales cite license and usage"}


def fake_responder(system: str, prompt: str) -> str:
    if "strict evaluator" in system:
        return json.dumps(fake_judge(prompt))
    if "CANDIDATES" in prompt:
        return json.dumps(fake_rationale(prompt))
    return json.dumps(fake_requirements(prompt.split("USE CASE:", 1)[-1]))
