"""LLM backends against stubs: request shape, refusals, PII redaction, provider selection.

ClaudeClient gets a stub Anthropic client; ClaudeCodeClient gets a stub subprocess runner.
No network, no SDK and no CLI needed. One real Claude Code call runs only with
`FDE_LIVE_LLM=1 pytest -m live` (it uses your subscription).
"""

import json
import os
import subprocess
import tempfile
from types import SimpleNamespace

import pytest

from hf_model_scout import llm as llm_mod
from hf_model_scout.llm import (
    ClaudeClient,
    ClaudeCodeClient,
    FakeLLM,
    LLMBudgetExceeded,
    LLMError,
    LLMRefusal,
    LLMUnavailable,
    complete_json,
    find_claude_cli,
    get_llm,
    resolve_provider,
    schema_errors,
)


class StubMessages:
    def __init__(self, text="ok", stop_reason="end_turn"):
        self.calls = []
        self.text = text
        self.stop_reason = stop_reason

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.text)],
            stop_reason=self.stop_reason,
            stop_details=None,
            model=kwargs["model"],
            usage=SimpleNamespace(input_tokens=12, output_tokens=3),
        )


def stub_client(**kw):
    messages = StubMessages(**kw)
    return SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages)), messages


def test_request_shape_with_fallbacks_and_effort(monkeypatch):
    monkeypatch.delenv("FDE_MODEL", raising=False)
    client, messages = stub_client(text='{"a": 1}')
    llm = ClaudeClient(client=client, effort="low")
    resp = llm.complete(system="sys", prompt="email ana@example.com", max_tokens=100)
    call = messages.calls[0]
    assert call["model"] == "claude-sonnet-5-6"
    assert call["output_config"] == {"effort": "low"}
    assert call["betas"] == ["server-side-fallback-2026-07-01"] and call["fallbacks"] == "default"
    assert "thinking" not in call and "temperature" not in call
    assert call["messages"][0]["content"] == "email [EMAIL]"  # redacted before leaving the process
    assert resp.text == '{"a": 1}' and resp.input_tokens == 12


def test_fallbacks_can_be_disabled():
    client, messages = stub_client()
    ClaudeClient(client=client, use_fallbacks=False).complete(system="s", prompt="p")
    assert "betas" not in messages.calls[0] and "fallbacks" not in messages.calls[0]


def test_refusal_raises():
    client, _ = stub_client(stop_reason="refusal")
    with pytest.raises(LLMRefusal):
        ClaudeClient(client=client).complete(system="s", prompt="p")


def test_complete_json_retries_once_on_prose():
    replies = iter(["Sure, here you go!", '{"ok": true}'])
    llm = FakeLLM(lambda s, p: next(replies))
    assert complete_json(llm, system="s", prompt="p") == {"ok": True}
    assert len(llm.calls) == 2 and "ONLY valid JSON" in llm.calls[1][1]


