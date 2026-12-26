# Deployment memo: Model Scout on the Hugging Face Hub API

**To:** Hub API / Developer Experience team, Hugging Face (worked example; no message sent)
**From:** [your name], forward-deployed engineer
**Date:** 2026-12-24
**Repo:** `examples/hf-model-scout` in fde-kit   **Demo video:** [Loom link, to record]

## TL;DR
I built **Model Scout** on your public API: it turns "German ticket triage, commercial, self-hosted" into a
5-model shortlist that passes a commercial-license policy. On 24 realistic use cases, the query an integrator
writes from your parameter names recommends **11.4%** commercially unusable models and only **27.3%** in the
requested language; Model Scout: **0%** and **60.0%**. The root cause is one silent behaviour: `language=` is ignored.

## Customer scenario
A seed-stage SaaS company wants an open model for a feature (triage, transcription, search) that it will sell.
The PM asks an engineer to "find a model we can use". The engineer searches the Hub, opens a dozen model cards,
and checks language, license and size by hand. That takes 1-3 hours per question, and a wrong license is found
only at the enterprise customer's security review. Model Scout answers in one command, with the
license decision made by code and the evidence linked.

## What I built
- `HuggingFaceHubConnector` on the fde-kit `RestConnector`: Link-header pagination, IETF `RateLimit` parsing, throttle under 500 req/300 s, recorded fixtures (74 files, 1.4 MB) for offline tests.
- Claude for two steps only (Claude API `claude-sonnet-5-6` when deployed; the developer's Claude Code login for local testing): free text -> requirements; shortlist rationale. Model ids from Claude are validated against the candidate list (invented ids dropped and counted).
- Deterministic license policy (`licenses.py`: permissive / conditional / non-commercial / unknown) and size/language filters.
- 109 offline tests (incl. both Claude backends against stubs); 24-case eval with rule scorers, an LLM judge, a naive baseline and a CI quality gate.

## Integration friction found
| # | Friction (probed live 2026-12-24) | Impact on an integrator | Evidence |
|---|---|---|---|
| F1 | `language=de` is silently ignored; any value (even `zz`) returns the same list. `filter=de` works | Language-specific queries return English/global models with no error | `tests/test_live.py`, baseline: 27.3% language match |
| F2 | `license=apache-2.0` is silently ignored; `filter=license:apache-2.0` works | License filtering looks done but isn't | `connectors/hub.py` docstring |
| F3 | Unknown `pipeline_tag` (typo) returns `200 []` | Looks like "no models exist" | `test_unknown_task_fails_loudly_instead_of_empty_list` |
| F4 | Missing model returns `401 Invalid username or password` to anonymous callers | Integrators debug credentials for a typo in a repo id | `test_anonymous_401_on_model_info_means_missing_or_private` |
| F5 | `limit` > 1000 silently clamped; `X-Total-Count` is exposed in CORS but never sent | Silent truncation, no way to size a result set | `test_limit_is_capped_and_link_pagination_followed` |
| F6 | Rate limit only in IETF-draft `RateLimit: "api";r=..;t=..` | Common retry helpers don't parse it, so clients hit 429s | `test_ietf_ratelimit_header_triggers_pause` |
| F7 | License is not a field: tag, `cardData.license`, or `other` + `license_name`, or missing | Every integrator re-implements license extraction | `licenses.py`, `test_licenses.py` |
| F8 | `expand[]=cardData` can't select sub-fields and includes `model-index`: a 25-model `sentence-similarity` page in Chinese is **3.14 MB vs 21.7 KB** without it | Slow pages, large caches; drove fixtures from 9.8 MB to 1.4 MB once removed | `connectors/hub.py` `LIST_FIELDS` |

## Fixes
| # | What I did in my code | What I'd suggest upstream |
|---|---|---|
| F1/F2 | Send `filter=<lang>` / `filter=license:<id>`; test asserts `language=` is never sent | Honour `language=`/`license=` or return `400` for unknown params; document `filter=` with examples |
| F3 | Validate tasks client-side against a known list; raise `UnknownTaskError` | Return `400` with the valid tags, as `expand[]` already does |
| F4 | Map anonymous 401 on model detail to `ModelNotFoundOrPrivate` with an explanation | Return `404 "not found or private"`; keep 401 for bad tokens |
| F5 | Cap at 1000, follow `Link` cursors | Send `X-Total-Count` (it is already listed as exposed), or a `warning` header on clamping |
| F6 | Parse the structured header; pause when `r=0` | Also send `Retry-After` on 429 for compatibility |
| F7 | `extract_license()` reads all three places; `other` resolved via one detail call | A top-level `license` field (SPDX id or `license_name`) in list results |
| F8 | List without `cardData`; fetch details only for `license:other` | Allow `expand[]=cardData.license` (sub-field selection) |

## Metrics
Two kinds of run. The **24-case** run (`evals/reports/latest.md`) uses the offline fake LLM and recorded Hub
responses. The **12-case real-Claude** runs (`evals/reports/claude_code/latest.md`) use real Claude through
the developer's Claude Code subscription (36 calls per run; now `sonnet` for the steps and `opus` as judge,
earlier `opus` steps and a `sonnet` judge). Twelve
cases is a small sample: read those numbers as a direction, not a precise score. Deployed use would run on
the Claude API with a key.

