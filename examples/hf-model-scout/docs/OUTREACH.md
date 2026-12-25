# Outreach draft: Hugging Face Hub (worked example; NOT sent)

Rules: <= 100 words inside the markers (`fde-kit doctor` checks), one metric,
one friction point + fix, one ask. Send to one named person, not a role alias.

**Subject:** `language=` is silently ignored on /api/models (+ a fix)

<!-- message:start -->
Hi [Name],

Your docs page on filtering models got me building on the Hub API this weekend.

Product teams keep asking "which open model can we legally ship for X?", and answering takes hours of card-reading.

I built Model Scout on /api/models: on 24 use cases, it cut commercially unusable recommendations from 11.4% to 0%.

One friction point: `language=` is silently ignored (even `zz`), while `filter=de` works. I send `filter=`; returning 400 on unknown params would fix it for every integrator.

Repo + 2-min Loom: [link]

Worth 15 minutes this week?

[Your name]
<!-- message:end -->

## Follow-up (once, 4-5 working days later, if no reply)
"One more: a missing repo returns 401 'Invalid username or password' to anonymous calls. I drafted a docs note
and a test for it: [link]. Happy to open a PR."
