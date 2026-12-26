"""Model Scout: unit tests on the deterministic parts + offline end-to-end runs on recorded fixtures."""

import datetime as dt
import json

import pytest

from hf_model_scout.__main__ import main as cli_main
from hf_model_scout.connectors.hub import HuggingFaceHubConnector
from hf_model_scout.fake import fake_requirements, fake_responder
from hf_model_scout.llm import FakeLLM, LLMUnavailable
from hf_model_scout.scout import (
    Candidate,
    Requirements,
    ScoutInputError,
    _to_candidate,
    _validate_requirements,
    check_use_case,
    filter_and_rank,
    params_from_name,
    render_markdown,
    scout,
    write_rationale,
)

TODAY = dt.date(2026, 12, 24)


def cand(id, **kw):
    base = dict(
        task="text-classification",
        downloads=1000,
        likes=10,
        license="mit",
        license_class="permissive",
        gated=False,
        params_b=0.1,
        languages=["de"],
        last_modified="2026-06-01",
    )
    base.update(kw)
    return Candidate(id=id, **base)


def test_validate_requirements_repairs_bad_llm_output():
    req = _validate_requirements(
        {
            "task": "Sentiment Analysis",
            "languages": ["German", "xx", "de"],
            "max_params_b": "0.5",
            "keywords": ["Legal!", "a"],
        }
    )
    assert req.task == "text-generation" and req.warnings
    assert req.languages == ["de"] and req.max_params_b == 0.5 and req.keywords == ["legal"]


def test_filters_license_size_language_and_task():
    req = Requirements(task="text-classification", languages=["de"], commercial_use=True, max_params_b=1.0)
    cands = [
        cand("ok/permissive"),
        cand("ok/conditional", license="llama3.1", license_class="conditional"),
        cand("no/nc", license="cc-by-nc-4.0", license_class="non_commercial"),
        cand("no/unknown", license=None, license_class="unknown"),
        cand("no/big", params_b=7.0),
        cand("no/french", languages=["fr"]),
        cand("ok/untagged", languages=[]),
        cand("no/task", task="summarization"),
    ]
    kept, excluded = filter_and_rank(cands, req, TODAY)
    assert {c.id for c in kept} == {"ok/permissive", "ok/conditional", "ok/untagged"}
    assert excluded == {
        "license_non_commercial": 1,
        "license_unknown": 1,
        "too_large": 1,
        "language_mismatch": 1,
        "task_mismatch": 1,
    }
    flags = {c.id: c.flags for c in kept}
    assert any("review terms" in f for f in flags["ok/conditional"])
    assert any("language unverified" in f for f in flags["ok/untagged"])


def test_non_commercial_use_keeps_nc_models():
    req = Requirements(task="text-classification", languages=[], commercial_use=False)
    kept, _ = filter_and_rank([cand("nc", license="cc-by-nc-4.0", license_class="non_commercial")], req, TODAY)
    assert [c.id for c in kept] == ["nc"]


def test_ranking_prefers_language_match_and_usage():
    req = Requirements(task="text-classification", languages=["de"])
    kept, _ = filter_and_rank(
        [
            cand("multi", languages=["multilingual"], downloads=10),
            cand("popular-de", downloads=10_000_000),
            cand("untagged", languages=[], downloads=10_000_000),
        ],
        req,
        TODAY,
    )
    assert kept[0].id == "popular-de" and kept[-1].id == "multi"


def test_rationale_drops_invented_ids_and_falls_back():
    req = Requirements(task="text-classification")
    ranked = [cand("real/a"), cand("real/b")]
    llm = FakeLLM(
        lambda s, p: json.dumps(
            {"shortlist": [{"id": "fake/x", "why": "made up"}, {"id": "real/b", "why": "good", "risks": ["r"]}]}
        )
    )
    shortlist, hallucinated = write_rationale(req, ranked, llm, top_k=5)
    assert [m["id"] for m in shortlist] == ["real/b"] and hallucinated == 1
    empty = FakeLLM(lambda s, p: json.dumps({"shortlist": []}))
    shortlist, _ = write_rationale(req, ranked, empty, top_k=5)
    assert [m["id"] for m in shortlist] == ["real/a", "real/b"]


