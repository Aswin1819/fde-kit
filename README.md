<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/banner-dark-1280x640.png">
  <img alt="fde-kit: one command scaffolds a customer integration repo" src="docs/images/banner-light-1280x640.png">
</picture>

# fde-kit

[![ci](https://github.com/Aswin1819/fde-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/Aswin1819/fde-kit/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![license](https://img.shields.io/badge/license-MIT-blue)

**Scaffold a customer-deployment repo in one command, so a 2-3 day integration on someone's API is spent
on their problem, not on plumbing.**

![fde-kit new scaffolds a repo, fde-kit doctor checks what is still missing](docs/images/demo.svg)

## The problem

A forward-deployed engineer (or a solutions engineer, or anyone building a quick integration on a
startup's public API) has two or three days to show value. Most of that time goes to the same plumbing
every time: retries and rate limits, pagination, recorded test fixtures, an eval harness so the memo can
quote numbers, PII redaction before anything reaches an LLM or a log, tracing, and the write-up a founder
actually reads. fde-kit generates all of that, tested, so day one starts on the customer's problem.

## How it works

1. `fde-kit new "Acme AI"` renders a template into a new repo: a `RestConnector` framework, a fixture
   recorder, an eval harness with a CI quality gate, PII redaction, JSON logging with spans, an LLM client,
   and memo, runbook and outreach templates. Generated repos pass 95 tests offline out of the box.
2. You subclass the connector for the customer's API, record real responses once, and write the workflow.
3. `fde-kit doctor` checks what is still missing (unfilled `TODO(fde)` markers, no fixtures, no eval
   report, an outreach message over 100 words, leaked keys). `--strict` is the "ready to send" check.

The CLI is standard-library Python with no dependencies. Generated repos need `httpx`, plus a way to call
Claude: your own `claude` CLI login for local testing, or `anthropic` and an API key for CI and deployment.

## Quickstart

macOS / Linux:

```bash
git clone https://github.com/Aswin1819/fde-kit.git && cd fde-kit
python -m venv .venv && . .venv/bin/activate
pip install -e .

fde-kit new "Acme AI" --dir ../acme-ai-fde
cd ../acme-ai-fde
pip install -e ".[dev]"
pytest                                          # 95 tests, offline
FDE_FAKE_LLM=1 python evals/run_evals.py --gate # offline eval report + quality gate
fde-kit doctor                                  # 0 errors; warnings list what you still have to fill
```

Windows (PowerShell):

```powershell
git clone https://github.com/Aswin1819/fde-kit.git; cd fde-kit
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -e .

fde-kit new "Acme AI" --dir ..\acme-ai-fde
cd ..\acme-ai-fde
pip install -e ".[dev]"
pytest
$env:FDE_FAKE_LLM=1; python evals/run_evals.py --gate
fde-kit doctor
```

Requires Python 3.11+. Run `fde-kit --help`, `fde-kit new --help` or `fde-kit doctor --help` for options
and examples. Exit codes: `0` success, `1` doctor found problems, `2` bad usage, `130` interrupted.

### Which LLM runs

| `LLM_PROVIDER` | Backend | Use it for |
|---|---|---|
| `claude_code` | your own Claude Code login (`claude -p`, one turn, no tools, at most 50 calls per run) | **your local testing only** (the local default when the CLI is installed) |
| `anthropic` | the Claude API with `ANTHROPIC_API_KEY` | CI and anything deployed |
| `fake` | a deterministic offline stand-in (`FDE_FAKE_LLM=1` forces it) | tests, offline evals |

Every eval report says in bold which backend produced its numbers.

## The worked example: Hugging Face Hub "Model Scout"

[`examples/hf-model-scout`](examples/hf-model-scout) was generated with fde-kit. It turns a plain-English
need ("flag urgent German support emails, commercial use, under 500M params") into a license-safe
shortlist of open models from the Hugging Face Hub API, and it found 8 friction points in that API.
The biggest: `language=` is silently ignored on model search, so a naive integration recommends models
in the wrong language and under licenses you cannot ship.

| Metric | Naive integration | Model Scout |
|---|---|---|
| Recommended models you cannot use commercially | 11.4% (24 cases) / 16.4% (12 cases) | **0.0%** in both |
| Recommended models tagged with the requested language | 27.3% / 31.4% | **60.0% / 70.0%** |
| Invented model ids | n/a | 0 |

On real Claude (12 cases, Claude Code subscription), the first run passed only 2 of 12 cases: the
requirements were perfect, but the shortlists held popular models that do a different job (sentiment
models for an "urgency" classifier). Fixing the causes (a candidate pool that was too small, no zero-shot
path for a team's own categories, a scoring bug, two wrong gold labels and an under-specified judge rubric)
took it to 11 of 12. Then latency: a profile showed half of each request was starting the `claude` CLI
twice, so a request now uses one CLI process (`session()`), Sonnet instead of Opus, and a shorter rationale.

| 12 real cases | first run | quality fixes | + latency fixes (now) |
|---|---|---|---|
| cases passing every scorer | 16.7% | 91.7% (83.3% with today's Opus judge) | **91.7%** (Opus judge) |
| usefulness, same Opus judge | - | 0.75 | **0.79** |
| median time per request | 37.5 s | 19.2 s | **13.4 s** (p95 14.8 s) |

The license and grounding guarantees are enforced in code and do not depend on the model. Full numbers: the example's
[deployment memo](examples/hf-model-scout/docs/DEPLOYMENT_MEMO.md).

## What `fde-kit new` generates

| Piece | What you get | Why it matters on day 1 |
|---|---|---|
| **Connector framework** | `RestConnector`: env-var auth, retries with full-jitter backoff, `Retry-After` / `X-RateLimit-*` / IETF `RateLimit` parsing, a client-side throttle, idempotency keys (writes without one are never replayed), cursor / Link / page / offset pagination with loop and cross-host guards, typed errors | Rate limits and flaky 5xx don't eat your weekend |
| **Recorded fixtures** | `FDE_FIXTURES=record` saves real responses (credentials and sensitive JSON keys stripped); `replay` serves them offline | Tests and evals run in CI without the customer's API or keys |
| **Eval harness** | JSONL datasets, rule scorers, LLM-as-judge with a schema, markdown/JSON reports with per-tag pass rates, a CI quality gate, promptfoo config | The memo quotes numbers, and CI catches regressions |
| **PII redaction** | emails, phones, cards (Luhn + issuer prefix), IBANs (mod-97), SSNs, IPs, API keys, JWTs, bearer tokens; tag / mask / hash modes | Prompts and logs don't leak customer data |
| **Logging and tracing** | JSON logs with trace ids and recursive PII redaction; spans with an in-memory sink; optional OpenTelemetry export | Debuggable in the customer's stack from the start |
| **LLM client** | Claude Code, the Claude API and a fake behind one call; redacted prompts; JSON with schema check and one retry; a per-run call budget | Real answers on day 1 without a key; the same code path in production |
| **Templates** | `CUSTOMER_BRIEF`, `DEPLOYMENT_MEMO`, `RUNBOOK`, `LOOM_SCRIPT`, `OUTREACH` (100 words max), `DECISIONS` | The packaging is half the work |
| **Tooling** | GitHub Actions (lint, tests, eval gate, report artifact), ruff config, `.gitignore`, `.gitattributes` | A green, lint-clean repo you can send |

## Repo map

| Path | What |
|---|---|
| `src/fde_kit/` | the CLI: `cli.py`, `scaffold.py`, `doctor.py` (standard library only) |
| `src/fde_kit/templates/customer/` | the template tree; it ships inside the package so `pip install` includes it |
| `tests/` | CLI tests; one scaffolds a repo and runs *its* tests and eval gate |
| `examples/hf-model-scout/` | the worked example |
| `docs/PLAYBOOK.md` | pick a target, find friction, build in 2-3 days, package, follow up |
| `docs/LEARNING.md` | reading order, design decisions, exercises |
| `docs/DECISIONS.md` | scored decisions (target API, templating, eval stack, LLM backends, latency, edge cases) |
| `docs/scenarios.md` | seven real-world scenarios run end to end (scaffold, real API, bad API, latency, hand-over...) |
| `docs/edge-cases.md` | 58 edge cases: expected, actual, fix and the regression test |
| `docs/guide/` | the learning guide (`fde-kit-guide.pdf`) and its reproducible build |
| `docs/images/` | the README demo (rendered from a real CLI run) and the banner, with the scripts that draw them |
| `docs/design/` | design tokens (slate, Inter, semantic colours, blue accent), fonts and a WCAG contrast check |

## Development

```bash
pip install -e ".[dev]"
pytest                    # kit tests (scaffolds and tests a generated repo too)
ruff check . && ruff format --check .
mypy
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are in [CHANGELOG.md](CHANGELOG.md). MIT licensed
([LICENSE](LICENSE)).
