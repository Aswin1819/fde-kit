# Eval report: hf-model-scout

- run at: 2026-12-24 21:21:17
- LLM: **fake** (`fake-llm`)  <- FAKE CLIENT: numbers test the pipeline, not the model
- cases: 24
- notes: Hub fixtures mode=replay; judge model: fake-llm

## Metrics

| metric | value |
|---|---|
| pass_rate | 0.5417 |
| error_rate | 0.0 |
| latency_p50_ms | 13.8 |
| latency_p95_ms | 24.8 |
| exact:requirements.commercial_use | 0.9583 |
| exact:requirements.task | 0.75 |
| judge:usefulness | 1.0 |
| list:grounded_ids | 1.0 |
| list:language_verified | 0.8167 |
| list:license_safe | 1.0 |
| list:nonempty | 1.0 |
| req:languages | 0.9167 |
| req:size_cap | 1.0 |

## Pass rate by tag

| tag | pass rate |
|---|---|
| classification | 0.5714 |
| domain | 0.5 |
| embeddings | 0.3333 |
| generation | 0.5 |
| multilingual | 0.5455 |
| ner | 0.0 |
| qa | 0.0 |
| ranking | 1.0 |
| research | 0.3333 |
| size-cap | 0.6667 |
| speech | 0.6667 |
| summarization | 0.5 |
| translation | 1.0 |
| tricky | 0.3333 |
| vision | 0.6667 |

## Failures (11)

- `uc-05`: exact:requirements.task: got 'text-generation', want 'token-classification'
- `uc-12`: exact:requirements.task: got 'text-generation', want 'image-classification'
- `uc-13`: req:languages: got [], want ['en']
- `uc-14`: exact:requirements.task: got 'text-generation', want 'text-to-speech'
- `uc-15`: list:language_verified: 0/5 tagged pt
- `uc-16`: req:languages: got [], want ['en']
- `uc-18`: exact:requirements.task: got 'text-classification', want 'zero-shot-classification'
- `uc-19`: exact:requirements.task: got 'automatic-speech-recognition', want 'summarization'
- `uc-21`: exact:requirements.commercial_use: got False, want True; list:language_verified: 1/5 tagged zh
- `uc-22`: list:language_verified: 1/5 tagged nl
- `uc-23`: exact:requirements.task: got 'text-generation', want 'text-classification'
