"""Run the evals and (optionally) enforce the quality gate.

    python evals/run_evals.py                  # writes evals/reports/latest.{md,json}
    python evals/run_evals.py --gate           # exit 1 if evals/thresholds.json is not met (CI)
    FDE_FAKE_LLM=1 python evals/run_evals.py   # force the offline fake
    LLM_PROVIDER=claude_code python evals/run_evals.py --limit 5
                                               # real Claude on your own subscription, small sample,
                                               # report -> evals/reports/claude_code/

The LLM backend comes from LLM_PROVIDER (see src/__PACKAGE__/llm.py). Real-model
runs on a subscription are capped at FDE_MAX_LLM_CALLS calls (default 50).

TODO(fde): swap the example task/scorers for the real workflow's.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from __PACKAGE__.console import utf8_stdio  # noqa: E402
from __PACKAGE__.evals import (  # noqa: E402
    LLMJudge,
    check_gate,
    load_dataset,
    run_eval,
    subset,
)
from __PACKAGE__.evals.scorers import exact_match, max_length, no_pii  # noqa: E402
from __PACKAGE__.llm import get_llm  # noqa: E402
from __PACKAGE__.workflow import fake_responder, summarize_record  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(ROOT / "evals" / "datasets" / "smoke.jsonl"))
    ap.add_argument("--out", default=None, help="default: evals/reports (fake/API) or evals/reports/claude_code")
    ap.add_argument("--thresholds", default=str(ROOT / "evals" / "thresholds.json"))
    ap.add_argument("--gate", action="store_true", help="exit non-zero if thresholds are not met")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--limit", type=int, default=None, help="evaluate N cases spread over the dataset")
    args = ap.parse_args(argv)

    llm = get_llm(fake_responder)
    judge_llm = get_llm(fake_responder, role="judge")
    out = args.out or str(ROOT / "evals" / "reports" / ("claude_code" if llm.name == "claude_code" else ""))
    judge = LLMJudge(
        judge_llm,
        "The summary is one faithful sentence about the record, with no personal data.",
        name="judge:faithful",
    )
    report = run_eval(
        "smoke",
        subset(load_dataset(args.dataset), args.limit),
        lambda inp: summarize_record(inp, llm),
        [exact_match("category"), no_pii("summary"), max_length("summary", 160), judge],
        llm_name=llm.name,
        model=llm.model,
        concurrency=args.concurrency,
        notes=f"judge model: {judge_llm.model}",
    )
    md, _ = report.write(out)
    print(report.to_markdown())
    print(f"report: {md}")

    if args.gate:
        failures = check_gate(report, json.loads(Path(args.thresholds).read_text(encoding="utf-8")))
        if failures:
            print("QUALITY GATE FAILED:\n  " + "\n  ".join(failures), file=sys.stderr)
            return 1
        print("quality gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
