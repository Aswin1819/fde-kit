## 1. What problem it solves, and for whom

Founders of small AI startups get many job applications and cold emails. Most look the same. One
thing stands out: someone who already built something small and real on the startup's own API, found
where that API is hard to use, and wrote it up in one page.

That kind of build takes two to three days. But most of that time goes to plumbing that is the same
every time:

- calling a REST API safely (auth, retries, rate limits, pages of results),
- testing without hitting the real API every time,
- measuring quality with numbers instead of "it looks good",
- keeping personal data out of logs and prompts,
- writing the memo, the runbook, the video script and the email.

**fde-kit removes that repeated work.** One command creates a new repo with all of it already built
and tested. You spend your two or three days on the startup's actual problem.

It is for:

- you, preparing for forward-deployed engineer (FDE) interviews and founder outreach,
- anyone who ships small integrations for customers: solutions engineers, consultants, early hires.

The project has two parts:

| Part | What it is |
|---|---|
| **fde-kit** | A small command-line tool. `fde-kit new <customer>` creates a repo. `fde-kit doctor` checks one. |
| **Model Scout** (`examples/hf-model-scout`) | A real integration built with fde-kit on the Hugging Face Hub API. It is the model for every future target. |

## 2. The big picture

There are three layers:

1. **The kit.** You install it once. It holds one template folder and two commands.
2. **A generated repo.** You create one per target startup. It has the connector framework, evals,
   PII redaction, logging, the Claude client and the document templates.
3. **Your work inside that repo.** A connector for the target's API, a workflow that uses Claude,
   an eval set, and the filled-in memo.

