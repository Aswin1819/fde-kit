"""Run a task over a dataset, score it, write a report, enforce a quality gate."""

from __future__ import annotations

import json
import statistics
import time
import traceback
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .dataset import EvalCase
from .scorers import Score, Scorer

#: Appended to the report's LLM line so nobody mistakes whose numbers these are.
LLM_LABELS = {
    "fake": "  <- FAKE CLIENT: numbers test the pipeline, not the model",
    "claude_code": "  <- real Claude via the developer's Claude Code subscription (local testing, small sample)",
}


@dataclass
class CaseResult:
    case_id: str
    tags: list[str]
    output: Any
    scores: list[Score]
    latency_ms: float
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and all(s.passed for s in self.scores)


@dataclass
class EvalReport:
    name: str
    llm: str
    model: str
    results: list[CaseResult]
    started_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S"))
    notes: str = ""

    # -- aggregates --------------------------------------------------------
    @property
    def pass_rate(self) -> float:
        return sum(r.passed for r in self.results) / len(self.results) if self.results else 0.0

    @property
    def error_rate(self) -> float:
        return sum(r.error is not None for r in self.results) / len(self.results) if self.results else 0.0

    def scorer_means(self) -> dict[str, float]:
        buckets: dict[str, list[float]] = {}
        for r in self.results:
            for s in r.scores:
                buckets.setdefault(s.name, []).append(s.value)
        return {k: round(statistics.fmean(v), 4) for k, v in sorted(buckets.items())}

    def latency_p50_p95(self) -> tuple[float, float]:
        lat = sorted(r.latency_ms for r in self.results)
        if not lat:
            return 0.0, 0.0
        return lat[len(lat) // 2], lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))]

    def by_tag(self) -> dict[str, float]:
        tags: dict[str, list[bool]] = {}
        for r in self.results:
            for t in r.tags:
                tags.setdefault(t, []).append(r.passed)
        return {t: round(sum(v) / len(v), 4) for t, v in sorted(tags.items())}

    def metrics(self) -> dict[str, float]:
        p50, p95 = self.latency_p50_p95()
        return {
            "pass_rate": round(self.pass_rate, 4),
            "error_rate": round(self.error_rate, 4),
            "latency_p50_ms": p50,
            "latency_p95_ms": p95,
            **self.scorer_means(),
        }

    # -- output --------------------------------------------------------------
    def to_json(self) -> str:
        return json.dumps(
            {
                "name": self.name,
                "llm": self.llm,
                "model": self.model,
                "started_at": self.started_at,
                "notes": self.notes,
                "metrics": self.metrics(),
                "by_tag": self.by_tag(),
                "results": [asdict(r) for r in self.results],
            },
            indent=2,
            default=str,
        )

    def to_markdown(self) -> str:
        m = self.metrics()
        lines = [
            f"# Eval report: {self.name}",
            "",
            f"- run at: {self.started_at}",
            f"- LLM: **{self.llm}** (`{self.model}`)" + LLM_LABELS.get(self.llm, "  <- real Claude (API)"),
            f"- cases: {len(self.results)}",
        ]
        if self.notes:
            lines.append(f"- notes: {self.notes}")
        lines += ["", "## Metrics", "", "| metric | value |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in m.items()]
        if self.by_tag():
            lines += ["", "## Pass rate by tag", "", "| tag | pass rate |", "|---|---|"]
            lines += [f"| {k} | {v} |" for k, v in self.by_tag().items()]
        failures = [r for r in self.results if not r.passed]
        lines += ["", f"## Failures ({len(failures)})", ""]
        for r in failures[:25]:
            why = r.error or "; ".join(f"{s.name}: {s.detail}" for s in r.scores if not s.passed)
            lines.append(f"- `{r.case_id}`: {why[:300]}")
        if not failures:
            lines.append("None.")
        return "\n".join(lines) + "\n"

    def write(self, out_dir: str | Path, stem: str = "latest") -> tuple[Path, Path]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        md, js = out / f"{stem}.md", out / f"{stem}.json"
        md.write_text(self.to_markdown(), encoding="utf-8")
        js.write_text(self.to_json(), encoding="utf-8")
        return md, js


def run_eval(
    name: str,
    cases: Sequence[EvalCase],
    task: Callable[[dict[str, Any]], Any],
    scorers: Sequence[Scorer],
    *,
    llm_name: str = "none",
    model: str = "",
    concurrency: int = 1,
    notes: str = "",
) -> EvalReport:
    def one(case: EvalCase) -> CaseResult:
        started = time.perf_counter()
        try:
            output = task(case.input)
        except Exception as exc:
            return CaseResult(
                case.id,
                case.tags,
                None,
                [],
                round((time.perf_counter() - started) * 1000, 1),
                error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}"[:800],
            )
        latency = round((time.perf_counter() - started) * 1000, 1)
        scores = []
        for scorer in scorers:
            try:
                scores.append(scorer(case, output))
            except Exception as exc:
                scores.append(Score(getattr(scorer, "__name__", "scorer"), 0.0, False, f"scorer error: {exc}"))
        return CaseResult(case.id, case.tags, output, scores, latency)

    if concurrency > 1:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            results = list(pool.map(one, cases))
    else:
        results = [one(c) for c in cases]
    return EvalReport(name=name, llm=llm_name, model=model, results=results, notes=notes)


def check_gate(report: EvalReport, thresholds: dict[str, float]) -> list[str]:
    """Return human-readable failures. Keys are metric names; ``*_max`` suffix means upper bound."""
    metrics = report.metrics()
    failures = []
    for key, bound in thresholds.items():
        if key.startswith("_"):
            continue
        metric, is_max = (key[:-4], True) if key.endswith("_max") else (key, False)
        if metric not in metrics:
            failures.append(f"{metric}: not produced by this run")
            continue
        value = metrics[metric]
        if (is_max and value > bound) or (not is_max and value < bound):
            failures.append(f"{metric} = {value} ({'>' if is_max else '<'} {bound})")
    return failures
