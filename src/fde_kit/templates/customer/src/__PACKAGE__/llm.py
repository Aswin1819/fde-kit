"""LLM client: three interchangeable backends behind one ``complete()`` call.

Pick one with ``LLM_PROVIDER``:

* ``claude_code`` - real Claude through the developer's own Claude Code login
  (their Claude subscription). It runs the installed ``claude`` CLI headlessly.
  **For local testing only.** A deployed or customer-facing system needs an API key.
* ``anthropic``  - the Claude API with ``ANTHROPIC_API_KEY`` (or an ``ant auth login``
  profile). Use it for CI with a secret and for anything deployed.
* ``fake``       - a deterministic stand-in. Tests and offline evals use it.

If ``LLM_PROVIDER`` is unset, ``get_llm()`` decides:

* in CI (``CI`` is set): ``anthropic`` if ``ANTHROPIC_API_KEY`` is set, else ``fake``.
  CI never uses a personal subscription.
* locally: ``claude_code`` if the ``claude`` CLI is installed, else ``anthropic`` if
  a key is set, else ``fake``.

``FDE_FAKE_LLM=1`` forces the fake whatever else is set. The test suite sets it.
Every eval report records which backend ran, so fake numbers are never taken for real ones.

ClaudeClient (API) defaults:
* model ``claude-sonnet-5-6`` (FDE_MODEL to change); effort ``low`` (FDE_EFFORT); judges use
  ``claude-opus-5-6`` (FDE_JUDGE_MODEL), so a judge never grades its own model's work
* server-side refusal fallbacks on (FDE_FALLBACKS=0 to turn off)

ClaudeCodeClient (subscription) defaults:
* model ``sonnet``, the alias for the newest Sonnet (FDE_CC_MODEL to change); judges use
  ``opus`` (FDE_CC_JUDGE_MODEL). On the worked example Sonnet matched Opus quality ~35% faster.
* one turn, no tools, no session saved, user/project customisations off (``--safe-mode``)
* ``ANTHROPIC_API_KEY`` / ``ANTHROPIC_AUTH_TOKEN`` and ``CLAUDECODE`` are removed from the
  subprocess environment, so it can't bill an API key and runs inside a Claude Code session.
  ``CLAUDE_CODE_OAUTH_TOKEN`` passes through when set.
* at most FDE_MAX_LLM_CALLS (default 50) calls per process, because each call uses
  the developer's subscription.
* each ``complete()`` starts the CLI, which costs 4-5 s before the model runs. Wrap
  related calls in ``with session(llm) as s:`` to start it once for all of them.

Every backend redacts PII from the prompt before it leaves the process.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .observability import get_logger, span
from .pii import redact

log = get_logger("llm")
DEFAULT_MODEL = "claude-sonnet-5-6"
DEFAULT_JUDGE_MODEL = "claude-opus-5-6"
CLAUDE_CODE_MODEL = "sonnet"
CLAUDE_CODE_JUDGE_MODEL = "opus"
PROVIDERS = ("claude_code", "anthropic", "fake")


class LLMError(Exception):
    pass


class LLMRefusal(LLMError):
    pass


class LLMUnavailable(LLMError):
    """The backend could not answer (CLI missing, login expired, timeout). Retrying won't help."""


class LLMBudgetExceeded(LLMUnavailable):
    pass


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str | None = None
    latency_ms: float = 0.0


class LLMClient(Protocol):
    name: str
    model: str

    def complete(self, *, system: str, prompt: str, max_tokens: int = 4000) -> LLMResponse: ...


