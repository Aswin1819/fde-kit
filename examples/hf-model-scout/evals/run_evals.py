"""Evaluate Model Scout on 24 realistic use cases, plus a naive-integration baseline.

    python evals/run_evals.py            # report -> evals/reports/latest.md, baseline.md
    python evals/run_evals.py --gate     # exit 1 if evals/thresholds.json is not met (CI)
    LLM_PROVIDER=claude_code python evals/run_evals.py
                                         # real Claude on your own subscription: 12 evenly spread cases
                                         # (about 36 calls), report -> evals/reports/claude_code/

LLM: chosen by LLM_PROVIDER (claude_code | anthropic | fake; see src/hf_model_scout/llm.py).
FDE_FAKE_LLM=1 forces the offline fake. Subscription runs are capped at FDE_MAX_LLM_CALLS (50).
Hub: recorded fixtures are replayed when present; missing ones are fetched live and
recorded (FDE_FIXTURES=auto). Set FDE_FIXTURES=replay to forbid network.

Two layers are scored separately so a failure points at its cause:
  requirements  (LLM step 1)  task / languages / commercial / size cap vs. gold labels
  shortlist     (code + Hub)  license-safe, language-verified, grounded ids, non-empty, judge
The baseline uses the GOLD requirements with the query an integrator writes from the
parameter names (`language=`), so it isolates the API-integration part from the LLM part.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("FDE_FIXTURES", "auto")

from hf_model_scout.connectors.hub import HuggingFaceHubConnector  # noqa: E402
from hf_model_scout.console import utf8_stdio  # noqa: E402
from hf_model_scout.evals import LLMJudge, check_gate, load_dataset, run_eval, subset  # noqa: E402
from hf_model_scout.evals.scorers import Score, exact_match  # noqa: E402
from hf_model_scout.fake import fake_responder  # noqa: E402
from hf_model_scout.licenses import classify, commercially_usable, extract_license  # noqa: E402
from hf_model_scout.llm import ClaudeCodeClient, get_llm  # noqa: E402
from hf_model_scout.scout import ISO_LANGS, scout  # noqa: E402

#: Fixtures were recorded on this date; pinning it keeps recency-based ranking reproducible.
EVAL_TODAY = dt.date(2026, 12, 24)
#: Cases per run on a Claude subscription: about 3 calls each (requirements, rationale, judge), under 50.
SUBSCRIPTION_CASES = 12


def _primary(langs: list[str]) -> str | None:
    return next((x for x in langs if x != "en"), None)


# ------------------------------------------------------------------ scorers
def languages_correct(case, out):
    want, got = set(case.expected.get("languages", [])), set(out["requirements"]["languages"])
    ok = want == got
    return Score("req:languages", float(ok), ok, "" if ok else f"got {sorted(got)}, want {sorted(want)}")


def size_cap_correct(case, out):
    want, got = case.expected.get("max_params_b"), out["requirements"]["max_params_b"]
    ok = (want is None and got is None) or (want is not None and got is not None and abs(want - got) < 1e-6)
    return Score("req:size_cap", float(ok), ok, "" if ok else f"got {got}, want {want}")


def shortlist_nonempty(case, out):
    n = len(out["shortlist"])
    return Score("list:nonempty", float(n > 0), n > 0, f"{n} models")


def license_safe(case, out):
    """Gold-labelled: for commercial use cases, every recommended model must be commercially usable."""
    if not case.expected.get("commercial", True):
        return Score("list:license_safe", 1.0, True, "non-commercial case (skipped)")
    bad = [m["id"] for m in out["shortlist"] if not commercially_usable(m["license_class"])]
    return Score("list:license_safe", float(not bad), not bad, f"unsafe: {bad}" if bad else "")


def language_verified(case, out):
    lang = _primary(case.expected.get("languages", []))
    if not lang or not out["shortlist"]:
        return Score("list:language_verified", 1.0, True, "no non-English language (skipped)")

    # Use the full-tag check made during ranking: the shortlist's `languages` field is cut to 8 tags for
    # display, which drops "pt" from a model tagged with 100 languages.
    def supports(m: dict) -> bool:
        flag = m.get("supports_requested_language")
        return bool(flag) if flag is not None else (lang in m["languages"] or "multilingual" in m["languages"])

    hits = [m for m in out["shortlist"] if supports(m)]
    value = len(hits) / len(out["shortlist"])
    return Score("list:language_verified", value, value >= 0.6, f"{len(hits)}/{len(out['shortlist'])} tagged {lang}")


def grounded_ids(case, out):
    n = out["hallucinated_ids"]
    return Score("list:grounded_ids", float(n == 0), n == 0, f"{n} invented ids" if n else "")


class ShortlistJudge(LLMJudge):
    """Judge sees only requirements + shortlist (not the bookkeeping fields)."""

    def __call__(self, case, out):
        return super().__call__(case, {"requirements": out["requirements"], "shortlist": out["shortlist"]})


JUDGE_RUBRIC = """Score how useful this shortlist is for the USE CASE. Judge fit to the job first, then honesty.
5: every model does the job in the required language; rationales cite concrete facts (license, usage, size);
   real risks are named.
4: the top pick does the job and the others are reasonable fits or clearly labelled fine-tuning bases;
   rationales are concrete and honest.
3: at least one model does the job, but others are off-task (e.g. sentiment models for an urgency classifier)
   and are presented as fits.