![Architecture: the kit generates and checks a customer repo; the repo talks to the customer's API and to Claude](diagrams/architecture.svg)

Read the diagram top to bottom. `fde-kit new` copies the template into a new repo. Inside the repo,
the workflow uses the connector to call the customer's API and the LLM client to call Claude. Every
call is logged and traced. The eval harness runs the workflow over a dataset and produces a report.
CI runs the tests and the eval gate on every push. `fde-kit doctor` checks that nothing is missing.

## 3. How the CLI and the generated repo fit together

### Making a repo

The CLI does not generate code with clever logic. It copies a folder and replaces a few words.
That keeps the template easy to read: the files in `src/fde_kit/templates/customer/` look like normal
Python, with placeholders such as `__PACKAGE__` in them.

![Scaffold flow: from customer name to 48 files](diagrams/scaffold.svg)

The placeholders (called tokens) are:

| Token | Example for "Acme AI" | Used for |
|---|---|---|
| `__CUSTOMER__` | Acme AI | titles in docs |
| `__SLUG__` | acme-ai | repo and project names |
| `__PACKAGE__` | acme_ai_fde | the Python package folder and imports |
| `__CLASS__` | AcmeAI | the connector class name, `AcmeAIConnector` |
| `__ENV_PREFIX__` | ACME_AI | environment variables, `ACME_AI_API_TOKEN` |
| `__DATE__`, `__KIT_VERSION__` | 2026-12-24, 0.1.0 | headers and the manifest |

Two small rules matter:

- A folder or file named `dot-something` becomes `.something`. Python packaging drops hidden files
  from the installed package, so the template stores `.github` as `dot-github`. A test makes sure no
  real dotfile sneaks into the template.
- Anything you must fill in later is marked `TODO(fde)`. The doctor counts these.

The new repo also gets a small manifest file, `fde.toml`. It records the customer name and package
name, so `fde-kit doctor` knows where to look.

### Checking a repo

`fde-kit doctor` runs ten checks and prints `ok`, `warn` or `FAIL` for each:

| Check | Fails (error) when | Warns when |
|---|---|---|
| manifest | `fde.toml` is missing or broken | |
| files | a required module, test or doc is missing | |
| connectors | no class extends `RestConnector` | |
| fixtures | a fixture file is not valid JSON | no recorded fixtures yet |
| evals | a dataset line is broken or an id repeats | fewer than 10 cases, or no report yet |
| ci | the workflow does not run the eval gate | |
| memo | a required memo section is missing | |
| outreach | the message is over 100 words | |
| docs | | `TODO(fde)` markers remain |
| secrets | something looks like an API key | |

An error means "not ready to send". A warning means "works, but not finished". Use
`fde-kit doctor --strict` right before you send anything: it fails on warnings too.

A fresh repo gives 0 errors and 8 warnings: six docs with TODOs, no fixtures yet, and no eval report
yet (7 once you have run the evals). The finished example gives 0 errors and 0 warnings.

## 4. The components, one by one

Each part below says what it does and why it was built that way. The files live in
`src/<package>/` of every generated repo.

### 4.1 The connector framework (`connectors/`)

Every customer API gets one class that extends `RestConnector`. You set a few class attributes and
write thin methods. The base class handles the rest.

```python
class AcmeAIConnector(RestConnector):
    base_url = "https://api.acme.ai/v1"
    auth = BearerTokenEnv("ACME_AI_API_TOKEN")
    paginator = CursorPagination(items_path="data")
    requests_per_second = 5.0

    def list_records(self, limit=100):
        return self.paginate("/records", {"limit": limit}, max_items=limit)
```

What the base class does on every request, in order:

1. **Auth from environment variables** (`auth.py`). Bearer token, API key in a header or query,
   basic auth, or optional token. Secrets are read only when a request is made, so importing never
   fails. `check_config()` fails fast with the name of the missing variable.
   *Why:* secrets never live in code, and the error tells you exactly what to set.
2. **Throttle** (`ratelimit.py`). Spaces requests to stay under `requests_per_second`, and waits if
   the server said the window is used up. *Why:* it is cheaper to wait a second than to eat a 429.
3. **Idempotency key on POST and PATCH.** Each call gets a fresh key, reused by all its retries.
   *Why:* if the API supports it, a retry never creates a duplicate, while two deliberate identical
   writes stay two writes. A POST or PATCH sent without a key is never retried after a 5xx or a
   timeout, because the server may already have applied it.
4. **Send, then look at the answer.**
   - 2xx or 3xx: return it. If the rate-limit headers say 0 requests remain, pause before the next call.
   - 408, 425, 429, 500, 502, 503, 504, or a network error: wait and retry, up to 5 attempts.
   - Any other 4xx: stop at once and raise a typed error (`AuthError`, `NotFoundError`, `ClientError`).
     *Why:* retrying a bad request never helps.
5. **How long to wait.** If the server sent `Retry-After`, use it. On a 429 with a reset time, use
   that. Otherwise use exponential backoff with "full jitter": a random wait between 0 and
   `0.5 s × 2^(attempt-1)`, capped at 30 s. *Why:* random waits stop many clients from retrying at
   the same moment. If the server asks for a longer wait than the cap, the connector raises
   `RateLimitedError` instead of retrying too early.
6. **Rate-limit headers in four styles.** `parse_rate_limit()` understands `Retry-After` (seconds or
   a date), GitHub-style `X-RateLimit-*` (reset as a timestamp or as seconds), `RateLimit-Remaining`,
   and the newer `RateLimit: "api";r=497;t=47`. *Why:* every API does this differently, and the
   example API uses the newest style, which most retry libraries ignore.
7. **A trace span per attempt** with status, latency and remaining quota. The query string is
   stripped first, so tokens in URLs never reach the logs.

**Pagination** (`pagination.py`) is a pluggable strategy: cursor in the body, `Link` header, page
number, or offset. `paginate()` yields items and takes `max_pages` and `max_items` caps. Always set a
cap when you explore an unknown API. Page and offset walks stop on an empty page, not a short one,
because many servers cap the page size below what you asked for. `paginate()` raises if the server
repeats a page (a stuck cursor) or sends a next link to another host (it would receive your auth headers).

Query parameters can be a dict or a list of pairs. The list form exists because real APIs repeat
keys, for example `filter=de&filter=license:mit`.

### 4.2 Recorded fixtures (`connectors/fixtures.py`)

Tests should not call the real API: it is slow, it has rate limits, and it changes. But fake
responses written by hand drift away from reality. Recorded fixtures solve both problems.

| `FDE_FIXTURES` | Behaviour |
|---|---|
| `off` | normal network calls (the default for real use) |
| `record` | call the real API and save each response as a JSON file |
| `replay` | serve saved responses; a request with no recording raises `FixtureMissingError` |
| `auto` | replay if recorded, otherwise record |

Details that matter:

- Each request maps to one file. The name comes from the method, host, path and a hash of the sorted
  query and body.
- **Credentials are removed before saving.** Sensitive headers are dropped and sensitive query
  parameters become `REDACTED`. They are also left out of the hash, so a recording made with one key
  replays with another.
- Encoding headers like `content-encoding: gzip` are dropped, because the saved body is already
  decoded. Keeping them would corrupt the replay.
- The throttle only runs before real network calls, and the real HTTP transport is created only when
  needed. Together these took the example's test suite from 72 seconds to 3 seconds.

### 4.3 The LLM client (`llm.py`)

One call, `complete(system, prompt)`, and three backends behind it. `LLM_PROVIDER` picks one:

| `LLM_PROVIDER` | Uses | For |
|---|---|---|
| `claude_code` | your own Claude Code login (your Claude subscription) | your local testing only |
| `anthropic` | the Claude API with an API key | CI and anything deployed |
| `fake` | keyword rules, offline | tests and offline evals |

If you set nothing, it picks `claude_code` when the `claude` CLI is installed, then `anthropic` if a
key is set, then `fake`. In CI it never uses a subscription. `FDE_FAKE_LLM=1` always forces the fake,
and the test suite sets it.

**The Claude Code backend** runs `claude -p --model sonnet` with no tools, no saved session and your
own settings turned off (`--safe-mode`). It removes `ANTHROPIC_API_KEY` from the subprocess, so it cannot
bill a key, and `CLAUDECODE`, so it also works when started from inside a Claude Code session.
`is_error: true` becomes an `LLMUnavailable` error that says what to do, for example "run `claude auth
login`". Judges use `opus`, a different model from the worker. A run makes at most 50 calls
(`FDE_MAX_LLM_CALLS`), because this is your subscription.

Starting the CLI takes about 4.5 s, whatever the flags. So code that makes several calls for one request
wraps them in `with session(llm) as s:`. With claude_code, that keeps one CLI process
(`--input-format stream-json`) for the whole request; with the other backends it does nothing. A session
restarts after 6 turns, and every turn still counts against the budget.

*Why this backend?* It gives you real answers on day one, before anyone hands you an API key. It is
not for customers: a deployed system must use the API with a key.

**The API backend:**

- uses `claude-sonnet-5-6` by default (`FDE_MODEL` to change it),
- sets `output_config.effort` to `low` (`FDE_EFFORT`). Sonnet 5.6 always thinks; effort controls
  how much,
- turns on server-side refusal fallbacks, so if the model declines, the API retries on a fallback
  model in the same call (`FDE_FALLBACKS=0` to turn off),
- **redacts PII from the prompt before it leaves your machine,**
- raises `LLMRefusal` if the final answer is still a refusal, and logs token counts in a span.

`complete_json()` asks for JSON, parses it even if wrapped in code fences or prose, and checks it
against a small schema if you pass one. If the answer is not usable, it retries once and says what was
wrong. It does not retry when the backend itself is down (expired login, budget used up).

*Why a fake?* So tests and evals run anywhere, with no key and no cost. Every eval report says in
bold which client ran, so a fake number is never mistaken for a real one.

### 4.4 PII redaction (`pii.py`)

Finds and replaces personal data in text: emails, phone numbers, credit cards, IBANs, US social
security numbers, IP addresses and API keys.

- Cards are confirmed with the Luhn checksum, IBANs with the mod-97 check, IPs by range. This cuts
  false alarms: `4111 1111 1111 1112` is not flagged because it fails Luhn.
- Phone numbers must look like phones (`+country`, `(area)`, or `415-555-0199`). Plain groups of
  digits separated by spaces are not phones, because that is how card and IBAN fragments look.
- When two matches overlap, the longer one wins.
- Three modes: `tag` gives `[EMAIL]` (best for prompts), `mask` keeps the last 4 digits, `hash` gives
  a stable pseudonym like `[EMAIL:3f2a…]` so records can still be joined.
- `redact_obj()` walks dicts and lists, and blanks values under keys like `password` or `token`.

*Why regex and not a machine-learning model?* Fast, no download, deterministic and easy to test. The
honest limit: it does not catch names or street addresses. A NER tool such as Presidio could be added
behind the same function later (it is one of the exercises).

### 4.5 Logging and tracing (`observability.py`)

- `configure_logging()` prints one JSON object per line (or readable text with `LOG_FORMAT=text`).
  Each line carries the current trace id, and messages are PII-redacted by default.
- `span("name", **attributes)` times a piece of work. Spans nest: a child knows its parent and
  shares the trace id. Errors are recorded with their message redacted. The last 1000 spans are kept
  in memory (`SPAN_SINK`), which tests use to check behaviour.
- If OpenTelemetry is installed and `OTEL_EXPORTER_OTLP_ENDPOINT` is set, each span is also sent
  there. That reaches Langfuse, Honeycomb, Datadog and others.

*Why standard library only?* It works on any machine and in any customer's environment, and the
OpenTelemetry bridge is there when a real backend exists.

### 4.6 The eval harness (`evals/`)

Evals answer "how good is it?" with numbers you can defend.

- **Dataset:** one JSON object per line with `id`, `input`, `expected` and `tags`. The loader rejects
  broken lines and repeated ids, and names the line number.
- **Scorers:** each one turns (case, output) into a score from 0 to 1 and a pass/fail. Built in:
  `exact_match`, `contains_all`, `no_pii`, `max_length`, `has_keys`.
- **LLM-as-judge:** `LLMJudge` sends a rubric, the input and the output to a model, asks for a 1-5
  score in JSON, and maps it to 0-1. If the judge breaks, the score is 0 with the error, and the run
  continues.
- **Report:** pass rate, error rate, latency p50 and p95, the mean of every scorer, pass rate per
  tag, and a list of failures with the reason. Saved as Markdown and JSON.
- **Quality gate:** `check_gate()` compares metrics with `evals/thresholds.json`. Keys ending in
  `_max` are upper bounds. CI runs `python evals/run_evals.py --gate` and fails if a bound is missed.

*Why its own harness?* About 250 lines that run offline in CI with no account. A promptfoo config is
included for its viewer. Langfuse was ruled out as the core because it needs an account or a server.

### 4.7 Templates and CI

`docs/` holds six templates: `CUSTOMER_BRIEF.md` (fill before coding), `DEPLOYMENT_MEMO.md` (the
one-pager), `RUNBOOK.md`, `LOOM_SCRIPT.md`, `OUTREACH.md` (a message of at most 100 words between two
markers, checked by the doctor), and `DECISIONS.md`. The repo also gets a ruff configuration, a
`.gitignore` and a `.gitattributes` that keeps line endings LF.

`.github/workflows/ci.yml` installs the repo, runs the tests offline, runs the eval gate (with the
Claude API if the repo has an `ANTHROPIC_API_KEY` secret, never a subscription) and uploads the report.

## 5. The worked example, end to end

### The scenario

A small SaaS company wants an open model for a feature it will sell, for example sorting support
tickets in German. The product manager asks an engineer: "Which open model can we legally use?" The
engineer searches the Hugging Face Hub, opens a dozen model pages, and checks language, license and
size by hand. That takes hours. A wrong license often shows up only when a big customer's legal
team reviews the product.

**Model Scout** answers that question in one command:

```bash
python -m hf_model_scout "We sell a helpdesk SaaS and want to auto-triage incoming German support tickets by urgency."
```

It returns five models, each with license, downloads, size, last update, a short reason and named
risks, plus how many models were looked at and why the others were dropped.

### Why this API

The Hub API needs no account, every AI startup uses the Hub, and the question it answers is real and
costly. It also turned out to have clear, provable friction. Four other no-key APIs were scored
against it (see section 6).

### How one request flows

![Model Scout sequence: Claude for judgment, code for rules](diagrams/example-sequence.svg)

1. **Requirements (Claude).** The use case, with PII removed, goes to Claude, which returns JSON:
   task, languages, commercial use or not, a size limit, up to two keywords, and optionally one
   alternative task (zero-shot classification when the categories are the team's own).
2. **Check the requirements (code).** The task must be one the Hub knows. Languages must be real
   two-letter codes. The size must be a number. A bad task falls back to `text-generation`, with a
   warning in the output.
3. **Search the Hub (connector).** One search by task and language, sorted by downloads. One more
   by keyword if there is one, and one for the alternative task. If the language filter finds fewer than 5 models, a wider search runs
   and the extra results are flagged "language unverified". Models whose license tag is just `other`
   get one detail call each (at most 4) to find the real license name.
4. **Filter and rank (code).** Drop models with the wrong task, a license that does not allow
   commercial use (when it is needed), too many parameters, or the wrong language. Flag gated models,
   licenses with extra conditions, unknown sizes and stale models. Rank by downloads, likes, language
   match, keyword match and recent updates. Models for the alternative task are kept too.
5. **Explain (Claude).** The top 20 candidates go to Claude as facts only, each with its task and the
   tags that show what it does. It picks up to 5 real fits (fewer rather than pad the list) and writes
   a reason and risks for each.
6. **Check the answer (code).** Any model id that was not in the candidate list is dropped and
   counted. If nothing valid comes back, the plain ranking is used instead.

The key idea: **Claude handles judgment, code handles guarantees.** Claude never decides whether a
license is usable. That decision happens before Claude sees the list, and its answer is checked
after. So "no unusable license on the list" is true by construction.

### The license policy (`licenses.py`)

| Class | Meaning | Examples |
|---|---|---|
| permissive | commercial use fine | apache-2.0, mit, bsd-3-clause, cc-by-4.0 |
| conditional | commercial use allowed with terms to review | llama3.1, gemma, openrail, gpl-3.0 |
| non_commercial | research or non-commercial only | cc-by-nc-4.0, cc-by-nc-sa-4.0 |
| unknown | no license, or `other` with no name | treated as not usable |

The license is read from three places, because the Hub has no single license field: the model card
metadata, the `license_name` when the license is `other`, and the `license:` tag.

### The friction found (F1 to F8)

These were found by probing the live API with `curl` on 24 December 2026. Each one has a test and a
workaround in `connectors/hub.py`.

| # | What happens | Why it hurts an integrator | Workaround in code |
|---|---|---|---|
| F1 | `language=de` is silently ignored. Even `language=zz` gives the same list. `filter=de` works. | You think you filtered by language. You did not. | send `filter=<lang>`; a test checks `language=` is never sent |
| F2 | `license=apache-2.0` is ignored too. `filter=license:apache-2.0` works. | License filtering looks done but is not. | use `filter=license:...` |
| F3 | An unknown task name returns `200 []`. | A typo looks like "no models exist". | check tasks against a known list; raise `UnknownTaskError` |
| F4 | A model that does not exist returns `401 Invalid username or password`. | You debug your credentials for a typo in a model name. | map it to `ModelNotFoundOrPrivate` with a clear message |
| F5 | `limit` above 1000 is cut to 1000 without notice. `X-Total-Count` is advertised but never sent. | Silent truncation; no way to know the total. | cap at 1000 and follow `Link` pages |
| F6 | Rate limits come only as `RateLimit: "api";r=497;t=47`. | Common retry helpers do not read it, so clients hit 429s. | the base connector parses it and pauses at 0 |
| F7 | There is no license field. It is a tag, card metadata, `other` plus a name, or missing. | Every integrator writes their own license extraction. | `extract_license()` reads all three places |
| F8 | Asking for card metadata pulls in benchmark tables. One page of 25 Chinese embedding models: 3.14 MB with it, 21.7 KB without. | Slow pages and huge caches. | list without card data; fetch details only for `license:other` |

F8 was found because the first set of recorded fixtures was 9.8 MB. Removing card data from list
calls brought it to 1.4 MB (74 files).

A live test (`pytest -m live`) re-checks F1, F4 and F6 against the real API, so you notice the day
Hugging Face fixes them.

## 6. Key decisions and tradeoffs

Decisions were scored from 1 to 5 instead of asked. The full tables are in `docs/DECISIONS.md`.

**Which API for the example.** Hugging Face Hub scored 24. The others: OpenAlex 18, arXiv 17
(slow, 1 request every 3 seconds), PyPI 16, GitHub without a token 13 (60 requests per hour). The Hub
won on relevance to AI startups, the amount of real friction, and a workflow where Claude truly helps.

**How to template.** Plain token replacement (score 17) beat Jinja2 (15) and Copier or Cookiecutter
(13). Templates stay readable Python and the CLI needs no libraries. The cost: no conditional
sections. If that is ever needed, Copier is the upgrade.

**Eval stack.** Own harness plus an optional promptfoo config (18) beat promptfoo alone (15, needs
Node) and Langfuse (12, needs an account or server). Traces can still reach Langfuse over OpenTelemetry.

**Fixtures.** Own recording transport (20) beat vcrpy (13) and respx (13): it strips credentials from
both headers and query parameters and leaves them out of the match key.

**JSON from the LLM.** A prompt plus tolerant parsing, a small schema check and one retry, instead of
the API's structured outputs. It works the same with all three backends. Structured outputs are the
upgrade path for the API backend.

**Real calls before you have a key.** Calling the `claude` CLI (score 22) beat the `claude-agent-sdk`
package (17): no new dependency, and easy to test with a stub. `--bare` was rejected because it skips
the saved login. `--safe-mode` keeps the login and turns off your CLAUDE.md, hooks and plugins.

**The fake LLM is imperfect on purpose.** It uses keyword rules, so it gets about 75% of tasks right.
That gives the eval real failures to show. A perfect fake would make the eval meaningless.

**Example-specific choices:**

- Unknown or `other` licenses count as not usable. A false "needs review" costs a minute. A false
  "safe" can cost a deal.
- Only non-English languages are used as a search filter, because many good English models carry no
  `en` tag.
- The eval pins the date to 24 December 2026. Ranking uses "updated recently", so replayed fixtures
  must see the same date every time.
- The naive baseline uses the correct (gold) requirements, so the comparison measures the API
  integration alone, not the LLM.
- CI thresholds were set from the fake run. The hard guarantees (license safety, no invented ids, no
  errors) are already at their final values.

## 7. How to run, test and evaluate

### Install

```bash
cd fde-kit
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

### The kit

```bash
pytest                                    # 32 tests, incl. one that builds and tests a repo
fde-kit new "Acme AI" --dir ../acme-ai-fde
cd ../acme-ai-fde && pip install -e ".[dev]"
pytest                                    # 95 passed, 2 live tests skipped
FDE_FAKE_LLM=1 python evals/run_evals.py --gate   # offline; writes evals/reports/latest.md
fde-kit doctor                            # 0 errors; 8 warnings list what to fill
```

### The example

```bash
cd examples/hf-model-scout
pip install -e ".[dev]"
pytest                                    # 109 passed, offline
pytest -m live                            # re-checks friction against the real API
FDE_FAKE_LLM=1 python evals/run_evals.py --gate   # 24 cases + naive baseline, offline
LLM_PROVIDER=claude_code python evals/run_evals.py  # 12 cases on real Claude, your subscription
python -m hf_model_scout "Transcribe Spanish sales calls, commercial, under 1B parameters"
fde-kit doctor . --strict                 # 0 errors, 0 warnings
```

Useful switches:

| Variable | Effect |
|---|---|
| `LLM_PROVIDER=claude_code` | real Claude on your own subscription (local testing; `claude auth login` first) |
| `LLM_PROVIDER=anthropic` | the Claude API with `ANTHROPIC_API_KEY` (or `ant auth login`) |
| `FDE_FAKE_LLM=1` | force the fake, whatever else is set |
| `FDE_MAX_LLM_CALLS` | cap on subscription calls per run (default 50) |
| `FDE_FIXTURES=replay` | forbid all network calls to the API |
| `FDE_FIXTURES=record` | refresh fixtures from the real API |
| `LOG_FORMAT=text LOG_LEVEL=DEBUG` | readable logs with every span |

To refresh the example's fixtures: delete `tests/fixtures/cassettes/*.json`, then run
`FDE_FIXTURES=record python evals/run_evals.py --concurrency 1`.

## 8. Eval results explained

The example's eval has 24 realistic use cases: classification, speech, embeddings, translation,
vision, size limits, research-only cases and some deliberately tricky ones. Each has gold labels for
the task, languages, commercial use and size limit.

There are two runs. The main one covers all 24 cases with the **fake** LLM, offline. The second
covers 12 of the cases with **real Claude**, through the developer's Claude Code subscription (36 calls;
today `sonnet` for the steps and `opus` as judge; the runs below used `opus` steps and a `sonnet` judge). The Hub data is real in both: recorded responses of the
live API.