def test_fake_requirements_heuristics():
    r = fake_requirements("Transcribe Spanish calls, under 500M parameters, for our product")
    assert r["task"] == "automatic-speech-recognition" and r["languages"] == ["es"] and r["max_params_b"] == 0.5
    assert fake_requirements("for my university thesis, summarize text")["commercial_use"] is False


def test_end_to_end_offline_german_triage():
    with HuggingFaceHubConnector(fixture_mode="replay") as hub:
        result = scout(
            "We sell a helpdesk SaaS and want to auto-triage incoming German support tickets by "
            "urgency. Must run on our own servers.",
            llm=FakeLLM(fake_responder),
            hub=hub,
            today=TODAY,
        )
    assert result["requirements"]["task"] == "text-classification"
    assert result["requirements"]["languages"] == ["de"]
    assert len(result["shortlist"]) == 5
    assert all(m["license_class"] in ("permissive", "conditional") for m in result["shortlist"])
    assert result["excluded"].get("license_unknown", 0) >= 1
    assert result["hallucinated_ids"] == 0 and result["hub_calls"] >= 2
    md = render_markdown(result)
    assert "huggingface.co/" in md and "Considered" in md


def test_end_to_end_offline_size_cap():
    with HuggingFaceHubConnector(fixture_mode="replay") as hub:
        result = scout(
            "Transcribe recorded sales calls in Spanish for our CRM product; needs to be small enough "
            "for a single T4 GPU, under 1B parameters.",
            llm=FakeLLM(fake_responder),
            hub=hub,
            today=TODAY,
        )
    assert result["requirements"]["max_params_b"] == 1.0
    assert all(m["params_b"] is None or m["params_b"] <= 1.0 for m in result["shortlist"])


def test_alt_tasks_are_validated_and_accepted_by_the_filter():
    req = _validate_requirements(
        {"task": "text-classification", "alt_tasks": ["zero-shot-classification", "not-a-task"], "languages": []}
    )
    assert req.alt_tasks == ["zero-shot-classification"]
    assert req.tasks == ["text-classification", "zero-shot-classification"]
    kept, excluded = filter_and_rank(
        [cand("a/zs", task="zero-shot-classification", languages=[]), cand("b/img", task="image-classification")],
        req,
        TODAY,
    )
    assert [c.id for c in kept] == ["a/zs"] and excluded == {"task_mismatch": 1}


def test_hints_keep_what_a_model_does_not_how_it_is_packaged():
    from hf_model_scout.scout import _to_candidate

    c = _to_candidate(
        {
            "id": "x/emo",
            "pipeline_tag": "text-classification",
            "tags": ["transformers", "safetensors", "en", "emotion", "dataset:go_emotions", "license:mit", "region:us"],
        }
    )
    assert c.hints == ["emotion", "go_emotions"]


def test_language_check_uses_all_tags_not_the_display_list():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("run_evals", Path(__file__).parents[1] / "evals" / "run_evals.py")
    run_evals = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_evals)
    from hf_model_scout.evals import EvalCase

    case = EvalCase(id="c", input={}, expected={"languages": ["pt"]})
    many = [f"l{i}" for i in range(8)]  # display list cut to 8; "pt" is not in it
    out = {"shortlist": [{"languages": many, "supports_requested_language": True}]}
    assert run_evals.language_verified(case, out).passed


def test_prompt_shows_task_hints_and_language_support():
    req = Requirements(task="text-classification", languages=["de"])
    llm = FakeLLM(lambda system, prompt: json.dumps({"shortlist": [{"id": "a/x", "why": "ok"}]}))
    c = cand("a/x", hints=["sentiment"], language_match=True)
    write_rationale(req, [c], llm, 3)
    prompt = llm.calls[-1][1]
    assert '"hints": ["sentiment"]' in prompt and '"supports_requested_language": true' in prompt


