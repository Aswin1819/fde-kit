# Eval report: hf-model-scout

- run at: 2026-12-25 10:06:13
- LLM: **fake** (`fake-llm`)  <- FAKE CLIENT: numbers test the pipeline, not the model
- cases: 24
- notes: Hub fixtures mode=auto; judge model: fake-llm

## Metrics

| metric | value |
|---|---|
| pass_rate | 0.7083 |
| error_rate | 0.0 |
| latency_p50_ms | 13.4 |
| latency_p95_ms | 22.8 |
| exact:requirements.commercial_use | 0.9583 |
| exact:requirements.task | 0.75 |
| judge:usefulness | 1.0 |
| list:grounded_ids | 1.0 |
| list:language_verified | 1.0 |
| list:license_safe | 1.0 |
| list:nonempty | 1.0 |
| req:languages | 1.0 |
| req:size_cap | 1.0 |

## Pass rate by tag

| tag | pass rate |
|---|---|
| classification | 0.7143 |
| domain | 0.75 |
| embeddings | 0.6667 |
| generation | 1.0 |
| multilingual | 0.7273 |
| ner | 0.0 |
| qa | 1.0 |
| ranking | 1.0 |
| research | 0.3333 |
| size-cap | 0.6667 |
| speech | 0.6667 |
| summarization | 0.5 |
| translation | 1.0 |
| tricky | 0.5 |
| vision | 0.6667 |

## Failures (7)

- `uc-05`: exact:requirements.task: got 'text-generation', want 'token-classification'
- `uc-12`: exact:requirements.task: got 'text-generation', want 'image-classification'
- `uc-14`: exact:requirements.task: got 'text-generation', want 'text-to-speech'
- `uc-18`: exact:requirements.task: got 'text-classification', want 'zero-shot-classification'
- `uc-19`: exact:requirements.task: got 'automatic-speech-recognition', want 'summarization'
- `uc-21`: exact:requirements.commercial_use: got False, want True
- `uc-23`: exact:requirements.task: got 'text-generation', want 'text-classification'