### The headline: naive integration vs Model Scout

The naive version is what a first-time integrator writes from the parameter names:
`GET /api/models?pipeline_tag=...&language=<lang>&sort=downloads&limit=5`, top 5, no license check.

| Metric | Naive | Model Scout |
|---|---|---|
| Recommended models you cannot use commercially (commercial cases) | 11.4% of 105 | **0.0%** of 105 |
| Recommended models tagged with the requested language | 27.3% of 55 | **60.0%** of 55 |

Why the naive numbers are bad: `language=` does nothing (F1), so the naive query returns the most
downloaded models for the task in any language and under any license.

Why Model Scout is at 0%: the license filter runs in code before Claude sees the list. This number
does not depend on which LLM runs.

Why only 60% and not 100%: many good multilingual models carry no language tags on the Hub. Model
Scout keeps them and flags them "language unverified" instead of hiding them.

### The two layers

The scores are split so that a failure points at its cause.

| Layer | Metric | Value (fake LLM) |
|---|---|---|
| Requirements (LLM step) | task exact match | 75.0% |
| | languages correct | 100% |
| | commercial flag correct | 95.8% |
| | size limit correct | 100% |
| Shortlist (code + Hub) | no unusable license | 100% |
| | no invented model ids | 100% |
| | shortlist not empty | 100% |
| | language verified (average share) | 100% |
| | judge score (fake judge) | 1.0 |
| Overall | cases passing every scorer | 70.8% (17 of 24) |

