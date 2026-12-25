"""Scorers turn (case, output) into a Score in [0, 1].

Rule scorers are cheap, deterministic and should carry most of the weight.
LLMJudge is for qualities rules can't see (is the rationale grounded? is the
tone right?); always pair it with a rubric and spot-check it against humans.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..llm import LLMClient, complete_json
from ..pii import find_pii
from .dataset import EvalCase


@dataclass
class Score:
    name: str
    value: float
    passed: bool
    detail: str = ""


Scorer = Callable[[EvalCase, Any], Score]


def _get(output: Any, field: str | None) -> Any:
    if field is None:
        return output
    cur = output
    for part in field.split("."):
        cur = cur.get(part) if isinstance(cur, dict) else getattr(cur, part, None)
    return cur


def exact_match(field: str, expected_key: str | None = None, *, normalize: bool = True) -> Scorer:
    key = expected_key or field

    def score(case: EvalCase, output: Any) -> Score:
        if key not in case.expected:
            return Score(f"exact:{field}", 1.0, True, "no expectation (skipped)")
        got, want = _get(output, field), case.expected[key]
        if normalize and isinstance(got, str) and isinstance(want, str):
            got, want = got.strip().lower(), want.strip().lower()
        ok = got == want
        return Score(f"exact:{field}", float(ok), ok, "" if ok else f"got {got!r}, want {want!r}")

    return score


def contains_all(field: str, expected_key: str) -> Scorer:
    """Fraction of expected substrings/items present in the output field."""

    def score(case: EvalCase, output: Any) -> Score:
        want = case.expected.get(expected_key)
        if not want:
            return Score(f"contains:{expected_key}", 1.0, True, "no expectation (skipped)")
        got = _get(output, field)
        hay = json.dumps(got).lower() if not isinstance(got, str) else got.lower()
        hits = [w for w in want if str(w).lower() in hay]
        value = len(hits) / len(want)
        missing = [w for w in want if w not in hits]
        return Score(f"contains:{expected_key}", value, value == 1.0, f"missing {missing}" if missing else "")

    return score


def no_pii(field: str | None = None) -> Scorer:
    def score(case: EvalCase, output: Any) -> Score:
        text = _get(output, field)
        text = text if isinstance(text, str) else json.dumps(text)
        found = find_pii(text)
        return Score("no_pii", float(not found), not found, ", ".join(sorted({m.kind for m in found})))

    return score


def max_length(field: str, limit: int) -> Scorer:
    def score(case: EvalCase, output: Any) -> Score:
        n = len(str(_get(output, field) or ""))
        return Score(f"max_len:{field}", float(n <= limit), n <= limit, f"{n} chars")

    return score


def has_keys(*keys: str) -> Scorer:
    def score(case: EvalCase, output: Any) -> Score:
        missing = [k for k in keys if _get(output, k) in (None, "", [])]
        return Score("has_keys", 1 - len(missing) / len(keys), not missing, f"missing {missing}" if missing else "")

    return score


JUDGE_SYSTEM = (
    "You are a strict evaluator. Grade the OUTPUT against the RUBRIC on a 1-5 scale "
    "(1 = fails, 3 = acceptable, 5 = excellent). Reply with JSON only: "
    '{"score": <1-5>, "reason": "<one sentence>"}'
)


JUDGE_SCHEMA = {
    "type": "object",
    "required": ["score"],
    "properties": {"score": {"type": ["integer", "number"]}, "reason": {"type": "string"}},
}


class LLMJudge:
    """LLM-as-judge with a rubric. Normalises 1-5 to 0-1; passes at >= threshold."""

    def __init__(
        self,
        llm: LLMClient,
        rubric: str,
        *,
        name: str = "judge",
        threshold: float = 0.75,
        input_fields: tuple[str, ...] = (),
    ) -> None:
        self.llm = llm
        self.rubric = rubric
        self.name = name
        self.threshold = threshold
        self.input_fields = input_fields

    def __call__(self, case: EvalCase, output: Any) -> Score:
        context = {k: case.input.get(k) for k in self.input_fields} if self.input_fields else case.input
        prompt = (
            f"RUBRIC:\n{self.rubric}\n\nINPUT:\n{json.dumps(context, ensure_ascii=False)}\n\n"
            f"OUTPUT:\n{json.dumps(output, ensure_ascii=False, default=str)[:6000]}"
        )
        try:
            verdict = complete_json(self.llm, system=JUDGE_SYSTEM, prompt=prompt, max_tokens=2000, schema=JUDGE_SCHEMA)
            raw = float(verdict["score"])
        except Exception as exc:  # a broken judge must not crash the run
            return Score(self.name, 0.0, False, f"judge error: {exc}")
        value = max(0.0, min(1.0, (raw - 1) / 4))
        return Score(self.name, value, value >= self.threshold, str(verdict.get("reason", ""))[:200])
