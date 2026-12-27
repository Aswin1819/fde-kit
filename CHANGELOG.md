# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning: [SemVer](https://semver.org/).

## [Unreleased]
### Changed (latency and quality)
- `session(llm)` in generated repos and the example: the `claude_code` backend keeps one
  `claude -p --input-format stream-json` process for the calls of one request, saving the 4-5 s CLI
  start-up on every call after the first. Restarts after `FDE_CC_SESSION_TURNS` (6) turns. Other backends
  are unchanged. Model Scout uses one session per request.
- `claude_code` defaults to `sonnet` (was `opus`); judges default to Opus on both backends
  (`CLAUDE_CODE_JUDGE_MODEL=opus`, `DEFAULT_JUDGE_MODEL=claude-opus-5-6`) so a judge never grades its own model.
- Model Scout's rationale asks for one sentence (max 140 chars) and up to 3 short risks.
- Result on the 12 real cases: p50 19.2 s -> 13.4 s, p95 23.6 s -> 14.8 s, usefulness 0.75 -> 0.79 and
  pass rate 83.3% -> 91.7% under the same Opus judge. See `docs/scenarios.md` (scenario 4) and D11-D13.

### Added (real-world scenarios)
- `docs/scenarios.md` (7 scenarios run end to end) and `docs/edge-cases.md` (58 cases, 20 fixed with tests).
- Generated repos ship `.pre-commit-config.yaml` (hygiene hooks, private-key check, ruff).
- `UnexpectedResponseError` for a 2xx answer that is not JSON (an SSO login page, a proxy error).
- `fde-kit doctor` warns about email addresses left in recorded fixtures.
- Kit CI runs one macOS job (advisory: GitHub sometimes has no macOS runner).
- The kit CLI and generated repos write UTF-8 to pipes on Windows (was cp1252: `Caf�`, or a crash on
  names such as "Łódź"); `PYTHONIOENCODING` still wins. Generated repos gain `console.py`.
- The path-limit test no longer fakes `os.name`, which broke it on Linux with Python 3.13.

### Fixed (real-world scenarios)
- Accented customer names fold to plain letters (`cafe-ole-gmbh`, not `caf-ol-gmbh`); slugs are capped at
  40 characters so long names stay under Windows' 260-character path limit; a too-deep `--dir` gets a hint.
- A 403 with an exhausted rate-limit window (GitHub) waits and retries like a 429 instead of raising `AuthError`.
- A fresh scaffold passes its own `ruff check` / `ruff format` for any name length.
- The example workflow shortens over-long summaries at a word boundary and skips empty records.
- `doctor` reports an `sk-ant-` key once (it also matched the OpenAI pattern).
- Model Scout: refuses an empty use case before any call; enforces a size cap with sizes read from model
  names when metadata is missing; no longer cuts unknown language codes to another language (Klingon "tlh"
  became Tagalog "tl"); prints one-line errors with exit 3 instead of a traceback; validates `--top`.

### Added
- CLI: coloured output (honours `NO_COLOR` / `FORCE_COLOR`), `error:` + `hint:` messages with a next step,
  `--help` examples on every command, documented exit codes (0 / 1 / 2 / 130), `python -m fde_kit`.
- Lint and type checks: ruff (lint + format) and mypy for the kit; ruff config and a lint step in CI for
  generated repos and the example. `.gitattributes` normalises line endings to LF.
- `docs/images/demo.svg`, rendered from a real CLI run by `docs/images/make_demo.py`.
- `claude_code` LLM backend in generated repos and the example: runs the installed `claude` CLI headlessly
  (`-p --output-format json`, one turn, no tools, no saved session, `--safe-mode`) on the developer's own
  Claude subscription. API-key env vars are stripped from the subprocess; `CLAUDE_CODE_OAUTH_TOKEN` passes through.
  Capped at `FDE_MAX_LLM_CALLS` (50) calls per run. For local testing only.
- `LLM_PROVIDER=claude_code|anthropic|fake` with auto-selection (CI never uses a subscription).
- `complete_json(..., schema=...)`: small JSON Schema check, one retry that names the problem; no retry
  when the backend is down (`LLMUnavailable`).
- `get_llm(role="judge")` (Claude Code judge defaults to `sonnet`), `evals.subset()` and `--limit` in eval
  runners; real-subscription reports go to `evals/reports/claude_code/` and are labelled as such.