# ------------------------------------------------------------------ Claude API
class ClaudeClient:
    name = "claude"

    def __init__(
        self,
        model: str | None = None,
        *,
        effort: str | None = None,
        redact_pii: bool = True,
        use_fallbacks: bool | None = None,
        client: Any = None,
    ) -> None:
        self.model = model or os.environ.get("FDE_MODEL", DEFAULT_MODEL)
        self.effort = effort or os.environ.get("FDE_EFFORT", "low")
        self.redact_pii = redact_pii
        self.use_fallbacks = (os.environ.get("FDE_FALLBACKS", "1") != "0") if use_fallbacks is None else use_fallbacks
        if client is None:
            import anthropic  # imported lazily so tests never need the SDK

            client = anthropic.Anthropic()  # resolves ANTHROPIC_API_KEY / ant auth profile; SDK retries 429/5xx
        self._client = client

    def complete(self, *, system: str, prompt: str, max_tokens: int = 4000) -> LLMResponse:
        if self.redact_pii:
            prompt = redact(prompt)
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self.effort},
        )
        with span("llm.complete", model=self.model, effort=self.effort) as sp:
            started = time.perf_counter()
            if self.use_fallbacks:
                resp = self._client.beta.messages.create(
                    **kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
                )
            else:
                resp = self._client.messages.create(**kwargs)
            latency = round((time.perf_counter() - started) * 1000, 1)
            usage = getattr(resp, "usage", None)
            sp.set(
                stop_reason=resp.stop_reason,
                latency_ms=latency,
                input_tokens=getattr(usage, "input_tokens", 0),
                output_tokens=getattr(usage, "output_tokens", 0),
            )
        if resp.stop_reason == "refusal":
            raise LLMRefusal(f"Model declined the request ({getattr(resp, 'stop_details', None)})")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        if resp.stop_reason == "max_tokens":
            log.warning("response truncated at max_tokens", extra={"max_tokens": max_tokens})
        return LLMResponse(
            text=text,
            model=getattr(resp, "model", self.model),
            input_tokens=getattr(usage, "input_tokens", 0),
            output_tokens=getattr(usage, "output_tokens", 0),
            stop_reason=resp.stop_reason,
            latency_ms=latency,
        )


# ------------------------------------------------------------------ Claude Code CLI (subscription)
#: Flags that keep each call a single, tool-free, unsaved, unconfigured completion.
CLAUDE_CODE_FLAGS = ["--max-turns", "1", "--tools", "", "--safe-mode", "--no-session-persistence"]
#: Removed from the subprocess env: no API-key billing, and no nested-session guard.
CLAUDE_CODE_STRIP_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE")


def find_claude_cli() -> str | None:
    """Path to the ``claude`` CLI (FDE_CLAUDE_CLI overrides), or None.

    On Windows, npm installs a ``claude.cmd`` shim. Calling it means every
    argument goes through cmd.exe parsing, so we call the ``claude.exe`` it wraps.
    """
    path = os.environ.get("FDE_CLAUDE_CLI") or shutil.which("claude")
    if not path:
        return None
    if path.lower().endswith((".cmd", ".bat")):
        exe = Path(path).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if exe.exists():
            return str(exe)
    return path


