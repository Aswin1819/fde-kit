# Customer brief: Hugging Face Hub (worked example)

This is the fde-kit worked example. The "customer" is the Hugging Face Hub
public API, chosen because it needs no account or key (see the root
`DECISIONS.md`). Read it as a model for a real target startup.

## Who they are
- Product: the Hub, the default registry for open models (millions of repos), with a public REST API at `https://huggingface.co/api`.
- Who buys / uses it: ML engineers and, increasingly, *product* teams at AI startups who must pick an open model they can legally ship.
- Public API / docs: `GET /api/models` (search/list), `GET /api/models/{repo_id}` (detail); Python client `huggingface_hub`.

## The job to be done
- Today a product team asks "which open model can we use for German ticket triage, on our own servers?" An engineer spends 1-3 hours on Hub searches, opening model cards one by one to check language, license and size.
- Why it matters: picking a non-commercial or unlicensed model is a legal risk that often surfaces late (due diligence, an enterprise customer's security review).

## What I built in 2-3 days
- Input -> output: a plain-English use case -> a ranked shortlist of 5 open models that pass a commercial-license policy, with grounded rationale and named risks.
- Endpoints used: `GET /api/models` (pipeline_tag, filter, search, sort, expand[], Link pagination), `GET /api/models/{id}` (license lookup for `license:other`).
- Where Claude is used and why a rule wouldn't do: (1) turning free text into requirements (task, languages, commercial?, size cap); (2) writing a short rationale that weighs fit. License policy, filters and ranking are code, never the LLM.
- Out of scope: benchmarking models, fine-tuning, hosting, legal advice.

## Success metrics (decided before building)
| Metric | How measured | Target |
|---|---|---|
| Shortlisted models commercially unusable (commercial cases) | eval rule scorer vs. gold labels | 0% |
| Requirements extraction (task) | exact match on 24 labelled cases | >= 90% with Claude |
| Language-verified recommendations | share of shortlist tagged with the requested language | > naive baseline |
| Invented model ids | ids not in the candidate list | 0 |
| Hub calls per run | connector counter | <= 6 (budget: 500 per 300 s anonymous) |

## Risks and unknowns
- Rate limits: 500 requests / 300 s anonymous (`RateLimit-Policy` header). Handled by throttle + header parsing.
- License metadata quality: missing or `other` for many repos. Treated as "unknown = not usable" until a human reviews.
- PII: inputs are use-case descriptions; still redacted before Claude via `pii.redact`.
