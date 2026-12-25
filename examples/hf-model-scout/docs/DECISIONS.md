# Decisions: Model Scout

| Date | Decision | Options considered | Why |
|---|---|---|---|
| 2026-12-24 | List queries omit `cardData`; resolve `license:other` with <= 4 detail calls | always expand cardData; never resolve | `cardData` made a page up to 3.14 MB (F8); 4 extra calls per run fit the 500/300 s budget |
| 2026-12-24 | License policy in code, LLM only explains | let Claude judge licenses | licensing must be deterministic and auditable; an LLM can't be the control |
| 2026-12-24 | Unknown/`other` licenses count as not commercially usable | treat unknown as allowed | false "safe" is costlier than a false "review"; memo states it |
| 2026-12-24 | Language filter only for non-English languages | filter `en` too | many strong English models carry no `en` tag; filtering would drop them |
| 2026-12-24 | Widen search (unfiltered) if a language filter returns < 5 models | return few results | users need options; extra results are flagged "language unverified" |
| 2026-12-24 | Evals pin `today=2026-12-24` | real date | recency affects ranking; replayed fixtures must give stable results |
| 2026-12-24 | Baseline uses gold requirements | baseline with LLM-extracted requirements | isolates the API-integration effect from the LLM effect |
| 2026-12-24 | CI gate thresholds set from the fake-LLM run (pass_rate 0.5) | no gate until a real run | hard guarantees (license 1.0, grounded ids 1.0, errors 0) are LLM-independent and gated now; raise the rest after the first Claude run |
| 2026-12-24 | Scaffolded with fde-kit | from scratch | connector, evals, PII, tracing came for free; framework files kept identical to the template |