class ClaudeCodeClient:
    """Real Claude via ``claude -p --output-format json``, billed to the developer's subscription."""

    name = "claude_code"
    _calls = 0
    _lock = threading.Lock()

    def __init__(
        self,
        model: str | None = None,
        *,
        cli: str | None = None,
        effort: str | None = None,
        timeout: float | None = None,
        max_calls: int | None = None,
        redact_pii: bool = True,
        runner: Callable[..., Any] | None = None,
    ) -> None:
        self.model = model or os.environ.get("FDE_CC_MODEL", CLAUDE_CODE_MODEL)
        self.cli = cli or find_claude_cli()
        if not self.cli:
            raise LLMUnavailable(
                "LLM_PROVIDER=claude_code but the `claude` CLI was not found on PATH "
                "(install Claude Code, or set FDE_CLAUDE_CLI)"
            )
        self.effort = effort or os.environ.get("FDE_EFFORT", "low")
        self.timeout = timeout or float(os.environ.get("FDE_CC_TIMEOUT", "300"))
        self.max_calls = max_calls if max_calls is not None else int(os.environ.get("FDE_MAX_LLM_CALLS", "50"))
        self.redact_pii = redact_pii
        self._run = runner or subprocess.run
        self._via_shell = self.cli.lower().endswith((".cmd", ".bat"))

    @classmethod
    def calls_used(cls) -> int:
        return cls._calls

    @classmethod
    def reset_budget(cls) -> None:
        with cls._lock:
            cls._calls = 0

    def _take_budget(self) -> None:
        with ClaudeCodeClient._lock:
            if ClaudeCodeClient._calls >= self.max_calls:
                raise LLMBudgetExceeded(
                    f"claude_code call budget used up ({self.max_calls} per run, FDE_MAX_LLM_CALLS). "
                    "This mode uses your subscription: run a smaller eval subset."
                )
            ClaudeCodeClient._calls += 1

    def command(self, system: str) -> list[str]:
        if not self.cli:
            raise LLMUnavailable("Claude Code CLI not found: install it, or set LLM_PROVIDER=anthropic|fake.")
        cmd = [self.cli, "-p", "--output-format", "json", "--model", self.model, *CLAUDE_CODE_FLAGS]
        if self.effort:
            cmd += ["--effort", self.effort]
        if not self._via_shell:  # through cmd.exe, a multi-line argument is unsafe: system goes on stdin instead
            cmd += ["--system-prompt", system]
        cmd += shlex.split(os.environ.get("FDE_CC_EXTRA_ARGS", ""))
        return cmd

    @staticmethod
    def env() -> dict[str, str]:
        env = dict(os.environ)
        for key in CLAUDE_CODE_STRIP_ENV:
            env.pop(key, None)
        return env

    def complete(self, *, system: str, prompt: str, max_tokens: int = 4000) -> LLMResponse:
        # max_tokens is accepted for interface parity; the CLI has no output cap flag.
        if self.redact_pii:
            prompt = redact(prompt)
        stdin = f"<instructions>\n{system}\n</instructions>\n\n{prompt}" if self._via_shell else prompt
        self._take_budget()
        with span("llm.complete", model=self.model, provider=self.name) as sp:
            started = time.perf_counter()
            try:
                proc = self._run(
                    self.command(system),
                    input=stdin,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.timeout,
                    env=self.env(),
                    cwd=tempfile.gettempdir(),
                )
            except subprocess.TimeoutExpired as exc:
                raise LLMUnavailable(f"claude CLI timed out after {self.timeout:.0f}s") from exc
            except OSError as exc:
                raise LLMUnavailable(f"could not start the claude CLI ({self.cli}): {exc}") from exc
            latency = round((time.perf_counter() - started) * 1000, 1)
            data = self._parse(proc)
            in_tok, out_tok, model = _usage(data, self.model)
            sp.set(
                latency_ms=latency,
                input_tokens=in_tok,
                output_tokens=out_tok,
                resolved_model=model,
                stop_reason=data.get("stop_reason"),
            )
        if data.get("stop_reason") == "refusal":
            raise LLMRefusal("Model declined the request (claude_code)")
        return LLMResponse(
            text=str(data.get("result") or ""),
            model=model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            stop_reason=data.get("stop_reason"),
            latency_ms=latency,
        )

    @staticmethod
    def _parse(proc: Any) -> dict[str, Any]:
        out = (proc.stdout or "").strip()
        data: Any = None
        if out:
            try:
                data = json.loads(out)
            except json.JSONDecodeError:
                last = out.splitlines()[-1]  # tolerate warnings printed before the JSON line
                try:
                    data = json.loads(last)
                except json.JSONDecodeError:
                    data = None
        if isinstance(data, list):  # some versions emit a list of events; the last one is the result
            data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), None)
        if not isinstance(data, dict):
            err = (proc.stderr or out or "").strip()[:300]
            raise LLMUnavailable(f"claude CLI returned no JSON result (exit {proc.returncode}): {err!r}")
        return ClaudeCodeClient._check(data)

    @staticmethod
    def _check(data: dict[str, Any]) -> dict[str, Any]:
        """Raise LLMUnavailable for an error result (with a login hint where it fits)."""
        if data.get("is_error"):
            msg = str(data.get("result") or data.get("subtype") or "unknown error")
            hint = ""
            if "claude auth login" not in msg and any(w in msg.lower() for w in ("authenticat", "log in", "login")):
                hint = " -> run `claude auth login` (or set CLAUDE_CODE_OAUTH_TOKEN), then retry"
            raise LLMUnavailable(f"Claude Code call failed: {msg[:300]}{hint}")
        return data

    def open_session(self) -> ClaudeCodeSession:
        """One CLI process for several calls (see ``session()``)."""
        return ClaudeCodeSession(self)


