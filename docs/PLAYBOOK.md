# Playbook: from target startup to a 15-minute call

The method behind fde-kit: pick a startup, build something small and real on its public API in 2-3
days, find the friction an integrator hits, and send a one-page memo with a Loom. The worked example
(`examples/hf-model-scout`) is this playbook done once; copy its shape.

Budget: **~20 hours over a long weekend**. If a target needs more, it's the wrong target.

---

## 1. Pick the target (1-2 hours)

Shortlist 5-10 seed/Series-A AI startups, then score each 1-5:

| Criterion | Why | How to check fast |
|---|---|---|
| Public API or SDK you can use without a sales call | you must be able to build *this weekend* | docs site, "Get API key" self-serve, free tier |
| FDE / solutions / "founding engineer, customer-facing" role open or likely | the memo needs somewhere to land | careers page, the founder's posts, YC/Wellfound listing |
| Their customers integrate them into workflows | integration friction is your wedge | docs have "guides", "webhooks", "integrations" |
| You understand their customer's job | your memo needs a credible scenario | can you write the CUSTOMER_BRIEF "job to be done" in 2 lines? |
| A named person you can reach | founder, CTO, head of solutions | LinkedIn/X, team page, their own blog |

Take the top score. Ties: pick the API you'd enjoy using; it shows in the Loom.

Then: `fde-kit new "<Startup>"` and fill `docs/CUSTOMER_BRIEF.md` **before writing code**. Decide the
success metrics now (the brief has a table), otherwise you'll pick the metric that flatters you later.

## 2. Find the friction (3-4 hours, the most valuable part)

Friction is anything that makes an integrator's first week slower than it should be. You find it by
using the API like a new customer would and writing down every surprise *with evidence*.

Checklist (each item has caught something real):

- **Read the quickstart literally.** Does copy-paste work? Note every place you had to guess.
- **Parameters that do nothing.** Send each documented filter with a bogus value (`language=zz`). Same results as without it? (Hub: F1, F2.)
- **Silent empties.** Typos in enum params: error or `200 []`? (Hub: F3.)
- **Error honesty.** Request a missing resource, a bad id, an expired token. Do status codes and messages match the cause? (Hub: F4, 401 for "not found".)
- **Limits.** What's the max page size? What happens above it? Is there a total count? (Hub: F5.)
- **Rate limits.** Which headers? Do common retry libraries understand them? Is there `Retry-After` on 429? (Hub: F6.)
- **Pagination.** Cursor, Link header, offset? Stable under concurrent writes?
- **Data model gaps.** Something every integrator needs that isn't a field (Hub: license, F7).
- **Payload size.** Measure bytes per page with and without optional expansions (Hub: 3.14 MB vs 21.7 KB, F8).
- **Idempotency.** Can you retry a create safely? Is there an `Idempotency-Key`?
- **Auth.** Key in header or query? Scopes? Does a bad key give 401 or 403, and does the message say which?
- **SDK vs REST drift.** Does the official SDK send different params than the docs show?

Method: probe with `curl -i`, save the evidence, then encode each finding as **a test in your repo**
(`tests/test_<api>_connector.py`, one test per friction point) and **a workaround in your connector**
(docstring lists them F1..Fn). A `pytest -m live` test re-checks the live API so you notice when they fix it.

Rank friction by *impact on their customers*, not by how clever it is. One silent wrong-answer bug beats
five cosmetic doc issues.

## 3. Build in 2-3 days

| Day | Goal | Done when |
|---|---|---|
| **Day 1 AM** | Connector: subclass `RestConnector`, set auth/pagination/rate limit, 2-3 thin methods | `pytest -m live` passes against the real API |
| **Day 1 PM** | Friction hunt (step 2), fixtures recorded (`FDE_FIXTURES=record`) | 3+ friction points with evidence and tests |
| **Day 2 AM** | Workflow: fetch -> redact -> Claude -> validate. LLM only where judgment is needed; rules in code | one real end-to-end run from the CLI |
| **Day 2 PM** | Evals: 20-30 labelled cases (include hard and "tricky" ones), rule scorers first, one LLM judge, **a naive baseline** | `evals/reports/latest.md` with numbers you'd defend |
| **Day 3** | Package: memo, Loom, outreach, README; `fde-kit doctor --strict` green | you'd be happy if the founder forwarded it to their team |

Rules that keep it to 3 days:

- **One workflow, one user.** "PM picks a model" not "model platform".
- **Baseline or it didn't happen.** The most persuasive metric is *naive approach vs yours* on the same cases (Hub: 11.4% -> 0% unusable licenses). It also shows you understand their API better than a first-time integrator.
- **Separate LLM metrics from integration metrics.** Score requirements extraction and the API layer separately so a failure points at its cause, and so integration numbers stay valid even before you run the real model.
- **Hard guarantees in code, judgment in the LLM.** License policy, filters, id validation: code. Wording, weighing fit: Claude. Then the guarantee metrics are 100% by construction, and you can say so.
- **Cut scope, not tests.** If you're behind on day 2, drop a feature, keep the eval.
- **Say what's unverified.** If a number came from a stub, the report says so (fde-kit labels fake runs automatically). Founders forgive limits; they don't forgive inflated claims.

## 4. Package (half a day)

1. **DEPLOYMENT_MEMO.md**, one page: TL;DR with the one metric -> customer scenario -> what you built -> friction table (with evidence links) -> fixes (yours + suggested upstream) -> metrics (say which LLM ran) -> "what I'd do in week 1 as your FDE" -> honest limitations.
   - The week-1 section is the job interview. Make it concrete: listen (named sources), ship (one specific fix), measure (a recurring check).
2. **Loom**, under 3 minutes, script in `docs/LOOM_SCRIPT.md`: problem, live run, one friction point on screen (a `curl` showing it beats a slide), the metric, week 1, the ask. One take; don't polish.
3. **Repo**: README with the one command and the result, CI green, `fde-kit doctor --strict` clean, no secrets (doctor checks).
4. **Outreach** (`docs/OUTREACH.md`, <= 100 words, doctor enforces): hook that proves you looked (a specific post/launch/docs page), the customer problem, what you built + one metric, one friction point + fix, link, "Worth 15 minutes this week?".

## 5. Send and follow up

- Send to **one named person** (founder or the engineering lead closest to integrations), from your own account, at a reasonable local time on Tue-Thu. Never a role alias.
- Re-read the memo and run the demo once more before sending. Check the links in an incognito window.
- **Follow-up once**, 4-5 working days later, with something *new*: a second friction point, a PR to their SDK/docs fixing one item, or the real-model eval numbers. Then stop.
- If they reply: offer a time, bring the repo up on screen, ask about *their* top integration pain; the memo's week-1 plan is your agenda.
- If they fix a friction point you reported: thank them publicly (with permission), update the memo; that's your next outreach's hook.
- Track every target in a simple sheet: date sent, person, hook, reply, outcome. After 5 sends, look at which hooks got replies.

## Anti-patterns

- Building on a private API you can't access, then mocking everything. Real calls, recorded fixtures.
- A memo that's a feature list. Lead with *their customer's* outcome and one number.
- Friction points without evidence, or framed as "your API is bad". Frame as "integrators will hit this; here's a fix".
- Claims from a fake client presented as model quality.
- More than 100 words, more than one ask, or a calendar link in the first message.
- Mass-sending the same build to many startups. One target, one build.