class SessionCountingLLM(FakeLLM):
    """FakeLLM that records sessions, like ClaudeCodeClient's one-process-per-run session."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sessions = []

    def open_session(self):
        parent = self

        class S:
            name, model, calls = parent.name, parent.model, 0

            def complete(self, **kw):
                self.calls += 1
                return parent.complete(**kw)

            def close(self):
                self.closed = True

        s = S()
        self.sessions.append(s)
        return s


def test_one_scout_run_uses_one_llm_session_for_both_calls():
    # Latency fix: with claude_code each new CLI process costs 4-5 s, so both calls share one.
    llm = SessionCountingLLM(fake_responder)
    with HuggingFaceHubConnector(fixture_mode="replay") as hub:
        scout(
            "We sell a helpdesk SaaS and want to auto-triage incoming German support tickets by urgency.",
            llm=llm,
            hub=hub,
            today=TODAY,
        )
    assert len(llm.sessions) == 1
    assert llm.sessions[0].calls == 2 and llm.sessions[0].closed


@pytest.mark.parametrize("text", ["", "   ", "asdf", "ok?", None])
def test_unusable_use_case_is_refused_before_any_call(text):
    # Scenario: an empty use case used to spend two LLM calls and return a 685B-parameter "pick".
    llm = FakeLLM(fake_responder)
    with pytest.raises(ScoutInputError):
        scout(text, llm=llm)
    assert llm.calls == []


def test_use_case_check_accepts_cjk_and_normalises_whitespace():
    assert check_use_case("ドイツ語のサポートチケットを緊急度で分類したい").startswith("ドイツ語")
    assert check_use_case("  classify   tickets\nby urgency ") == "classify tickets by urgency"
    with pytest.raises(ScoutInputError, match="under 4000"):
        check_use_case("word " * 1000)


def test_cli_exit_codes_for_bad_input_and_backend_failure(monkeypatch, capsys):
    assert cli_main([""]) == 2 and "describe the job" in capsys.readouterr().err

    def down(*a, **k):
        raise LLMUnavailable("Claude Code call failed: Not logged in -> run `claude auth login`")

    monkeypatch.setattr("hf_model_scout.__main__.scout", down)
    assert cli_main(["Classify German support tickets by urgency"]) == 3
    err = capsys.readouterr().err
    assert "LLMUnavailable" in err and "claude auth login" in err and "Traceback" not in err
    with pytest.raises(SystemExit):
        cli_main(["Classify German support tickets", "--top", "0"])


@pytest.mark.parametrize(
    "model_id,expected",
    [
        ("Xylolabs/Hy-MT3-1.8B-GGUF", 1.8),
        ("vllm-sr/Vela-2.0-0.3B", 0.3),
        ("org/MiniLM-300M", 0.3),
        ("Qwen/Qwen3-4B-Instruct-2507", 4.0),
        ("Helsinki-NLP/opus-mt-en-de", None),
        ("google-bert/bert-base-uncased", None),
        ("org/e5-large-v2", None),
    ],
)
def test_params_from_name(model_id, expected):
    assert params_from_name(model_id) == expected


def test_size_cap_applies_to_sizes_read_from_the_name():
    # Real run: "under 1 million parameters" still returned a 1.8B and a 7B GGUF model (no safetensors metadata).
    big = _to_candidate({"id": "Xylolabs/Hy-MT3-7B-GGUF", "pipeline_tag": "translation", "tags": ["license:mit"]})
    small = _to_candidate({"id": "org/tiny-0.5M", "pipeline_tag": "translation", "tags": ["license:mit"]})
    assert big.params_b == 7.0 and big.size_from_name
    req = Requirements(task="translation", languages=[], commercial_use=True, max_params_b=0.001)
    ranked, excluded = filter_and_rank([big, small], req, TODAY)
    assert [c.id for c in ranked] == ["org/tiny-0.5M"] and excluded.get("too_large") == 1
    assert any("model name" in f for f in ranked[0].flags)


def test_unknown_language_code_is_not_cut_to_another_language():
    # Real run: Klingon came back as "tlh" and was cut to "tl" (Tagalog), so en->tl models were offered.
    req = _validate_requirements({"task": "translation", "languages": ["en", "tlh"], "commercial_use": True})
    assert req.languages == ["en"]
    assert any("'tlh'" in w and "not filtered" in w for w in req.warnings)
    assert _validate_requirements({"task": "translation", "languages": ["German", "fr"]}).languages == ["de", "fr"]