| Metric | Fake LLM, 24 cases | Real Claude, 12 cases: first run -> quality fixes -> latency fixes | Target |
|---|---|---|---|
| Recommended models unusable commercially: naive -> Scout | 11.4% -> **0.0%** (105 models) | 16.4% -> **0.0%** (48 models) | 0% |
| Recommended models tagged with requested language: naive -> Scout | 27.3% -> **60.0%** (55 models) | 31.4% -> **70.0%** (30 models) | > naive |
| Invented model ids | 0 | 0 -> 0 | 0 |
| Requirements: task exact match | 75.0% | 100% -> **100%** | >= 90% |
| Requirements: languages / commercial / size cap | 100% / 95.8% / 100% | 91.7% / 100% / 100% -> **100% / 100% / 100%** | - |
| Judge usefulness (0-1) | 1.0 (fake judge, means little) | 0.54 -> 0.81 (Sonnet judge); same Opus judge: 0.75 -> **0.79** | >= 0.75 per case |
| End-to-end case pass rate (all scorers) | 70.8% | 16.7% -> 91.7%; same Opus judge: 83.3% -> **91.7%** | gate 50% |
| Errors / median (p95) time per case | 0 / - | 0 / 37.5 s -> 19.2 s (23.6 s) -> **13.4 s (14.8 s)** | p50 < 15 s |

### Why the first real run scored 16.7%, and what changed
I checked the gates, the prompts and the judge separately. Four causes were real:

1. **The shortlist step only saw the 8 most-downloaded candidates.** For "triage German tickets by urgency"
   those are sentiment models, so Claude could only choose between wrong jobs. The pool is now 20, and each
   candidate carries its task, a few tags and training datasets that show what it actually does.
2. **No search path for the team's own categories.** Urgency, queue routing and fraud are not standard
   labels, and `text-classification` downloads are dominated by sentiment models. The requirements step can
   now add `zero-shot-classification` as an alternative task (NLI models take arbitrary labels without
   training data), and the prompt asks for fewer, real fits rather than a padded list of five.
3. **A scoring bug.** The language check read the shortlist's display list, cut to 8 tags, so a model tagged
   with 100 languages "did not support" Portuguese. It now uses the full-tag check made during ranking.
4. **Two gold labels contradicted the spec.** uc-13 and uc-16 state no language, and the requirements rule
   says to leave languages empty then; the gold said English. Both now expect an empty list.

The judge rubric was also under-specified: it defined scores 5, 3 and 1, while passing needs a 4. It now
defines all five levels and judges fit to the job first. To keep the comparison honest, I re-scored the new
shortlists with the **old** rubric: judge mean 0.71 and 8 of 12 cases pass. So of the 0.54 -> 0.81 judge
gain, about 0.17 comes from the product fixes and about 0.10 from the clearer rubric. The overall pass rate
would be 66.7% under the old rubric and is 91.7% under the new one.

Latency fell from 37.5 s to 19.2 s per case without a latency-specific change. The first run competed with
other sessions on the same subscription and fetched more Hub responses live; treat that drop as noise, not a fix.

### Then latency: 19.2 s -> 13.4 s
A profile of one request: 7.2 s to parse the requirements, 0.05 s for the Hub, 10.3 s for the rationale.
About 4.5 s of each call was starting the `claude` CLI, whatever the flags. Three changes:

1. **One CLI process per request** (`session()`): the second call skips start-up (saves about 3 s).
2. **Sonnet instead of Opus.** Scored by the same Opus judge, quality held: 0.75 -> 0.77-0.79, 10 -> 11 of 12.
3. **A shorter rationale** (one sentence, up to 3 short risks): fewer output tokens, same rubric.

The judge moved to Opus so it no longer grades its own model (a Sonnet judge rated the same Sonnet
outputs 0.85). The remaining failure (uc-23, invoice fraud) is a fair 3 of 5: no Hub model is trained for it,
and the shortlist says so. With an API key there is no CLI start-up, so a deployed request would take about
the model time, roughly 7-8 s.

## What I'd do in week 1 as your FDE
1. **Days 1-2, listen:** read the last 50 forum/GitHub issues tagged "API" and sit in on 3 calls with teams integrating the Hub, to rank F1-F8 by how often they bite.
2. **Days 3-4, ship:** a PR that returns `400` for unknown `pipeline_tag`/params (F1-F3), with tests, plus a docs page "Filtering models from the API" with copy-paste examples.
3. **Day 5, measure:** turn this repo's 24-case eval into a public regression suite for the list endpoint, run nightly, so silent behaviour changes surface as a failing check instead of a support thread.

## Limitations (honest)
- Real-Claude numbers come from a 12-case sample on the developer's Claude Code subscription (local testing), judged by one Claude judge without a human spot-check yet. The Claude API path is unit-tested against stubs only; a keyed run on all 24 cases, plus a human read of 10 judged shortlists, comes before raising the gate.
- The rubric changed between the two real runs (see Metrics); both numbers are reported.
- Language verification relies on repo tags; untagged models are flagged "language unverified", not tested.
- The license policy is an engineering triage, not legal advice; "conditional" licenses are flagged for review.
- 60% language match is limited by Hub tagging (many strong multilingual models are untagged), not by the query.
