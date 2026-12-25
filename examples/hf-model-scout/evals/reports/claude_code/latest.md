# Eval report: hf-model-scout

- run at: 2026-12-25 08:52:18
- LLM: **claude_code** (`opus`)  <- real Claude via the developer's Claude Code subscription (local testing, small sample)
- cases: 12
- notes: Hub fixtures mode=auto; judge model: sonnet; Claude Code calls used: 36

## Metrics

| metric | value |
|---|---|
| pass_rate | 0.1667 |
| error_rate | 0.0 |
| latency_p50_ms | 37520.3 |
| latency_p95_ms | 86192.5 |
| exact:requirements.commercial_use | 1.0 |
| exact:requirements.task | 1.0 |
| judge:usefulness | 0.5417 |
| list:grounded_ids | 1.0 |
| list:language_verified | 0.8222 |
| list:license_safe | 1.0 |
| list:nonempty | 1.0 |
| req:languages | 0.9167 |
| req:size_cap | 1.0 |

## Pass rate by tag

| tag | pass rate |
|---|---|
| classification | 0.0 |
| domain | 0.0 |
| embeddings | 0.3333 |
| multilingual | 0.1429 |
| ner | 0.0 |
| research | 0.0 |
| size-cap | 0.0 |
| summarization | 0.0 |
| translation | 1.0 |
| tricky | 0.0 |
| vision | 0.0 |

## Failures (10)

- `uc-01`: judge:usefulness: All five models support German, are permissively licensed, and have rationales citing concrete license, size and download facts, with honest risks. However, none is urgency-relevant: four are sentimen
- `uc-05`: judge:usefulness: dslim/bert-base-NER is a fitting, well-justified pick with concrete facts and risks, but the other two are weak fits (PII-focused GLiNER variant with unverified ORG/LOC and a likely clinical de-identi
- `uc-09`: judge:usefulness: Two BLIP captioners fit the task well with concrete license/usage facts and named risks, but the third model (GLM-OCR) is an OCR model rather than a captioner and cannot independently fulfill the use 
- `uc-11`: judge:usefulness: The shortlist cites concrete facts (license, downloads, params) and names risks, but only one model is a Hindi-tagged sentiment model, one explicitly lacks Hindi, and one is a non-sentiment base encod
- `uc-13`: req:languages: got [], want ['en']; judge:usefulness: Only unitary/toxic-bert is a real fit (with honest, concrete rationale); the other four are Russian-only or sentiment models that don't do toxicity, though their risks are candidly flagged, so the sho
- `uc-15`: list:language_verified: 0/5 tagged pt
- `uc-17`: judge:usefulness: All models support Arabic and rationales cite concrete license, size and download facts with named risks, but none is a topic or intent classifier (sentiment or language-ID heads, or bare encoders), a
- `uc-19`: judge:usefulness: Two models (KoT5, KoBART) fit the Korean summarization task and size cap with concrete license/download facts and named risks, but KoBART's size is unverified and it is news-domain. The other two are 
- `uc-21`: list:language_verified: 2/5 tagged zh; judge:usefulness: Models are plausible multilingual/Chinese embedders (gte-multilingual, arctic-embed-l-v2, e5, text2vec-chinese) with concrete license/download/size facts and honest risks, but the rationales hedge on 
- `uc-23`: judge:usefulness: Rationales cite concrete facts (license, downloads, size) and risks are honestly named, but most models are sentiment or prompt-injection classifiers with no fraud relevance, so the shortlist is a gen
