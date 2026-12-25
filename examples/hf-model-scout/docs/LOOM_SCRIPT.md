# Loom script: Model Scout (target: 2:45)

Before recording: terminal at `examples/hf-model-scout`, font 18pt, `.env` closed, notifications off,
browser tabs: this memo, `evals/reports/baseline.md`, `connectors/hub.py`.

| Time | Show | Say |
|---|---|---|
| 0:00-0:15 | Face, Hub homepage | "Hi, I'm [name]. I spent a weekend building on the Hub API and found one silent behaviour that sends integrators the wrong models. Two minutes." |
| 0:15-0:45 | Run `python -m hf_model_scout "We sell a helpdesk SaaS... German support tickets..."` | "A product team asks which open model they can legally ship for German ticket triage. One command: five models, all commercially licensed, all tagged German, with the reasoning." |
| 0:45-1:25 | `connectors/hub.py`, F1 docstring; terminal: `curl ...language=zz` vs `filter=de` | "`language=de` is ignored. Even `zz` returns the same list. The working parameter is `filter=de`. Same for `license=`. A typo in `pipeline_tag` returns an empty list, and a missing model returns 'invalid username or password'." |
| 1:25-2:05 | `evals/reports/baseline.md` | "I measured it on 24 use cases. The naive query recommends 11% models you can't ship commercially and only 27% in the right language. With the fixes: 0% and 60%. The LLM numbers in this run are from an offline stub; the Hub numbers are real responses." |
| 2:05-2:35 | Memo, "week 1" section | "If I joined, week 1: rank these eight issues with real integrator data, ship the 400-on-unknown-params fix with docs, and turn this eval into a nightly regression check." |
| 2:35-2:45 | Face | "Repo and memo are linked below. Worth 15 minutes this week?" |