How to read this: the fake gets 6 tasks wrong (for example, it reads "extract company names" as text
generation instead of named-entity recognition). Each wrong task leads to the wrong search, so the case
fails. That is why the overall pass rate is low while the code-level guarantees stay at 100%. Real
Claude got every task right (next section).

### The real-Claude runs, and how a 16.7% became 91.7%

`LLM_PROVIDER=claude_code python evals/run_evals.py` runs 12 of the 24 cases (36 calls) and writes
`evals/reports/claude_code/latest.md`, labelled as real Claude. Twelve cases is a sample: read the
numbers as a direction, not a precise score.

| Metric | First real run | After the fixes |
|---|---|---|
| task exact match | 100% | 100% |
| languages / commercial / size limit | 91.7% / 100% / 100% | 100% / 100% / 100% |
| no unusable license / no invented ids | 100% / 100% | 100% / 100% |
| language verified (average share) | 82.2% | 100% |
| judge score (Claude judge) | 0.54 | **0.81** |
| cases passing every scorer | 16.7% (2 of 12) | **91.7%** (11 of 12) |
| median time per case | 37.5 s | 19.2 s |

The first run looked like a failure. The two layers said where: requirements were perfect, the
shortlists were not. In 9 of the 10 failures the judge said the models had the right Hub
`pipeline_tag` but did a different job, for example sentiment models for an "urgency" classifier.
Checking the gates, the prompts and the judge one at a time found four real causes and one
calibration problem:

1. **Claude only saw 8 candidates**, the most downloaded. For a custom classifier those are all
   sentiment models. The pool is now 20, and each candidate shows its task, tags and training datasets.
2. **No search path for a team's own categories.** The requirements step can now add
   `zero-shot-classification` as an alternative task: NLI models take arbitrary labels, such as
   "billing / technical / sales", without training data. The prompt also asks for fewer, real fits
   instead of five padded ones.
3. **A scoring bug.** The language check read a display list cut to 8 tags, so a model tagged with
   100 languages "did not support" Portuguese.
4. **Two gold labels contradicted the spec** (they expected English where the text names no language).
5. **The judge rubric defined scores 5, 3 and 1, but passing needs a 4.** It now defines all five.

The rubric change could flatter the result, so it was measured: the new shortlists scored with the
**old** rubric get a judge mean of 0.71 and an overall pass rate of 66.7%. About 0.17 of the judge gain
comes from the product, about 0.10 from the clearer rubric. Latency halved without a latency change: the
first run shared the subscription with other sessions and fetched more Hub data live, so treat it as noise.
A real latency fix came later: see scenario 4 in chapter 9 (19.2 s → 13.4 s, with quality up).

The naive baseline on the same 12 cases: 16.4% of recommended models unusable commercially (Model
Scout 0.0%), 31.4% tagged with the requested language (Model Scout 63.3%, and 70.0% after the latency work).