### Changed
- `PLAYBOOK.md`, `LEARNING.md` and `DECISIONS.md` moved into `docs/`.
- Idempotency keys default to a fresh UUID per logical call (kept across its retries). The content-derived
  key is opt-in via `idempotency_key=derive_idempotency_key(...)`, so two deliberate identical writes are two writes.
- Page-number and offset pagination walk to an empty page by default (`stop_on_short_page=True` restores
  the old, cheaper behaviour for APIs that always honour the page size); offset advances by items received.
- Package metadata: single-sourced version, project URLs, PEP 639 license fields, `py.typed`.

### Changed (visuals)
- Design tokens in `docs/design/` (built with the ui-ux-pro-max design-system skill). They cover slate
  neutrals, Inter and JetBrains Mono (embedded, OFL), semantic colours and a blue accent, in light and dark.
  `check_contrast.py` confirms that all 74 text pairs meet WCAG AA.
- The README demo, the guide PDF and the guide diagrams now draw from the tokens. Diagrams render after
  Inter loads (`render_diagrams.cjs` replaces mermaid-cli), so labels are no longer clipped. The command,
  error and success nodes use the accent and semantic colours, each with a text label.
- New repo banner (`docs/images/banner-{dark,light}-1280x640.png`, from `make_banner.py`) for the GitHub
  social preview and the README header.

### Fixed
- Model Scout example: the real-Claude 12-case pass rate went from 16.7% to 91.7% (judge 0.54 -> 0.81;
  0.71 and 66.7% when the new outputs are scored with the old rubric). Causes fixed: the rationale step saw
  only the 8 most-downloaded candidates (now 20, with task, tags and training datasets); no
  `zero-shot-classification` path for a team's own categories (new `alt_tasks`); the language scorer read a
  display list cut to 8 tags; two gold labels expected English where none was stated; the judge rubric had no
  anchors for scores 2 and 4. See `docs/DECISIONS.md` D10.
- Pagination silently truncated results when the server capped the page size, and looped forever on a
  repeated cursor; a next link to another host is now refused (it would have carried the auth headers).
- POST/PATCH without an idempotency key were retried after a 5xx or timeout (possible duplicate writes).
- A `Retry-After` longer than `RetryPolicy.max_delay` was cut short, burning retries on more 429s; it now
  raises `RateLimitedError`.
- `extract_json` lost top-level arrays and failed on stray braces in prose or a second object.
- `schema_errors` rejected `3.0` as an integer and crashed on unknown types.
- PII: OpenAI project keys, Stripe keys, JWTs and bearer tokens were not redacted; millisecond timestamps
  were redacted as card numbers; nested log `extra` values were logged unredacted; span attributes named
  like LogRecord fields (`module`, `args`) crashed logging.
- Recorded fixtures now scrub values under sensitive JSON keys (tokens, passwords, emails) before saving.
- `fde-kit new`: names with quotes, backslashes or control characters produced invalid TOML/Python (now
  rejected with a hint); env prefixes could start with a digit; a failure mid-render left a half-written
  repo (rendering is now staged and moved into place); non-UTF-8 template files crashed with a traceback.
- `fde-kit doctor`: the secret scan skipped `.env.example`, missed `sk-proj-` keys and counted
  `!.env.example` as ignoring `.env`; a non-string dataset `id` crashed it.

## [0.1.0] - 2026-12-24
### Added
- `fde-kit new <customer>`: scaffolds a customer-deployment repo with
  - `RestConnector` base: env-var auth strategies, retries with full-jitter backoff,
    `Retry-After` / `X-RateLimit-*` / IETF `RateLimit` header parsing, client-side throttle,
    idempotency keys, cursor/link/page/offset pagination, record/replay fixtures with credential stripping
  - eval harness: JSONL datasets, rule scorers, LLM-as-judge, markdown/JSON reports, CI quality gate, promptfoo config
  - PII redaction (regex + Luhn/IBAN checksums; tag/mask/hash modes) with tests
  - JSON logging with PII redaction and trace ids; spans with optional OpenTelemetry export
  - Claude client (`claude-sonnet-5-6` default, refusal fallbacks) and deterministic fake
  - docs templates: customer brief, deployment memo, runbook, Loom script, <=100-word outreach
- `fde-kit doctor`: checks files, connector subclass, fixtures, datasets, CI gate, memo sections,
  outreach length, TODO markers and leaked secrets; `--strict` and `--json`.
- Worked example: `examples/hf-model-scout` (Hugging Face Hub API).