#: System prompt of a session process. Each turn carries its own instructions.
SESSION_SYSTEM = (
    "You are called by a program. Each user message carries its own <instructions>. "
    "Follow only the instructions in the latest message; earlier turns are finished, separate tasks."
)


class ClaudeCodeSession:
    """Several calls through one long-lived ``claude -p --input-format stream-json`` process.

    Starting the CLI costs about 4-5 s per process, more than a short model call. A
    session pays it once: later turns cost about the model time alone. The process
    keeps the conversation, so a session is for one unit of work (one request, one
    record), not a whole batch. It restarts after FDE_CC_SESSION_TURNS turns (default 6)
    to keep the context small. Budget, PII redaction and error handling match
    ``ClaudeCodeClient.complete``.
    """

    def __init__(self, client: ClaudeCodeClient, *, popen: Callable[..., Any] | None = None) -> None:
        self.client = client
        self.name = client.name
        self.model = client.model
        self.max_turns = int(os.environ.get("FDE_CC_SESSION_TURNS", "6"))
        self._popen = popen or subprocess.Popen
        self._proc: Any = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=20)
        self._lock = threading.Lock()
        self.turns = 0
        self.processes_started = 0

    def command(self) -> list[str]:
        c = self.client
        if not c.cli:
            raise LLMUnavailable("Claude Code CLI not found: install it, or set LLM_PROVIDER=anthropic|fake.")
        cmd = [c.cli, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        cmd += ["--model", self.model, *CLAUDE_CODE_FLAGS]
        if c.effort:
            cmd += ["--effort", c.effort]
        cmd += ["--system-prompt", SESSION_SYSTEM]  # one line: safe through cmd.exe as well
        return cmd + shlex.split(os.environ.get("FDE_CC_EXTRA_ARGS", ""))

    def _start(self) -> None:
        self.close()
        self._lines = queue.Queue()
        try:
            proc = self._popen(
                self.command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=ClaudeCodeClient.env(),
                cwd=tempfile.gettempdir(),
                bufsize=1,
            )
        except OSError as exc:
            raise LLMUnavailable(f"could not start the claude CLI ({self.client.cli}): {exc}") from exc
        lines = self._lines

        def pump(stream: Any, sink: Callable[[str | None], None]) -> None:
            try:
                for line in stream:
                    sink(line)
            except (OSError, ValueError):
                pass
            sink(None)

        threading.Thread(target=pump, args=(proc.stdout, lines.put), daemon=True).start()
        if proc.stderr is not None:
            threading.Thread(
                target=pump, args=(proc.stderr, lambda s: s is not None and self._stderr.append(s)), daemon=True
            ).start()
        self._proc, self.turns = proc, 0
        self.processes_started += 1

    def _result(self, deadline: float) -> dict[str, Any]:
        while True:
            try:
                line = self._lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                self.close()
                raise LLMUnavailable(f"claude CLI timed out after {self.client.timeout:.0f}s") from None
            if line is None:
                self._proc = None
                tail = "".join(self._stderr).strip()[-300:]
                raise LLMUnavailable(f"claude CLI exited before answering: {tail!r}")
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue  # stray warning line
            if isinstance(event, dict) and event.get("type") == "result":
                return ClaudeCodeClient._check(event)

    def complete(self, *, system: str, prompt: str, max_tokens: int = 4000) -> LLMResponse:
        if self.client.redact_pii:
            prompt = redact(prompt)
        content = f"<instructions>\n{system}\n</instructions>\n\n{prompt}"
        message = json.dumps({"type": "user", "message": {"role": "user", "content": content}})
        with self._lock:
            if self._proc is None or self._proc.poll() is not None or self.turns >= self.max_turns:
                self._start()
            self.client._take_budget()
            with span("llm.complete", model=self.model, provider=self.name, session_turn=self.turns + 1) as sp:
                started = time.perf_counter()
                try:
                    self._proc.stdin.write(message + "\n")
                    self._proc.stdin.flush()
                except (OSError, ValueError) as exc:
                    self._proc = None
                    raise LLMUnavailable(f"claude CLI stopped accepting input: {exc}") from exc
                data = self._result(time.monotonic() + self.client.timeout)
                self.turns += 1
                latency = round((time.perf_counter() - started) * 1000, 1)
                in_tok, out_tok, model = _usage(data, self.model)
                sp.set(latency_ms=latency, input_tokens=in_tok, output_tokens=out_tok, resolved_model=model)
        if data.get("stop_reason") == "refusal":
            raise LLMRefusal("Model declined the request (claude_code)")
        return LLMResponse(
            text=str(data.get("result") or ""),
            model=model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            stop_reason=data.get("stop_reason"),
            latency_ms=latency,
        )

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.wait(timeout=5)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            proc.kill()

    def __enter__(self) -> ClaudeCodeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _usage(data: dict[str, Any], default_model: str) -> tuple[int, int, str]:
    usage = data.get("usage") or {}
    in_tok = sum(
        int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    )
    model = next(iter(data.get("modelUsage") or {}), default_model)
    return in_tok, int(usage.get("output_tokens") or 0), model


@contextmanager
def session(llm: LLMClient) -> Iterator[LLMClient]:
    """Run several related calls as one unit of work.

    ``claude_code`` keeps one CLI process for the block, which saves the 4-5 s start-up
    on every call after the first. The other backends have no start-up cost and are
    yielded unchanged::

        with session(llm) as s:
            plan = complete_json(s, system=PLAN, prompt=...)
            answer = complete_json(s, system=ANSWER, prompt=...)
    """
    opener = getattr(llm, "open_session", None)
    if opener is None:
        yield llm
        return
    s = opener()
    try:
        yield s
    finally:
        s.close()


# ------------------------------------------------------------------ fake
Responder = Callable[[str, str], str]


class FakeLLM:
    """Deterministic stand-in. ``responder(system, prompt) -> text``.

    The default responder echoes a short JSON acknowledgement so pipelines run
    end to end. Real projects pass a heuristic responder that mimics the task
    (see the worked example) so offline evals exercise the scoring code.
    """

    name = "fake"

    def __init__(self, responder: Responder | None = None, model: str = "fake-llm") -> None:
        self.responder = responder or (lambda system, prompt: json.dumps({"summary": redact(prompt)[:200]}))
        self.model = model
        self.calls: list[tuple[str, str]] = []

    def complete(self, *, system: str, prompt: str, max_tokens: int = 4000) -> LLMResponse:
        with span("llm.complete", model=self.model):
            self.calls.append((system, prompt))
            text = self.responder(system, prompt)
        return LLMResponse(text=text, model=self.model, stop_reason="end_turn")


# ------------------------------------------------------------------ selection
def resolve_provider() -> str:
    if os.environ.get("FDE_FAKE_LLM", "0") == "1":
        return "fake"
    explicit = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if explicit:
        if explicit not in PROVIDERS:
            raise LLMError(f"LLM_PROVIDER={explicit!r}: use one of {', '.join(PROVIDERS)}")
        return explicit
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    if os.environ.get("CI"):
        return "anthropic" if has_key else "fake"
    if find_claude_cli():
        return "claude_code"
    return "anthropic" if has_key else "fake"


def get_llm(fake_responder: Responder | None = None, *, role: str = "main") -> LLMClient:
    """The configured backend. ``role="judge"`` picks the judge model where one is configured."""
    provider = resolve_provider()
    if provider == "claude_code":
        model = (
            os.environ.get("FDE_CC_JUDGE_MODEL", CLAUDE_CODE_JUDGE_MODEL)
            if role == "judge"
            else os.environ.get("FDE_CC_MODEL", CLAUDE_CODE_MODEL)
        )
        return ClaudeCodeClient(model)
    if provider == "anthropic":
        return ClaudeClient(os.environ.get("FDE_JUDGE_MODEL", DEFAULT_JUDGE_MODEL) if role == "judge" else None)
    return FakeLLM(fake_responder)


# ------------------------------------------------------------------ JSON output
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)
_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "boolean": (bool,),
    "integer": (int,),
    "number": (int, float),
    "null": (type(None),),
}


