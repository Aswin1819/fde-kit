# Learning guide

How to study this repo so you can explain and rebuild every piece in an interview.
Total reading time: ~3 hours. Exercises: a weekend.

## Reading order

1. **`examples/hf-model-scout/docs/DEPLOYMENT_MEMO.md`** (10 min). The output that matters. Everything else exists to make a memo like this credible.
2. **`examples/hf-model-scout/src/hf_model_scout/connectors/hub.py`** (15 min). The friction points F1-F8 and how each is handled. Then `tests/test_hub_connector.py`: one test per friction point.
3. **`.../connectors/base.py`** (30 min). The request loop: auth, throttle, retries, rate-limit parsing, idempotency, spans. Trace one `get_json()` call top to bottom.
4. **`.../connectors/ratelimit.py`, `pagination.py`, `fixtures.py`** (30 min). Each is small and standalone.
5. **`.../scout.py`** (30 min). The workflow: where the LLM is used, where it isn't, how its output is validated (`_validate_requirements`, id checks in `write_rationale`).
6. **`.../licenses.py`, `fake.py`** (15 min). Deterministic policy; an intentionally imperfect fake.
7. **`.../evals/` and `evals/run_evals.py`** (30 min). Dataset -> task -> scorers -> report -> gate, plus the naive baseline. Read `evals/reports/latest.md` and `baseline.md` alongside.
8. **`.../pii.py`, `observability.py`, `llm.py`** (30 min).
9. **`src/fde_kit/scaffold.py`, `doctor.py`, `cli.py`** (20 min). The CLI is the least interesting part; it's a copier plus a linter.
10. **`docs/PLAYBOOK.md`** (15 min). The method, which is what interviewers actually probe.

## Key decisions and why (be ready to defend these)

| Decision | Why | What you'd say if challenged |
|---|---|---|
| LLM only for judgment; rules for guarantees | License safety must be 100%, auditable and testable | "The model writes the rationale; it can't put a non-commercial model on the list, because that filter runs before it sees the candidates and its ids are validated after." |
| Naive baseline in the eval | A number without a comparison is unpersuasive | "11.4% -> 0% is the integration's value, measured with gold requirements so the LLM isn't in the comparison." |
| Separate requirements scores from shortlist scores | Failures point at their cause | "Task accuracy is 75% on the fake; the shortlist guarantees hold anyway. A real-model run moves the first number, not the second." |
| Recorded fixtures with credentials stripped and excluded from the match key | Offline CI; safe to commit; recordings made with one key replay with another | "Replay mode raises on any unrecorded request, so a test can never silently hit the network." |
| Full-jitter exponential backoff, honour `Retry-After`, pause on `remaining=0` | Avoid thundering herds; be a good API citizen | "Jitter spreads retries; the proactive pause avoids burning a request on a guaranteed 429." |
| Deterministic idempotency key from the request body | A retried POST must not double-apply | "Same logical write, same key, across retries and even process restarts." |
| Unknown license = not usable | Asymmetric cost of errors | "A false 'review needed' costs a minute; a false 'safe' can cost a deal." |
| Own eval harness instead of Langfuse/promptfoo as the core | Runs offline in CI, no accounts, ~250 readable lines | "promptfoo config is included for its viewer; traces can go to Langfuse over OTLP." |
| Throttle only before real network calls; build the HTTP transport lazily | Replayed tests went 72 s -> 32 s -> 3 s | "Found by profiling the suite with `--durations`." |

## Exercises

### A. Rebuild one module without AI (pick one, 2-4 hours, then diff against the original)

1. **`ratelimit.py`**: write `parse_rate_limit(headers, now)` for all four header styles and `RetryPolicy.backoff`. Use `test_rate_limit_header_formats` as the spec. Stretch: support `Retry-After` as an HTTP date.
2. **`fixtures.py`**: an `httpx.BaseTransport` that records/replays. Spec: `test_record_then_replay_offline`. Watch for: gzip'd bodies (why are `content-encoding` headers dropped?), credential stripping, stable keys.
3. **`pii.py`**: email, phone, card with Luhn, IBAN with mod-97, overlap resolution. Spec: `tests/test_pii.py` (note the false-positive cases).
4. **`evals/harness.py`**: `run_eval` with per-case error capture, scorer means, per-tag pass rates, p50/p95, `check_gate` with `_max` bounds.

### B. Bugs to inject and debug (have someone else inject one, or do it yourself and come back a day later)

For each: inject, run `pytest`, read the failure, find the cause *before* looking at the diff.

| # | Inject this bug | Where | What should catch it |
|---|---|---|---|
| 1 | Compute the idempotency key with `uuid.uuid4()` | `base.py` `derive_idempotency_key` | `test_idempotency_key_is_stable_across_retries` |
| 2 | Retry on 404 (add it to `retry_statuses`) | `ratelimit.py` | `test_4xx_is_not_retried` |
| 3 | Treat every `X-RateLimit-Reset` as a delta (drop the epoch check) | `ratelimit.py` `_reset_to_delta` | `test_rate_limit_header_formats` |
| 4 | Keep `content-encoding: gzip` in saved fixtures | `fixtures.py` `_DROP_RESPONSE_HEADERS` | replay decoding error; try it with a live gzip'd API |
| 5 | Include the `api_key` param in the fixture hash | `fixtures.py` `request_key` | `test_record_then_replay_offline` |
| 6 | Send `language=` instead of `filter=` | `hub.py` `search_models` | `test_language_goes_in_filter_not_language_param`; eval `list:language_verified` drops |
| 7 | Classify `cc-by-nc-4.0` as permissive | `licenses.py` | `test_classify`; eval `list:license_safe` < 1.0, gate fails |
| 8 | Remove the id validation in `write_rationale` (trust the LLM's ids) | `scout.py` | `test_rationale_drops_invented_ids_and_falls_back` |
| 9 | Forget to reset the span context var on exit | `observability.py` `span` | `test_spans_nest_and_share_trace_id` |
| 10 | Sort PII matches by start only (drop the length tiebreak) | `pii.py` `find_pii` | `test_overlaps_prefer_longest_and_keep_text` |
| 11 | Unpin `EVAL_TODAY` (use `date.today()`) | `evals/run_evals.py` | nothing today; in a year, rankings drift. *Discuss*: why is this a latent bug? |
| 12 | Raise `rationale_pool` to 50 | `scout.py` | no test fails; cost and latency go up. *Discuss*: how would you catch cost regressions? (add a token-usage metric to the gate) |

### C. Extensions (good interview talking points)

1. Run the eval with a real key, compare with the fake, raise the thresholds, and update the memo's Metrics table.
2. Switch the requirements step to structured outputs (`output_config.format`) and measure whether parse retries go to zero.
3. Add a token/cost metric per case to the eval report and a `cost_per_case_max` gate.
4. Add Presidio (NER) behind `find_pii` for names and addresses; keep the regex path as the fast default.
5. Write a second connector for another no-key API (e.g. arXiv) with `fde-kit new`, and time yourself against the 3-day plan.
6. Add a `fde-kit doctor` check that the memo's metric numbers appear in `evals/reports/latest.md` (catch stale memos).

## Glossary

- **FDE**: forward-deployed engineer; ships working software inside a customer's environment, close to their users.
- **Friction point**: a documented, reproducible obstacle an integrator hits, with evidence and a fix.
- **Fixture / cassette**: a recorded HTTP response replayed in tests.
- **Quality gate**: CI step that fails when eval metrics drop below thresholds.
- **LLM-as-judge**: an LLM scoring outputs against a rubric; useful, but always spot-check it against human judgment.