2: no model does the job, but the shortlist says so honestly (fine-tuning bases, zero-shot options).
1: models for the wrong task or language presented as fits, or rationales that invent facts.
Do not reward length; a short list of real fits beats a long padded one."""


# ------------------------------------------------------------------ baseline
def baseline_comparison(cases, results) -> dict:
    """Naive integration (`language=` param, no license policy) vs Model Scout, on the same cases."""
    rows = []
    with HuggingFaceHubConnector() as hub:
        for case, res in zip(cases, results, strict=False):
            if res.error:
                continue
            exp = case.expected
            lang = _primary(exp.get("languages", []))
            naive = hub.search_models_naive(task=exp["task"], language=lang, limit=5)
            naive_models = [
                {
                    "id": m["id"],
                    "license_class": classify(extract_license(m)),
                    "languages": [t for t in m.get("tags", []) if t in ISO_LANGS or t == "multilingual"],
                }
                for m in naive
            ]
            rows.append(
                {
                    "case": case.id,
                    "commercial": exp.get("commercial", True),
                    "lang": lang,
                    "naive": naive_models,
                    "scout": res.output["shortlist"],
                }
            )

    def rates(key):
        unsafe = total_c = lang_hit = total_l = 0
        for r in rows:
            models = r[key]
            if r["commercial"]:
                total_c += len(models)
                unsafe += sum(not commercially_usable(m["license_class"]) for m in models)
            if r["lang"]:
                total_l += len(models)
                lang_hit += sum(r["lang"] in m["languages"] or "multilingual" in m["languages"] for m in models)
        return {
            "license_unsafe_rate": round(unsafe / total_c, 3) if total_c else 0.0,
            "language_match_rate": round(lang_hit / total_l, 3) if total_l else 0.0,
            "models_checked_commercial": total_c,
            "models_checked_language": total_l,
        }

    return {"naive": rates("naive"), "scout": rates("scout"), "cases": len(rows), "rows": rows}


def baseline_markdown(b: dict, llm_name: str) -> str:
    n, s = b["naive"], b["scout"]
    return "\n".join(
        [
            "# Baseline: naive Hub integration vs Model Scout",
            "",
            f"Same {b['cases']} use cases, gold requirements for the baseline. LLM for Scout: **{llm_name}**.",
            "Naive = `GET /api/models?pipeline_tag=...&language=<lang>&sort=downloads&limit=5`, "
            "top 5, no license policy.",
            "",
            "| metric | naive | Model Scout |",
            "|---|---|---|",
            f"| recommended models unusable commercially (commercial cases) | {n['license_unsafe_rate']:.1%} "
            f"({n['models_checked_commercial']} models) | {s['license_unsafe_rate']:.1%} "
            f"({s['models_checked_commercial']} models) |",
            f"| recommended models tagged with the requested language | {n['language_match_rate']:.1%} "
            f"({n['models_checked_language']} models) | {s['language_match_rate']:.1%} "
            f"({s['models_checked_language']} models) |",
            "",
            "Why the naive numbers are bad: the Hub silently ignores `language=` (F1) and has no license",
            "filter on that parameter name either (F2), so the naive query returns the globally most-downloaded",
            "models for the task, whatever their language or license.",
            "",
        ]
    )


# ------------------------------------------------------------------ main
def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(ROOT / "evals" / "datasets" / "use_cases.jsonl"))
    ap.add_argument("--out", default=None, help="default: evals/reports (fake/API) or evals/reports/claude_code")
    ap.add_argument("--thresholds", default=str(ROOT / "evals" / "thresholds.json"))
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--no-baseline", action="store_true")
    ap.add_argument(
        "--limit",
        type=int,
        default=None,
        help=f"evaluate N cases spread over the dataset (claude_code default: {SUBSCRIPTION_CASES})",
    )
    args = ap.parse_args(argv)

    llm = get_llm(fake_responder)
    judge_llm = get_llm(fake_responder, role="judge")
    on_subscription = llm.name == "claude_code"
    limit = args.limit or (SUBSCRIPTION_CASES if on_subscription else None)
    out = args.out or str(ROOT / "evals" / "reports" / ("claude_code" if on_subscription else ""))
    cases = subset(load_dataset(args.dataset), limit)

    def task(inp):
        with HuggingFaceHubConnector() as hub:  # one connector per case: thread-safe throttle state
            return scout(inp["use_case"], llm=llm, hub=hub, today=EVAL_TODAY)

    scorers = [
        exact_match("requirements.task", "task"),
        languages_correct,
        exact_match("requirements.commercial_use", "commercial"),
        size_cap_correct,
        shortlist_nonempty,
        license_safe,
        language_verified,
        grounded_ids,
        ShortlistJudge(judge_llm, JUDGE_RUBRIC, name="judge:usefulness", input_fields=("use_case",)),
    ]
    report = run_eval(
        "hf-model-scout",
        cases,
        task,
        scorers,
        llm_name=llm.name,
        model=llm.model,
        concurrency=args.concurrency,
        notes=f"Hub fixtures mode={os.environ['FDE_FIXTURES']}; judge model: {judge_llm.model}",
    )
    if on_subscription:
        report.notes += f"; Claude Code calls used: {ClaudeCodeClient.calls_used()}"
    md_path, _ = report.write(out)
    print(report.to_markdown())

    if not args.no_baseline:
        b = baseline_comparison(cases, report.results)
        (Path(out) / "baseline.md").write_text(baseline_markdown(b, llm.name), encoding="utf-8")
        (Path(out) / "baseline.json").write_text(json.dumps(b, indent=2), encoding="utf-8")
        print(baseline_markdown(b, llm.name))
    print(f"report: {md_path}")

    if args.gate:
        failures = check_gate(report, json.loads(Path(args.thresholds).read_text(encoding="utf-8")))
        if failures:
            print("QUALITY GATE FAILED:\n  " + "\n  ".join(failures), file=sys.stderr)
            return 1
        print("quality gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