_DECODER = json.JSONDecoder()


def extract_json(text: str) -> Any:
    """Parse the first JSON object/array in a model response (tolerates ``` fences and prose).

    Fenced blocks are tried first. Otherwise every ``{`` or ``[`` is tried in order and
    the first one that starts a complete JSON value wins, so stray braces in prose
    ("use {name}") and a second object later in the text do not break parsing.
    """
    candidates = [m.group(1) for m in _FENCE.finditer(text)] + [text]
    for cand in candidates:
        for i, ch in enumerate(cand):
            if ch not in "{[":
                continue
            try:
                value, _end = _DECODER.raw_decode(cand, i)
            except json.JSONDecodeError:
                continue
            if isinstance(value, (dict, list)):
                return value
    raise LLMError(f"No JSON found in model output: {text[:200]!r}")


def _is_type(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return name == "boolean"
    if name == "integer":  # JSON has one number type: 3.0 is a valid integer
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    return isinstance(value, _TYPES[name])


def schema_errors(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Check ``value`` against a small JSON Schema subset: type, required, properties, items, enum."""
    errors: list[str] = []
    want = schema.get("type")
    if want:
        names = want if isinstance(want, list) else [want]
        unknown = [n for n in names if n not in _TYPES]
        if unknown:
            raise ValueError(f"schema_errors: unsupported type(s) {unknown} at {path}")
        ok = any(_is_type(value, n) for n in names)
        if not ok:
            return [f"{path}: expected {'/'.join(names)}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        errors += [f"{path}: missing {k!r}" for k in schema.get("required", []) if k not in value]
        for key, sub in (schema.get("properties") or {}).items():
            if key in value:
                errors += schema_errors(value[key], sub, f"{path}.{key}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            errors += schema_errors(item, schema["items"], f"{path}[{i}]")
    return errors


def complete_json(
    llm: LLMClient, *, system: str, prompt: str, max_tokens: int = 4000, schema: dict[str, Any] | None = None
) -> Any:
    """Ask for JSON (optionally checked against ``schema``); on a bad answer retry once, saying what was wrong."""

    def attempt(p: str) -> Any:
        value = extract_json(llm.complete(system=system, prompt=p, max_tokens=max_tokens).text)
        problems = schema_errors(value, schema) if schema else []
        if problems:
            raise LLMError("JSON does not match the schema: " + "; ".join(problems[:5]))
        return value

    try:
        return attempt(prompt)
    except (LLMRefusal, LLMUnavailable):
        raise  # retrying the same prompt won't fix a refusal, a login or a budget
    except LLMError as exc:
        log.warning("model returned unusable JSON, retrying once", extra={"error": str(exc)[:200]})
        nudge = f"\n\nYour previous answer was not usable ({str(exc)[:300]}). Return ONLY valid JSON, no prose."
        return attempt(prompt + nudge)
