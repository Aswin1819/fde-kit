# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning: [SemVer](https://semver.org/).

## [Unreleased]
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