The fake judge only checks that each reason mentions the license and downloads, so its 1.0 means
little. The real judge uses Claude with a rubric. Spot-check a real judge against your own reading
before trusting it.

### The quality gate

`evals/thresholds.json` for the example: pass rate at least 0.5, task accuracy at least 0.7, license
safety 1.0, invented ids 1.0, non-empty shortlist at least 0.95, error rate at most 0. Raise the first
two after a full 24-case run on the API, and a human read of 10 judged shortlists, confirm the
real-Claude numbers.

## 9. Real-world scenarios

The guide so far describes the kit. This chapter shows it in use. An FDE starting an engagement ran
seven scenarios end to end on Windows 11, through the real CLI, a generated project and the worked
example. Each one found something; every fix has a regression test. The full write-up is
`docs/scenarios.md`; every case with its test name is in `docs/edge-cases.md`.

| # | Scenario | Result |
|---|---|---|
| 1 | Day 1: scaffold and first green run | passed, nothing to fix |
| 2 | Point the connector at a real API (GitHub) | 2 fixes |
| 3 | The customer's API misbehaves | 2 fixes |
| 4 | Make the LLM step good and fast | p50 19.2 s → 13.4 s |
| 5 | A product team uses the worked example | 5 fixes |
| 6 | Hand-over day | 3 fixes |
| 7 | Odd names and machines | 8 fixes; macOS still open |

### Scenario 1: day 1

*Northwind Freight* wants shipment-delay notes. Goal: a tested repo before any customer code.

![Day 1: scaffold, install, test, gate, doctor](diagrams/scenario-1-day1.svg)

Everything worked as printed. `doctor` listed only the TODOs that a person must fill in.

### Scenario 2: a real API

*Harbor DevTools* wants a one-line triage note for each open GitHub issue. The FDE changed about 15 lines
of the connector, recorded one live response and then worked offline.

![Real API: record once, replay offline, summarise in one Claude session](diagrams/scenario-2-real-api.svg)

What broke: when Claude wrote more than 160 characters, the summary was cut in the middle of a word. It
is now shortened at a word boundary. An empty issue also cost a Claude call; it now returns at once.

### Scenario 3: a bad day for the API

A local server played the API and misbehaved on purpose. Every answer must end in a clear, typed error.

![What the connector does with each kind of answer](diagrams/scenario-3-bad-api.svg)

What broke: an HTML login page (from a company proxy) crashed with a raw JSON error. It is now an
`UnexpectedResponseError` that says to check `base_url` or the proxy. GitHub's rate limit (a 403 with
no requests left) was reported as a permission problem, which sends people after the wrong fix. It now
waits and retries like a 429.

### Scenario 4: faster without getting worse

The goal was a p50 well under 15 s on the example's 12 real cases, with quality at least as good.

![Before and after: one CLI start per request instead of two](diagrams/scenario-4-latency.svg)

Where the time went: half of every request was starting the `claude` CLI, twice. Three changes fixed it.
A request now keeps one CLI process (`with session(llm) as s:`). The claude_code backend uses Sonnet
instead of Opus. The rationale is one sentence with up to three short risks.

To compare fairly, the same Opus judge scored both versions.

| 12 real cases | before | after |
|---|---|---|
| cases passing every scorer | 83.3% | **91.7%** |
| usefulness (Opus judge) | 0.75 | **0.79** |
| median time (p50) | 19.2 s | **13.4 s** |
| slow case (p95) | 23.6 s | **14.8 s** |

The judge is now Opus, a different model from the worker: a Sonnet judge gave the same Sonnet outputs
0.85. With an API key there is no CLI start-up, so a deployed request takes about 7-8 s.

### Scenario 5: a product team tries odd requests

