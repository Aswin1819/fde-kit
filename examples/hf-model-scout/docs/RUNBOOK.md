# Runbook: Model Scout (Hugging Face Hub)

## Run
| Task | Command |
|---|---|
| Install | `pip install -e ".[dev]"` |
| One query | `python -m hf_model_scout "Transcribe Spanish sales calls, commercial, under 1B params"` (`--json` for raw) |
| Unit tests (offline) | `pytest` |
| Evals | `python evals/run_evals.py` (`--gate` in CI); `FDE_FIXTURES=replay` forbids network |
| Check friction still holds | `pytest -m live` |
| Refresh fixtures | delete `tests/fixtures/cassettes/*.json`, then `FDE_FIXTURES=record python evals/run_evals.py --concurrency 1` |
| Readable logs | `LOG_FORMAT=text LOG_LEVEL=DEBUG python -m hf_model_scout "..."` |

## Configuration
| Env var | Required | Purpose |
|---|---|---|
| `LLM_PROVIDER` | no | `claude_code` (local testing, your subscription) / `anthropic` / `fake`; see README |
| `ANTHROPIC_API_KEY` | for deployed use | Claude API access; required in production |
| `FDE_MODEL` / `FDE_EFFORT` | no | API model + effort, default `claude-sonnet-5-6` / `low` |
| `FDE_JUDGE_MODEL` | no | API judge model, default `claude-opus-5-6` |
| `FDE_CC_MODEL` / `FDE_CC_JUDGE_MODEL` | no | Claude Code models, default `sonnet` / `opus` |
| `FDE_CC_SESSION_TURNS` | no | turns per Claude Code session process before a restart (default 6) |
| `FDE_MAX_LLM_CALLS` | no | Claude Code calls per run (default 50) |
| `FDE_FAKE_LLM=1` | no | force the fake client |
| `FDE_FIXTURES` | no | `off` (CLI default) / `record` / `replay` (tests) / `auto` (evals) |
| `HF_TOKEN` | no | higher Hub rate limits; also changes F4 behaviour (real 401s become meaningful) |

## Failure modes
| Symptom | Likely cause | What to do |
|---|---|---|
| `LLMUnavailable: Claude Code call failed: Failed to authenticate` | Claude Code login expired | `claude auth login`, or `LLM_PROVIDER=fake` |
| `LLMBudgetExceeded` | more than `FDE_MAX_LLM_CALLS` subscription calls | use `--limit`, or raise the cap knowingly |
| `UnknownTaskError` | LLM or user proposed a task tag the Hub doesn't know | `_validate_requirements` falls back to `text-generation`; check the warning in output |
| `ModelNotFoundOrPrivate` | typo in repo id, or private repo without `HF_TOKEN` | check the id on huggingface.co |
| `RateLimitedError` | > 500 requests / 300 s | lower concurrency; `hub.last_rate_limit` shows remaining / reset |
| `FixtureMissingError` in tests | query params changed (e.g. new expand field) | re-record (see above) and review the diff |
| Empty shortlist + warning | size cap or license policy removed everything | loosen the cap; non-commercial use cases keep NC models |
| `LLMRefusal` | model declined the input | inspect the use case text; server-side fallback already tried |
| Eval gate fails in CI | quality regression or Hub data drift | open the `eval-report` artifact; compare with `evals/reports/latest.json` |

## Observability
Spans: `scout.run` > `scout.parse_requirements` / `scout.gather_candidates` / `scout.write_rationale`,
each Hub attempt as `connector.request` (status, latency, `rl_remaining`), each LLM call as `llm.complete`
(tokens, stop reason). JSON log lines carry `trace_id`. Install `.[otel]` and set
`OTEL_EXPORTER_OTLP_ENDPOINT` to export.

## Escalation
Hub API issues: github.com/huggingface/huggingface_hub issues; status: status.huggingface.co.