def test_fake_flag_beats_everything(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("LLM_PROVIDER", "claude_code")
    monkeypatch.setenv("FDE_FAKE_LLM", "1")
    assert get_llm().name == "fake"


# ------------------------------------------------------------------ provider selection
@pytest.fixture
def no_flags(monkeypatch):
    for key in ("FDE_FAKE_LLM", "LLM_PROVIDER", "CI", "ANTHROPIC_API_KEY", "FDE_CLAUDE_CLI"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(llm_mod.shutil, "which", lambda name: None)
    return monkeypatch


def test_auto_local_prefers_claude_code(no_flags):
    assert resolve_provider() == "fake"
    no_flags.setenv("ANTHROPIC_API_KEY", "x")
    assert resolve_provider() == "anthropic"
    no_flags.setenv("FDE_CLAUDE_CLI", "claude")
    assert resolve_provider() == "claude_code"


def test_ci_never_uses_the_subscription(no_flags):
    no_flags.setenv("CI", "true")
    no_flags.setenv("FDE_CLAUDE_CLI", "claude")
    assert resolve_provider() == "fake"
    no_flags.setenv("ANTHROPIC_API_KEY", "x")
    assert resolve_provider() == "anthropic"


def test_explicit_provider_and_typo(no_flags):
    no_flags.setenv("LLM_PROVIDER", "fake")
    assert resolve_provider() == "fake"
    no_flags.setenv("LLM_PROVIDER", "claude-code")
    with pytest.raises(LLMError, match="claude_code, anthropic, fake"):
        resolve_provider()


def test_claude_code_models_for_main_and_judge(no_flags):
    no_flags.setenv("LLM_PROVIDER", "claude_code")
    no_flags.setenv("FDE_CLAUDE_CLI", "claude")
    assert get_llm().model == "opus"
    assert get_llm(role="judge").model == "sonnet"
    no_flags.setenv("FDE_CC_MODEL", "claude-opus-5-6")
    assert get_llm().model == "claude-opus-5-6"


def test_claude_code_without_cli_is_a_clear_error(no_flags):
    no_flags.setenv("LLM_PROVIDER", "claude_code")
    with pytest.raises(LLMUnavailable, match="not found"):
        get_llm()


def test_windows_npm_shim_resolves_to_exe(tmp_path, monkeypatch):
    shim = tmp_path / "claude.cmd"
    shim.write_text("@echo off")
    exe = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    monkeypatch.setenv("FDE_CLAUDE_CLI", str(shim))
    assert find_claude_cli() == str(exe)


# ------------------------------------------------------------------ ClaudeCodeClient
RESULT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": '{"ok": true}',
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 10, "cache_read_input_tokens": 5, "output_tokens": 4},
    "modelUsage": {"claude-opus-5-6": {}},
}


class StubRunner:
    def __init__(self, *payloads, returncode=0, stderr=""):
        self.payloads = list(payloads)
        self.calls = []
        self.returncode, self.stderr = returncode, stderr

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        out = self.payloads.pop(0) if self.payloads else RESULT
        return SimpleNamespace(
            stdout=out if isinstance(out, str) else json.dumps(out), stderr=self.stderr, returncode=self.returncode
        )


def cc(runner, **kw):
    return ClaudeCodeClient(cli=kw.pop("cli", "claude"), runner=runner, **kw)


