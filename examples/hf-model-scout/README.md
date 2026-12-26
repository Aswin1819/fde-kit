# Model Scout: license-safe open-model shortlists from the Hugging Face Hub API

The fde-kit worked example. Scaffolded with `fde-kit new "Hugging Face Hub"`, then built out
in the 2-3 day shape the [PLAYBOOK](../../docs/PLAYBOOK.md) describes.

```
$ python -m hf_model_scout "We sell a helpdesk SaaS and want to auto-triage incoming German support tickets by urgency."
## 1. lxyuan/distilbert-base-multilingual-cased-sentiments-student
apache-2.0 (permissive) | 968,673 downloads | 317 likes | 0.135B params | updated 2025-03-03
...
Considered 40 models, excluded: language_mismatch=2, license_unknown=6. Hub calls: 2. LLM: fake.
```

**Read first:** [docs/DEPLOYMENT_MEMO.md](docs/DEPLOYMENT_MEMO.md) (the one-pager), then
[evals/reports/baseline.md](evals/reports/baseline.md) and [evals/reports/latest.md](evals/reports/latest.md).

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                               # 109 tests, offline (recorded Hub fixtures + fake LLM)
FDE_FAKE_LLM=1 python evals/run_evals.py --gate   # 24-case eval + naive baseline -> evals/reports/
python -m hf_model_scout "Transcribe Spanish sales calls, commercial, under 1B parameters"
```

No Hugging Face account needed (`HF_TOKEN` optional).

## Which LLM runs

`LLM_PROVIDER` picks the backend, and every report says which one ran.

| `LLM_PROVIDER` | What it uses | When |
|---|---|---|
| `claude_code` | your own Claude Code login (your Claude subscription), via `claude -p`; model `sonnet`, judge `opus` | **local testing by the developer only** |
| `anthropic` | the Claude API (`claude-sonnet-5-6`) with `ANTHROPIC_API_KEY`, or after `ant auth login` (ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart) | CI with a secret, and any deployed use |
| `fake` | a deterministic offline stand-in | tests, offline evals |

Unset, it picks `claude_code` locally when the `claude` CLI is installed, then `anthropic` if a key is set,
then `fake`. CI never uses a subscription. A real eval on your subscription is small on purpose:
12 cases spread over the dataset, about 36 calls, never more than 50 (`FDE_MAX_LLM_CALLS`).

```bash
claude auth login                                    # once
LLM_PROVIDER=claude_code python evals/run_evals.py   # -> evals/reports/claude_code/latest.md
```

Anyone deploying this for users needs `LLM_PROVIDER=anthropic` and an API key, not a personal subscription.

## How it works

```
use case --Claude--> requirements --Hub API--> candidates --code--> license/size/language filters + rank --Claude--> rationale
```

| File | Role |
|---|---|
| `src/hf_model_scout/connectors/hub.py` | Hub connector; docstring lists friction points F1-F8 and each workaround |
| `src/hf_model_scout/licenses.py` | deterministic license policy |
| `src/hf_model_scout/scout.py` | the pipeline (requirements, candidates, filter/rank, rationale, markdown) |
| `src/hf_model_scout/fake.py` | heuristic offline stand-in for Claude (intentionally imperfect) |
| `evals/run_evals.py` | scorers, judge, naive baseline, gate |
| `tests/test_hub_connector.py` | one test per friction point |
| `connectors/{base,auth,pagination,ratelimit,fixtures}.py`, `pii.py`, `observability.py`, `llm.py`, `evals/` | unchanged fde-kit framework |
