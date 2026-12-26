# Runbook: __CUSTOMER__ integration

## Run
| Task | Command |
|---|---|
| Install | `pip install -e ".[dev]"` |
| Unit tests (offline) | `pytest` |
| Evals | `python evals/run_evals.py` (`--gate` in CI) |
| Refresh fixtures | `FDE_FIXTURES=record pytest -m live` |
| Readable logs | `LOG_FORMAT=text LOG_LEVEL=DEBUG ...` |

## Configuration
| Env var | Required | Purpose |
|---|---|---|
| `LLM_PROVIDER` | no | `claude_code` (local testing, your subscription) / `anthropic` / `fake`; see README |
| `ANTHROPIC_API_KEY` | for deployed use | Claude API access; required in production |
| `FDE_MODEL` / `FDE_EFFORT` | no | API model + effort (default `claude-sonnet-5-6` / `low`) |
| `FDE_JUDGE_MODEL` | no | API judge model (default `claude-opus-5-6`) |
| `FDE_CC_MODEL` / `FDE_CC_JUDGE_MODEL` | no | Claude Code models (default `sonnet` / `opus`) |
| `FDE_CC_SESSION_TURNS` | no | turns per Claude Code session process before a restart (default 6) |
| `FDE_MAX_LLM_CALLS` | no | Claude Code calls per run (default 50) |
| `FDE_FAKE_LLM=1` | no | force the fake client |
| `FDE_FIXTURES` | no | `off` / `record` / `replay` / `auto` |
| `__ENV_PREFIX___API_TOKEN` | TODO(fde) | customer API auth |

## Failure modes
| Symptom | Likely cause | What to do |
|---|---|---|
| `ConfigError: Environment variable X is not set` | missing env var | add it to `.env` |
| `RateLimitedError` after retries | sustained over the limit | lower `requests_per_second`; check `last_rate_limit` |
| `AuthError` (401/403) | expired/insufficient token | rotate token, check scopes |
| `LLMUnavailable: Claude Code call failed: Failed to authenticate` | Claude Code login expired | `claude auth login`, or use `LLM_PROVIDER=fake` |
| `LLMBudgetExceeded` | more than `FDE_MAX_LLM_CALLS` subscription calls | use `--limit`, or raise the cap knowingly |
| `FixtureMissingError` in tests | request changed since recording | re-record, review the diff |
| Eval gate fails in CI | quality regression or flaky judge | open `eval-report` artifact, read Failures section |
| `LLMRefusal` | model declined the request | inspect input; fallbacks already tried |
| TODO(fde) | | |

## Observability
Every connector attempt and LLM call is a span (`connector.request`, `llm.complete`,
`workflow.*`) with trace id in each JSON log line. Set `OTEL_EXPORTER_OTLP_ENDPOINT`
and install `.[otel]` to export to the customer's tracing backend.

## Escalation
TODO(fde): who owns the API on their side, where to file issues, status page URL.
