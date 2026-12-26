# __CUSTOMER__ integration

Scaffolded with [fde-kit](https://github.com/Aswin1819/fde-kit) __KIT_VERSION__ on __DATE__.
TODO(fde): one sentence on what this does for __CUSTOMER__'s users.

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pre-commit install              # ruff + hygiene checks on every commit
pytest                          # offline: recorded fixtures + fake LLM
FDE_FAKE_LLM=1 python evals/run_evals.py   # offline eval report -> evals/reports/latest.md
fde-kit doctor                  # what is still missing before you ship
```

## Which LLM runs

`LLM_PROVIDER` picks the backend. Every eval report says which one ran.

| `LLM_PROVIDER` | What it uses | When |
|---|---|---|
| `claude_code` | your own Claude Code login (your Claude subscription), via `claude -p` | **local testing by the developer only** |
| `anthropic` | the Claude API with `ANTHROPIC_API_KEY` (or `ant auth login`) | CI with a secret, and anything deployed |
| `fake` | a deterministic offline stand-in | tests, offline evals |

Unset, it picks `claude_code` locally when the `claude` CLI is installed, then `anthropic` if a key is set,
then `fake`. In CI (`CI` set) it never uses a subscription. `FDE_FAKE_LLM=1` forces the fake; the test suite sets it.

`claude_code` runs one turn with no tools, no saved session and your customisations off. It strips
`ANTHROPIC_API_KEY` from the subprocess so it cannot bill an API key. Each run makes at most
`FDE_MAX_LLM_CALLS` calls (default 50), so keep real eval runs small. Starting the CLI costs 4-5 s per call;
wrap the calls of one request in `with session(llm) as s:` (see `llm.py`) to pay that once:

```bash
claude auth login                                     # once; or set CLAUDE_CODE_OAUTH_TOKEN
LLM_PROVIDER=claude_code python evals/run_evals.py --limit 5   # -> evals/reports/claude_code/
```

A deployed or customer-facing system must use `anthropic` with an API key, never a personal subscription.

## Layout

| Path | What |
|---|---|
| `src/__PACKAGE__/connectors/` | `RestConnector` base (auth, retries, rate limits, pagination, idempotency, fixtures) + `customer.py` |
| `src/__PACKAGE__/workflow.py` | the customer workflow (fetch -> redact -> Claude -> validate) |
| `src/__PACKAGE__/pii.py` | PII detection/redaction used in prompts and logs |
| `src/__PACKAGE__/observability.py` | JSON logs + trace spans (optional OTel export) |
| `src/__PACKAGE__/llm.py` | LLM backends: Claude Code (local), Claude API, deterministic fake |
| `src/__PACKAGE__/evals/` | dataset loader, scorers (rule + LLM judge), report, quality gate |
| `evals/` | datasets, thresholds, runner, promptfoo config, reports |
| `docs/` | brief, deployment memo, runbook, Loom script, outreach draft |

## Recording fixtures

```bash
FDE_FIXTURES=record pytest -m live      # hits the real API once, writes tests/fixtures/cassettes/*.json
pytest                                  # replays them offline from now on
```
Credentials and sensitive JSON keys are stripped from recordings, free text is not: `fde-kit doctor`
flags email addresses left in fixtures. Review the JSON before committing.
