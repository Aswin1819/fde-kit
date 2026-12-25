"""Dataset format: one JSON object per line.

    {"id": "case-001", "input": {...}, "expected": {...}, "tags": ["edge", "pii"]}

``id`` (unique) and ``input`` are required. ``expected`` holds whatever your
scorers compare against. ``tags`` let the report break scores down by slice
("which kind of case regressed?").
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class DatasetError(ValueError):
    pass


@dataclass
class EvalCase:
    id: str
    input: dict[str, Any]
    expected: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)


def load_dataset(path: str | Path) -> list[EvalCase]:
    path = Path(path)
    cases: list[EvalCase] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DatasetError(f"{path.name}:{lineno}: invalid JSON ({exc.msg})") from exc
        if not isinstance(row, dict) or "id" not in row or "input" not in row:
            raise DatasetError(f"{path.name}:{lineno}: each line needs 'id' and 'input'")
        if row["id"] in seen:
            raise DatasetError(f"{path.name}:{lineno}: duplicate id {row['id']!r}")
        seen.add(row["id"])
        cases.append(
            EvalCase(
                id=str(row["id"]), input=row["input"], expected=row.get("expected", {}), tags=list(row.get("tags", []))
            )
        )
    if not cases:
        raise DatasetError(f"{path.name}: no cases")
    return cases


def subset(cases: list[EvalCase], n: int | None) -> list[EvalCase]:
    """``n`` cases spread evenly over the dataset (all of them if ``n`` is None or too big).

    Real-model runs on a subscription stay small. An even spread keeps every
    kind of case in the sample, which the first ``n`` cases would not do.
    """
    if n is not None and n < 0:
        raise ValueError(f"subset size must be positive, got {n}")
    if not n or n >= len(cases):
        return list(cases)
    step = len(cases) / n
    return [cases[int(i * step)] for i in range(n)]
