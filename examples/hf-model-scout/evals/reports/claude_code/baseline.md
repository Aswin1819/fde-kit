# Baseline: naive Hub integration vs Model Scout

Same 12 use cases, gold requirements for the baseline. LLM for Scout: **claude_code**.
Naive = `GET /api/models?pipeline_tag=...&language=<lang>&sort=downloads&limit=5`, top 5, no license policy.

| metric | naive | Model Scout |
|---|---|---|
| recommended models unusable commercially (commercial cases) | 16.4% (55 models) | 0.0% (47 models) |
| recommended models tagged with the requested language | 31.4% (35 models) | 63.3% (30 models) |

Why the naive numbers are bad: the Hub silently ignores `language=` (F1) and has no license
filter on that parameter name either (F2), so the naive query returns the globally most-downloaded
models for the task, whatever their language or license.
