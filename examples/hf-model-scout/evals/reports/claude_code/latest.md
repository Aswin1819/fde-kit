# Eval report: hf-model-scout

- run at: 2026-12-26 10:19:23
- LLM: **claude_code** (`sonnet`)  <- real Claude via the developer's Claude Code subscription (local testing, small sample)
- cases: 12
- notes: Hub fixtures mode=auto; judge model: opus; Claude Code calls used: 36

## Metrics

| metric | value |
|---|---|
| pass_rate | 0.9167 |
| error_rate | 0.0 |
| latency_p50_ms | 13352.1 |
| latency_p95_ms | 14788.8 |
| exact:requirements.commercial_use | 1.0 |
| exact:requirements.task | 1.0 |
| judge:usefulness | 0.7917 |
| list:grounded_ids | 1.0 |
| list:language_verified | 1.0 |
| list:license_safe | 1.0 |
| list:nonempty | 1.0 |
| req:languages | 1.0 |
| req:size_cap | 1.0 |

## Pass rate by tag

| tag | pass rate |
|---|---|
| classification | 0.8 |
| domain | 1.0 |
| embeddings | 1.0 |
| multilingual | 1.0 |
| ner | 1.0 |
| research | 0.0 |
| size-cap | 1.0 |
| summarization | 1.0 |
| translation | 1.0 |
| tricky | 0.6667 |
| vision | 1.0 |

## Failures (1)

- `uc-23`: judge:usefulness: No listed model was trained for invoice fraud detection, but the shortlist says so plainly: it offers zero-shot NLI options with concrete facts and risks, and it marks FinBERT as a sentiment model tha