def test_claude_code_command_env_and_parsing(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth-passes")
    monkeypatch.delenv("FDE_CC_MODEL", raising=False)
    runner = StubRunner()
    resp = cc(runner).complete(system="Be brief.", prompt="email ana@example.com")
    cmd, kw = runner.calls[0]
    assert cmd[:4] == ["claude", "-p", "--output-format", "json"]
    assert cmd[cmd.index("--model") + 1] == "opus"
    assert cmd[cmd.index("--max-turns") + 1] == "1"
    assert cmd[cmd.index("--tools") + 1] == ""  # no tools at all
    assert "--safe-mode" in cmd and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--system-prompt") + 1] == "Be brief."
    assert kw["input"] == "email [EMAIL]"  # prompt on stdin, PII redacted
    assert "ANTHROPIC_API_KEY" not in kw["env"] and "CLAUDECODE" not in kw["env"]
    assert kw["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-passes"
    assert kw["cwd"] == tempfile.gettempdir()
    assert resp.text == '{"ok": true}' and resp.model == "claude-opus-5-6"
    assert resp.input_tokens == 15 and resp.output_tokens == 4


def test_claude_code_is_error_explains_login():
    bad = {**RESULT, "is_error": True, "result": "Failed to authenticate: this login reached its time limit"}
    with pytest.raises(LLMUnavailable, match="claude auth login"):
        cc(StubRunner(bad)).complete(system="s", prompt="p")


def test_claude_code_garbage_output():
    with pytest.raises(LLMUnavailable, match="no JSON result"):
        cc(StubRunner("Error: unknown option", returncode=1)).complete(system="s", prompt="p")


def test_claude_code_tolerates_leading_warning_line():
    out = "warning: something\n" + json.dumps(RESULT)
    assert cc(StubRunner(out)).complete(system="s", prompt="p").text == '{"ok": true}'


def test_claude_code_refusal():
    with pytest.raises(LLMRefusal):
        cc(StubRunner({**RESULT, "stop_reason": "refusal"})).complete(system="s", prompt="p")


def test_claude_code_timeout():
    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)

    with pytest.raises(LLMUnavailable, match="timed out"):
        cc(slow).complete(system="s", prompt="p")


def test_claude_code_budget_is_shared_across_clients():
    runner = StubRunner()
    a, b = cc(runner, max_calls=3), cc(runner, max_calls=3)
    a.complete(system="s", prompt="p")
    b.complete(system="s", prompt="p")
    a.complete(system="s", prompt="p")
    with pytest.raises(LLMBudgetExceeded):
        b.complete(system="s", prompt="p")
    assert ClaudeCodeClient.calls_used() == 3


def test_claude_code_through_cmd_shim_keeps_system_off_the_command_line():
    runner = StubRunner()
    cc(runner, cli=r"C:\tools\claude.cmd").complete(system="line1\nline2 & echo", prompt="hi")
    cmd, kw = runner.calls[0]
    assert "--system-prompt" not in cmd
    assert kw["input"].startswith("<instructions>\nline1\nline2 & echo\n</instructions>")


def test_complete_json_does_not_retry_when_backend_is_down():
    bad = {**RESULT, "is_error": True, "result": "Failed to authenticate"}
    runner = StubRunner(bad, bad)
    with pytest.raises(LLMUnavailable):
        complete_json(cc(runner), system="s", prompt="p")
    assert len(runner.calls) == 1


# ------------------------------------------------------------------ schema validation
SCHEMA = {
    "type": "object",
    "required": ["score"],
    "properties": {
        "score": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
}


def test_schema_errors():
    assert schema_errors({"score": 4, "tags": ["a"]}, SCHEMA) == []
    assert schema_errors({"tags": [1]}, SCHEMA) == ["$: missing 'score'", "$.tags[0]: expected string, got int"]
    assert schema_errors({"score": True}, SCHEMA)[0].startswith("$.score: expected integer")
    assert schema_errors({"score": 9}, SCHEMA) == ["$.score: 9 not in [1, 2, 3, 4, 5]"]


def test_complete_json_retries_once_on_schema_mismatch():
    replies = iter(['{"score": "high"}', '{"score": 4}'])
    llm = FakeLLM(lambda s, p: next(replies))
    assert complete_json(llm, system="s", prompt="p", schema=SCHEMA) == {"score": 4}
    assert "expected integer" in llm.calls[1][1]


def test_complete_json_gives_up_after_one_retry():
    llm = FakeLLM(lambda s, p: '{"score": "high"}')
    with pytest.raises(LLMError, match="schema"):
        complete_json(llm, system="s", prompt="p", schema=SCHEMA)
    assert len(llm.calls) == 2


# ------------------------------------------------------------------ one real call (opt-in)
@pytest.mark.live
def test_claude_code_real_call():
    if os.environ.get("FDE_LIVE_LLM") != "1":
        pytest.skip("uses your Claude subscription: set FDE_LIVE_LLM=1 to run")
    if not find_claude_cli():
        pytest.skip("claude CLI not installed")
    out = complete_json(
        ClaudeCodeClient(model=os.environ.get("FDE_CC_MODEL", "sonnet")),
        system="Reply with JSON only.",
        prompt='Return {"answer": <2+2 as a number>}',
        schema={"type": "object", "required": ["answer"]},
    )
    assert out["answer"] == 4


@pytest.mark.parametrize(
    "text,expected",
    [
        ('[{"a": 1}]', [{"a": 1}]),  # a top-level array stays an array
        ('Here {"a": 1} and {"b": 2}', {"a": 1}),  # first object wins
        ('Use {name} as a placeholder. {"a": 1}', {"a": 1}),  # stray braces in prose
        ('```json\n{"a": [1, 2]}\n```', {"a": [1, 2]}),
    ],
)
def test_extract_json_edge_cases(text, expected):
    assert llm_mod.extract_json(text) == expected


def test_schema_integer_accepts_whole_floats_and_rejects_unknown_types():
    assert llm_mod.schema_errors(3.0, {"type": "integer"}) == []
    assert llm_mod.schema_errors(3.5, {"type": "integer"})
    assert llm_mod.schema_errors(True, {"type": "integer"})
    with pytest.raises(ValueError):
        llm_mod.schema_errors(1, {"type": "int"})
