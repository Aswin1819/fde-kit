# Decisions

Decisions that would normally go to the user, scored and recorded instead of asked. Scores are 1-5
(higher is better) on the criteria that matter for this project: a portfolio piece reviewed by
founders and FDE interviewers, used for real 2-3 day integrations.

## D1. Target API for the worked example: Hugging Face Hub

Constraint: public, well known, **no account or key**, relevant to AI startups.

| Option | No key | AI-startup relevance | Friction to find | Workflow where Claude adds value | Rate limit headroom | Total |
|---|---|---|---|---|---|---|
| **Hugging Face Hub API** | 5 | 5 | 5 (8 found) | 5 (requirements -> license-safe shortlist) | 4 (500/300 s) | **24** |
| arXiv API | 5 | 3 | 3 (Atom XML, slow) | 4 (paper triage) | 2 (1 req / 3 s) | 17 |
| OpenAlex | 5 | 2 | 3 | 3 | 5 | 18 |
| GitHub REST (unauthenticated) | 4 | 3 | 2 (well-trodden) | 3 | 1 (60/hour) | 13 |
| PyPI JSON API | 5 | 2 | 2 | 2 | 5 | 16 |

Why HF: every AI startup touches it; "which open model can we legally ship?" is a real, recurring,
costly question; and the API turned out to have concrete, demonstrable friction (silent `language=`,
401-for-missing, unbounded `cardData`). The workflow mixes LLM judgment with hard, code-enforced rules,
which is the pattern founders want to see.

## D2. Templating: token replacement, not Jinja/Copier/Cookiecutter

| Option | Readable templates | Dependencies | Testability | Power | Total |
|---|---|---|---|---|---|
| **`__TOKEN__` replacement (stdlib)** | 5 (templates are plain Python) | 5 (none) | 5 | 2 | **17** |
| Jinja2 | 3 (`{{ }}` breaks linters) | 3 | 4 | 5 | 15 |
| Copier / Cookiecutter | 3 | 2 | 3 | 5 (updates, prompts) | 13 |

Trade-off accepted: no conditional sections. If that's needed later, Copier's "update" feature is the
reason to switch (DECISIONS row to revisit).

## D3. Eval stack: own small harness + promptfoo config (optional), not Langfuse

| Option | Runs offline in CI | Setup cost | Learnable by reading | Viewer / collaboration | Total |
|---|---|---|---|---|---|
| **Own harness (~250 lines) + promptfoo config** | 5 | 5 | 5 | 3 (promptfoo viewer optional) | **18** |
| promptfoo only | 3 (needs Node) | 4 | 3 | 5 | 15 |
| Langfuse datasets + evals | 2 (server or account) | 2 | 3 | 5 | 12 |

Langfuse needs an account or a self-hosted server (hard limit: no accounts). Traces still reach Langfuse
or any OTel backend through `OTEL_EXPORTER_OTLP_ENDPOINT` (Langfuse accepts OTLP), so the wiring is there.

## D4. Fixture testing: own record/replay transport, not vcrpy/respx

| Option | Credential stripping | httpx native | Deps | Readable | Total |
|---|---|---|---|---|---|
| **`FixtureTransport` (~120 lines)** | 5 (headers + query params, excluded from match key) | 5 | 5 | 5 | **20** |
| vcrpy | 4 (configurable) | 3 | 3 | 3 | 13 |
| respx (mocks only) | n/a (no recording) | 5 | 4 | 4 | 13 |

## D5. LLM defaults

