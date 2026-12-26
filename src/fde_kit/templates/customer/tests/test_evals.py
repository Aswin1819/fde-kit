import json

import pytest

from __PACKAGE__.evals import EvalCase, LLMJudge, check_gate, load_dataset, run_eval
from __PACKAGE__.evals.dataset import DatasetError
from __PACKAGE__.evals.scorers import (
    contains_all,
    exact_match,
    has_keys,
    max_length,
    no_pii,
)
from __PACKAGE__.llm import FakeLLM, extract_json
from __PACKAGE__.workflow import fake_responder, summarize_record


def test_dataset_validation(tmp_path):
    good = tmp_path / "d.jsonl"
    good.write_text('{"id": "a", "input": {}}\n\n{"id": "b", "input": {}, "tags": ["x"]}\n')
    assert [c.id for c in load_dataset(good)] == ["a", "b"]
    dup = tmp_path / "dup.jsonl"
    dup.write_text('{"id": "a", "input": {}}\n{"id": "a", "input": {}}\n')
    with pytest.raises(DatasetError, match="duplicate"):
        load_dataset(dup)
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"id": "a"}\n')
    with pytest.raises(DatasetError, match="needs"):
        load_dataset(bad)


def test_rule_scorers():
    case = EvalCase("c", {}, {"category": "Bug", "must": ["alpha", "beta"]})
    out = {"category": "bug", "summary": "alpha only", "x": ""}
    assert exact_match("category")(case, out).passed
    assert contains_all("summary", "must")(case, out).value == 0.5
    assert not no_pii("summary")(case, {"summary": "ana@example.com"}).passed
    assert max_length("summary", 5)(case, out).passed is False
    assert has_keys("category", "x")(case, out).value == 0.5


def test_llm_judge_normalises_and_survives_garbage():
    case = EvalCase("c", {"q": 1})
    judge = LLMJudge(FakeLLM(lambda s, p: '{"score": 5, "reason": "great"}'), "be great")
    assert judge(case, {"a": 1}).value == 1.0
    broken = LLMJudge(FakeLLM(lambda s, p: "no json here"), "be great")
    s = broken(case, {})
    assert s.value == 0.0 and "judge error" in s.detail


def test_run_eval_report_and_gate(tmp_path):
    cases = [EvalCase(str(i), {"n": i}, {"even": i % 2 == 0}, ["t"]) for i in range(4)]

    def task(inp):
        if inp["n"] == 3:
            raise RuntimeError("boom")
        return {"even": inp["n"] % 2 == 0 or inp["n"] == 1}

    report = run_eval("unit", cases, task, [exact_match("even")], llm_name="fake", model="m")
    assert report.pass_rate == 0.5 and report.error_rate == 0.25
    md, js = report.write(tmp_path)
    assert "FAKE CLIENT" in md.read_text() and json.loads(js.read_text())["metrics"]["pass_rate"] == 0.5
    assert check_gate(report, {"pass_rate": 0.5}) == []
    fails = check_gate(report, {"pass_rate": 0.9, "error_rate_max": 0.0, "missing": 1})
    assert len(fails) == 3


def test_extract_json_tolerates_fences_and_prose():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('result: {"a": [1, 2]} done') == {"a": [1, 2]}


def test_example_workflow_redacts_before_llm():
    llm = FakeLLM(fake_responder)
    out = summarize_record({"id": "r1", "text": "Refund please, reach me at ana@example.com."}, llm)
    assert out["category"] == "billing"
    assert "ana@example.com" not in llm.calls[0][1]


def test_overlong_summary_is_clipped_at_a_word_boundary():
    # Seen with real Claude: the model ignored "max 160 chars" and the old [:160] cut mid-word.
    long = "Refactors routing so automatic OPTIONS is a separate internal route " * 4
    llm = FakeLLM(lambda s, p: json.dumps({"summary": long, "category": "bug"}))
    out = summarize_record({"id": "r2", "text": "anything"}, llm)
    assert len(out["summary"]) <= 160 and out["summary"].endswith("...")
    assert out["summary"][:-3].split()[-1] in long.split()  # last word is whole


@pytest.mark.parametrize("text", ["", "   ", None])
def test_empty_record_makes_no_llm_call(text):
    llm = FakeLLM(fake_responder)
    out = summarize_record({"id": "r3", "text": text}, llm)
    assert out == {"id": "r3", "summary": "", "category": "other"} and llm.calls == []


def test_smoke_evals_pass_gate_offline(tmp_path):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "evals" / "run_evals.py"
    spec = importlib.util.spec_from_file_location("run_evals", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--out", str(tmp_path), "--gate", "--concurrency", "1"]) == 0
    assert (tmp_path / "latest.md").exists()
