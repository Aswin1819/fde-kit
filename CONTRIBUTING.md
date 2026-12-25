# Contributing to fde-kit

Thanks for helping. fde-kit is small on purpose: a stdlib-only CLI plus one
template tree. Keep it that way.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
mypy
```

CI runs the same checks, plus ruff on a freshly generated repo and on the example.

`tests/test_scaffold.py::test_generated_repo_tests_and_evals_pass` scaffolds a
repo and runs *its* test suite and eval gate. If you change anything under
`src/fde_kit/templates/customer/`, that test is the one that matters.

## How the template works

- Files under `templates/customer/` are copied verbatim with tokens replaced:
  `__CUSTOMER__`, `__SLUG__`, `__PACKAGE__`, `__CLASS__`, `__ENV_PREFIX__`,
  `__DATE__`, `__KIT_VERSION__`. No Jinja, so templates stay greppable.
- Path segments starting with `dot-` become dotfiles (`dot-github` -> `.github`).
- Anything a user must fill in is marked `TODO(fde)`; `fde-kit doctor` counts them.

## Pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `chore:` ...).
- One change per PR, with a test. Template changes need a test in the template's
  own `tests/` (it runs in CI through the acceptance test above).
- Add a line to `CHANGELOG.md` under "Unreleased".
- No new runtime dependencies for the CLI. Generated repos may depend on `httpx`
  and (optionally) `anthropic`; anything else needs a note in `docs/DECISIONS.md`.
- Never commit real API responses containing personal data as fixtures. Recording scrubs sensitive
  JSON keys, but read new cassettes before committing them.
- Run ruff on template files with `--no-cache` (a `.ruff_cache` inside the template would ship in the wheel;
  the scaffolder skips it, but keep the tree clean).

## Adding a `doctor` check

Write a `check_*` function in `src/fde_kit/doctor.py` returning `Finding`s,
register it in `run_doctor`, and add a failing-then-passing test in
`tests/test_doctor.py`. Use `error` only for "not shippable", `warn` for "not finished".