- Model `claude-sonnet-5-6` (given in the brief), override with `FDE_MODEL`.
- `output_config.effort="low"`: Sonnet 5.6 always thinks; these are short extraction/rationale calls.
- Server-side refusal fallbacks on (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`), off with `FDE_FALLBACKS=0`.
- JSON via prompt + tolerant parsing + one retry, rather than `output_config.format` structured outputs:
  works with the fake client and any model unchanged. Structured outputs are the upgrade path (LEARNING exercise).
- **Unverified:** no `ANTHROPIC_API_KEY` in the build environment, so the API path ran only against a stub
  (unit tests). For local real calls see D9.

## D6. Fake LLM is deliberately imperfect

The offline fake uses keyword rules, so the eval shows realistic failures (75% task accuracy) and the
scorers, failure list and tag breakdown are exercised. A perfect fake would make the eval meaningless.
Every report labels fake runs.

## D7. Example-specific decisions

See `examples/hf-model-scout/docs/DECISIONS.md` (cardData, license policy, language filter, pinned eval date, baseline design, thresholds).

## D8. Engineering details

| Decision | Why |
|---|---|
| CLI has zero runtime deps (argparse, tomllib) | installs anywhere; nothing to break |
| Template dotfiles named `dot-*` | setuptools package-data globs skip dotfiles; a test guards it |
| Throttle runs only before real network calls when fixtures are on | example suite: 72 s -> 32 s |
| Inner HTTP transport created lazily in replay | SSL context creation cost ~0.7 s per connector on Windows; 32 s -> 3 s |
| Query params accept lists of tuples | real APIs repeat keys (`filter=de&filter=license:mit`, `expand[]=...`) |
| Unknown / `other` license = not commercially usable | a false "safe" is costlier than a false "review" |

## D9. Real LLM calls during local testing: the Claude Code CLI

Constraint (from the user): test locally on the developer's own Claude subscription; the API-key path comes later.

| Option | Uses the subscription | Extra dependency | Isolation from the user's setup | Testable offline | Matches deployed path | Total |
|---|---|---|---|---|---|---|
| **`claude -p --output-format json` subprocess** | 5 | 5 (none; the CLI is already installed) | 4 (`--safe-mode`, no tools, temp cwd) | 5 (stub runner) | 3 | **22** |
| `claude-agent-sdk` Python package | 5 | 2 (new package; spawns the same CLI) | 4 | 3 (async API to stub) | 3 | 17 |
| Require an API key now | 1 | 4 | 5 | 5 | 5 | 20, but blocked: no key yet |

Details that matter:
- `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` are removed from the subprocess env so it can't bill an API
  key; `CLAUDECODE` is removed so it runs from inside a Claude Code session.
- On Windows the npm `claude.cmd` shim is bypassed for the `claude.exe` it wraps, so prompts never go
  through cmd.exe parsing.
- `--bare` was rejected: it skips keychain reads, which breaks the subscription login. `--safe-mode`
  turns off CLAUDE.md, hooks, plugins and MCP while keeping auth.
- Calls are capped per process (`FDE_MAX_LLM_CALLS`, default 50); the example's real run uses 12 cases (~36 calls).
- CI never selects it; deployed systems must use an API key. The README and runbook say so.

## D10. Fixing a 16.7% real-Claude pass rate: product first, grader second

The first 12-case real-Claude run passed 2 of 12 cases (judge 0.54). Options, scored 1-5 on honesty,
user value and effort:

| Option | Honesty | User value | Effort | Total |
|---|---|---|---|---|
| Lower the judge threshold from 0.75 to 0.5 | 1 | 1 | 5 | 7 |
| Fix the causes in the product (pool size, zero-shot path, prompt), the scoring bug and the two wrong gold labels; keep the threshold | 5 | 5 | 3 | 13 |
| Same, plus define the rubric's missing 2 and 4 levels, and re-score with the old rubric to show the split | 5 | 5 | 3 | 13 + attribution |

Chosen: the third. The threshold stays at 0.75 (a 4 on the 1-5 scale). The rubric only gained anchors for
the levels it already scored on; the old-rubric re-score (judge 0.71, 8 of 12 cases) is reported next to
the new one (0.81, 11 of 12) so nobody has to trust the grader change. Gold labels changed only where they
contradicted the written requirements rule (no language stated -> empty list).

## D11. Cutting real-Claude latency: one CLI process per request

A profile showed 9 of 18 seconds per request went to starting the `claude` CLI twice (about 4.5 s each,
whatever the flags). Options, scored 1-5:

| Option | Latency saved | Quality risk (5 = none) | Complexity (5 = least) | Works on the subscription | Total |
|---|---|---|---|---|---|
| **One long-lived `claude -p --input-format stream-json` process per request (`session()`)** | 4 | 5 | 3 | 5 | **17** |
| Start the second process early, while the first call runs | 1 (the CLI waits for input, then starts) | 5 | 2 | 5 | 13, measured: no gain |
| `--bare` mode | 3 | 5 | 5 | 1 (needs an API key) | 14, unusable |
| Merge the two calls into one | 4 | 1 (the search needs the parsed requirements first) | 3 | 5 | 13 |

Chosen: the session. It keeps the conversation inside the process, so a session is for one unit of work,
not a whole batch; it restarts after 6 turns (`FDE_CC_SESSION_TURNS`). Every turn still counts against the
call budget and is PII-redacted. Other backends ignore it: they have no start-up cost.

## D12. Sonnet for claude_code, Opus as the judge

Same 12 cases, scored by the same Opus judge so the comparison is fair:

| Worker model | Usefulness (Opus judge) | Cases at 4/5 or better | p50 |
|---|---|---|---|
| Opus (step 8 outputs) | 0.75 | 10 of 12 | 19.2 s (before the session) |
| **Sonnet, shorter rationale, session** | **0.77 and 0.79 (two runs)** | **11 of 12 (both)** | **12.6 s and 13.4 s** |

Chosen: Sonnet. Quality held and it is faster; it also matches the API default (`claude-sonnet-5-6`).
The judge moved from Sonnet to Opus on both backends (`CLAUDE_CODE_JUDGE_MODEL`, `DEFAULT_JUDGE_MODEL`),
because a model grading its own model's output scored it higher (0.85 with a Sonnet judge vs 0.77 with an
Opus judge, same outputs). Reports now carry the stricter number.

## D13. Shorter rationales without changing the judge

The rationale was the largest single cost (about 700 output tokens). It now asks for one sentence of at
most 140 characters and up to 3 risks of at most 70 characters, because the reader sees each model's
license, size and downloads next to the text. The judge rubric did not change: it still rewards concrete
facts and named risks, so a shorter answer had to earn the same score.

## D14. Models with no size information under a size cap

A real run with a 1-million-parameter cap returned 1.8B and 7B GGUF models: the Hub had no size metadata
for them. Options:

| Option | Honest | Keeps useful models | Total |
|---|---|---|---|
| Drop every model with no metadata when a cap is set | 4 | 1 (hides many classic models with no safetensors file) | 5 |
| **Read the size from the model name when metadata is missing ("1.8B", "300M"); keep the rest with a "size unknown" flag** | 5 | 4 | **9** |
| Keep everything with a flag (old behaviour) | 2 | 5 | 7 |

Chosen: the second. A size read from the name is flagged as such. Language codes the Hub does not know
are no longer cut to two letters ("tlh", Klingon, used to become "tl", Tagalog); they produce a warning.

## D15. Edge-case defaults that needed a human decision

| Question | Decision | Why |
|---|---|---|
| Customer names with accents | fold to plain letters (é -> e, ß -> ss) | readable folder and package names; the full name stays in the docs |
| Very long customer names | slug cut to 40 characters at a word boundary | stays under Windows' 260-character path limit with the deepest template file |
| Free text with emails in recorded fixtures | `doctor` warns; the recorder does not rewrite text | rewriting free text makes fixtures less realistic; a person should decide |
| Line length in generated repos | `ruff format` owns it; E501 is off | a long customer name in a docstring must not fail the customer's first commit |
| 403 with an exhausted rate-limit window | treated as 429 (wait, retry, then `RateLimitedError`) | GitHub and others use 403 this way; reporting `AuthError` sent people after credentials |
| Use cases shorter than 12 letters or digits | refused before any call (exit 2) | an empty request used to spend two calls and return nonsense; counting characters keeps CJK text working |
| The example CLI when the Hub or the LLM fails | one-line error, exit 3 | a traceback is not something to show a product team |
| Pipe output encoding on Windows (`Café` shows as `Caf�` when piped) | first deferred; fixed in D16 | a real console was fine, but a pipe also crashed on names outside cp1252 |

## D16. UTF-8 on Windows pipes, and an advisory macOS job

**Encoding.** A Windows pipe or redirect gets the ANSI code page (cp1252), not UTF-8. "Café" then
reaches a UTF-8 reader (Git Bash, a file opened as UTF-8, another Python process) as "Caf�", and a
name outside cp1252 ("Łódź", "株式会社") crashes the CLI with `UnicodeEncodeError`.

| Option | Fixes the crash | Readable in UTF-8 readers | Respects the user's choice | Total |
|---|---|---|---|---|
| Leave it (old D15) | 1 | 1 | 5 | 7 |
| `errors="replace"` on the code page | 5 | 2 ("?" instead of letters) | 5 | 12 |
| **Switch stdout/stderr to UTF-8 (`backslashreplace`) unless `PYTHONIOENCODING` is set** | 5 | 5 | 4 | **14** |

Chosen: the third, in the kit (`_term.utf8_stdio`) and in generated repos (`console.utf8_stdio`, called
by every entry point). Streams that are already UTF-8 are untouched. Cost: Windows PowerShell 5.1
decodes native output with its own console encoding, so it may show "CafÃ©" when piping; set
`[Console]::OutputEncoding = [Text.UTF8Encoding]::new()` there, or `PYTHONIOENCODING=cp1252:replace`
to get the old bytes back.

**macOS CI.** The first macOS job failed after 15 minutes because GitHub never assigned it a runner;
none of the code ran. A job that cannot start should not make every run red, so the macOS entry is
`continue-on-error` with a 20-minute cap. Its own result stays visible per job. macOS stays unverified
until a run gets a runner.
