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
