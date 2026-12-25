# Eval report: hf-model-scout

- run at: 2026-12-25 10:09:11
- LLM: **claude_code** (`opus`)  <- real Claude via the developer's Claude Code subscription (local testing, small sample)
- cases: 12
- notes: Hub fixtures mode=auto; judge model: sonnet; Claude Code calls used: 36

## Metrics

| metric | value |
|---|---|
| pass_rate | 0.9167 |
| error_rate | 0.0 |
| latency_p50_ms | 19227.4 |
| latency_p95_ms | 23608.7 |
| exact:requirements.commercial_use | 1.0 |
| exact:requirements.task | 1.0 |
| judge:usefulness | 0.8125 |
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
| multilingual | 0.8571 |
| ner | 1.0 |
| research | 1.0 |
| size-cap | 1.0 |
| summarization | 1.0 |
| translation | 1.0 |
| tricky | 1.0 |
| vision | 1.0 |

## Failures (1)

- `uc-11`: judge:usefulness: The first model genuinely lists Hindi and is a plausible fit with honest risks, and the third is clearly labelled as a fine-tuning base, but the second model (lxyuan) is presented as supporting Hindi 