![The example's checks, from use case to shortlist](diagrams/scenario-5-product-team.svg)

What broke, and what happens now:

- An **empty use case** cost two Claude calls and "recommended" a 685B model. Now it is refused before any
  call.
- **"Under 1 million parameters"** still returned 1.8B and 7B models, because the Hub had no size for them.
  Now the size is read from the model name, so the cap holds.
- **Klingon** ("tlh") was cut to "tl", which is Tagalog. Unknown codes now give a warning instead.
- **A missing `claude` CLI** printed a Python traceback. Now it prints one line and exits with code 3.
- **`--top 0`** returned an empty list. It is now a usage error.

German input and a prompt-injection attempt already worked.

### Scenario 6: hand-over day

![Hand-over: pre-commit and doctor until clean](diagrams/scenario-6-handover.svg)

What broke: generated repos had no pre-commit config. With one, a fresh scaffold failed its own ruff
check when the package name was long. Repos now ship the config and pass it for any name. One planted
key was reported twice. `doctor` now also warns about email addresses inside recorded fixtures.

### Scenario 7: odd names and machines

![How a customer name becomes a folder and a package](diagrams/scenario-7-names.svg)

What broke: "Café Olé GmbH" became `caf-ol-gmbh`. Accents now fold to plain letters (`cafe-ole-gmbh`).
A 290-character name passed Windows' 260-character path limit. Names are now capped at 40 characters,
and a folder that is too deep gets a hint. A keyword package name and a name in a non-Latin script now
get accurate messages. macOS was not available, so the kit's CI gained a macOS job. Its first run never
got a GitHub runner, so the job is now advisory and macOS is still unverified.

One more Windows case: a pipe or redirect uses the cp1252 code page, not UTF-8. "Café" arrived as "Caf�",
and a name such as "Łódź" crashed the CLI. The kit and generated repos now switch their output to UTF-8
(`utf8_stdio()`), unless `PYTHONIOENCODING` says otherwise.

### All edge cases, in plain English

58 cases were checked: 37 were already right, 20 were fixed (each with a test), and 1 is open: macOS,
waiting for a GitHub runner.
The main ones:

| What happened | What it does now |
|---|---|
| Accents vanished from folder names | folded to plain letters |
| A very long customer name crashed on Windows | cut to 40 characters at a word |
| A folder too deep for Windows | a hint that names the path limit |
| A keyword or non-Latin name got a vague error | the error says exactly what is wrong |
| A fresh repo failed its own lint | passes for any name; ships a pre-commit config |
| One leaked key reported twice | reported once |
| Emails in recorded fixtures went unnoticed | `doctor` warns and names the file |
| An HTML login page crashed the connector | a typed error that suggests the fix |
| GitHub's rate limit looked like a permission error | waits and retries |
| A summary was cut mid-word | shortened at a word |
| An empty record still called Claude | no call |
| An empty use case called Claude twice | refused first |
| A size cap let unknown-size models through | size read from the name |
| Klingon was searched as Tagalog | warning, no wrong filter |
| A missing CLI printed a traceback | one line, exit code 3 |
| Every request started the CLI twice | once |
| Piped output on Windows showed `Caf�`, or crashed on "Łódź" | UTF-8 output |
| The macOS CI job never got a runner | advisory job; macOS still unverified |

Retries, rate limits, timeouts, login expiry, budgets, refusals, CI without keys and PII redaction were
already right. Each is listed with its test in `docs/edge-cases.md`.

## 10. The outreach playbook, in brief

The full version is `docs/PLAYBOOK.md`. The shape:

![Outreach workflow: pick, build in three days, send once, follow up once](diagrams/outreach.svg)

1. **Pick** one startup from a short list. It needs a public API you can use this weekend, a likely
   FDE role, customers who integrate it, a customer job you understand, and a named person to write to.
2. **Brief first.** Fill `CUSTOMER_BRIEF.md` before writing code, including the metrics you will
   measure. Otherwise you will pick the metric that flatters you later.
3. **Find friction** (the most valuable part). Read the quickstart literally. Send bogus values to
   every filter. Check typos, missing resources, page limits, rate-limit headers, payload sizes,
   idempotency and auth errors. Turn each finding into a test and a workaround.
4. **Build in three days.** Day 1 connector and friction. Day 2 workflow and eval with a naive
   baseline. Day 3 memo, Loom, outreach, `fde-kit doctor --strict`.
5. **Package.** One-page memo that leads with the customer's outcome and one number. Loom under 3
   minutes, with one friction point shown live. Outreach under 100 words.
6. **Send** to one named person, yourself. Follow up once after 4-5 working days, with something
   new. Then stop and log it.

Things to avoid: mocking an API you cannot access, a memo that is a feature list, friction framed
as "your API is bad", numbers from a fake presented as model quality, and sending the same build to
many startups.

## 11. Talking about it: interview and founder questions

Short answers you can give in your own words.

**"What is this, in one sentence?"**
A scaffolding tool that sets up a tested integration repo in one command, so a 2-3 day build on a
startup's API goes into their problem, not plumbing. Plus one real example on the Hugging Face API.

**"What was the most interesting thing you found?"**
`language=` is silently ignored on the Hub's model search. A naive integration then recommends the
wrong models: only 27% in the right language, and 11% with licenses you cannot ship. The fix is one
parameter name, but nothing tells you.

**"How do you stop the LLM from making mistakes that matter?"**
I let it do judgment and keep guarantees in code. The license filter runs before Claude sees the
candidates, and every model id it returns is checked against the list. License safety is 100% by
construction, not by hoping the model behaves.

**"Your main numbers came from a fake model. Why should I trust them?"**
The integration numbers (11.4% to 0%, 27% to 60%) do not depend on the LLM: they compare query
strategies on real recorded API responses. Every report says in bold which LLM ran. A 12-case run on
real Claude then confirmed the license result (0%) and got every task right. Its first run passed only 2
of 12 cases; finding out why (a pool of 8 candidates, no zero-shot path, a scoring bug, a loose rubric)
took it to 11 of 12, and I re-scored with the old rubric to show most of that gain is real.

**"How do you test code that calls an external API?"**
Record real responses once, with credentials stripped, then replay them offline. Replay mode raises
on any request that was not recorded, so a test can never quietly hit the network. A separate live
test checks that the API still behaves the way the workarounds expect.

**"How do you handle rate limits and retries?"**
Retry only what can succeed: timeouts, 429 and 5xx. Never other 4xx. Honour `Retry-After` and reset
headers; otherwise exponential backoff with random jitter. Pause before the next call when the window
is used up. Writes carry an idempotency key, so a retry does not create duplicates, and a write
without one is never retried after a timeout.

**"What would you do in week 1 here?"**
Days 1-2: listen. Read recent support threads about the API and join customer calls to rank the
friction by how often it hurts. Days 3-4: ship the top fix with tests and a docs page. Day 5: turn
the eval into a recurring check so silent changes show up as a failing test.

**"What would you change with more time?"**
Run all 24 cases on the API, have a human check 10 judged shortlists, then raise the thresholds. Switch to structured outputs. Add token cost per case
to the gate. Add a NER model for names in the PII module.

**"Why build your own eval harness and fixture recorder?"**
Each is a few hundred readable lines that run offline with no account. I can explain every line,
which matters more in an FDE role than using the biggest framework.

**A founder might ask: "Is this a product?"**
No. It is how I work. The tool makes my builds fast and consistent, and the example shows what you
would get from me in a week.

## 12. Exercises: learn by doing

Do these in order. Use the tests as your specification.

### A. Rebuild a module without AI (2-4 hours each, then compare with the original)

1. `ratelimit.py`: parse all four header styles and write the backoff. Spec:
   `test_rate_limit_header_formats`.
2. `fixtures.py`: a record/replay transport. Spec: `test_record_then_replay_offline`. Ask yourself
   why `content-encoding` headers are dropped.
3. `pii.py`: emails, phones, cards with Luhn, IBANs with mod-97, overlap handling. Spec:
   `tests/test_pii.py`, including the false-positive cases.
4. `evals/harness.py`: run cases, catch errors per case, compute means, tags, p50/p95, and the gate.

### B. Inject a bug, then find it

Change one thing, run `pytest`, and find the cause from the failure before looking at your change.

| Bug to inject | Test that should catch it |
|---|---|
| A new idempotency key on every attempt | `test_idempotency_key_is_stable_across_retries` |
| Add 404 to the retry list | `test_4xx_is_not_retried` |
| Treat every reset header as seconds | `test_rate_limit_header_formats` |
| Include `api_key` in the fixture hash | `test_record_then_replay_offline` |
| Send `language=` instead of `filter=` | `test_language_goes_in_filter_not_language_param` |
| Classify `cc-by-nc-4.0` as permissive | `test_classify`, and the eval gate fails |
| Trust Claude's model ids without checking | `test_rationale_drops_invented_ids_and_falls_back` |
| Forget to reset the span on exit | `test_spans_nest_and_share_trace_id` |

Two bugs no test catches, to discuss: using today's date in the eval (rankings drift slowly over
time), and sending 50 candidates to Claude instead of 8 (cost goes up, nothing fails). How would you
catch each?

