# Baseline: naive Hub integration vs Model Scout

Same 24 use cases, gold requirements for the baseline. LLM for Scout: **fake**.
Naive = `GET /api/models?pipeline_tag=...&language=<lang>&sort=downloads&limit=5`, top 5, no license policy.

| metric | naive | Model Scout |
|---|---|---|
| recommended models unusable commercially (commercial cases) | 11.4% (105 models) | 0.0% (105 models) |
| recommended models tagged with the requested language | 27.3% (55 models) | 60.0% (55 models) |

Why the naive numbers are bad: the Hub silently ignores `language=` (F1) and has no license
filter on that parameter name either (F2), so the naive query returns the globally most-downloaded
models for the task, whatever their language or license.