### C. Extend it

1. Run the eval with a real key, compare with the fake, raise the thresholds, update the memo.
2. Switch the requirements step to structured outputs and measure the parse retries.
3. Add token cost per case to the report and a `cost_per_case_max` gate.
4. Build a second integration with `fde-kit new` on another no-key API, and time yourself against
   the three-day plan.

## Appendix: where things are

| Path | What |
|---|---|
| `src/fde_kit/cli.py` | the `new`, `doctor` and `version` commands |
| `src/fde_kit/scaffold.py` | names, tokens, copying the template |
| `src/fde_kit/doctor.py` | the ten checks |
| `src/fde_kit/templates/customer/` | the template tree |
| `tests/` | the kit's tests |
| `examples/hf-model-scout/src/hf_model_scout/connectors/hub.py` | Hub connector and F1-F8 |
| `examples/hf-model-scout/src/hf_model_scout/scout.py` | the Model Scout pipeline |
| `examples/hf-model-scout/src/hf_model_scout/licenses.py` | license policy |
| `examples/hf-model-scout/src/hf_model_scout/fake.py` | the offline stand-in for Claude |
| `examples/hf-model-scout/evals/` | dataset, runner, thresholds, reports |
| `examples/hf-model-scout/docs/DEPLOYMENT_MEMO.md` | the finished one-page memo |
| `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md` | project front page and history |
| `docs/PLAYBOOK.md`, `docs/LEARNING.md`, `docs/DECISIONS.md` | method, reading order, scored decisions |
| `docs/guide/` | this guide and its build script |

**Glossary.** *FDE*: an engineer who ships working software inside a customer's environment.
*Friction point*: a reproducible obstacle an integrator hits, with evidence and a fix. *Fixture*: a
recorded API response replayed in tests. *Quality gate*: a CI step that fails when eval metrics drop.
*LLM-as-judge*: a model that scores outputs against a rubric.
