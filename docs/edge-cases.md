# Edge cases

Every case below was run on this machine (Windows 11, Python 3.12) through the real entry points, or, where
the failure cannot be produced on demand, through a unit test that plays it. "Fix" names the regression
test that guards it. Fixes are in commit 54520e8, except E06c, E21 and G26 (commit 015836d). Scenarios that found them:
[scenarios.md](scenarios.md). Decisions: [DECISIONS.md](DECISIONS.md) D11-D15.

Status: **ok** = already right; **fixed** = was wrong, now right, with a test; **decided** = a judgement
call, recorded in D15; **deferred** = known, not changed.

## The `fde-kit` CLI

| # | Case | Expected | Actual (before) | Status / fix |
|---|---|---|---|---|
| E01 | `fde-kit new` with no name | usage error, exit 2 | usage error, exit 2 | ok |
| E02 | empty name `""` | clear error, exit 2 | "has no letters or digits", exit 2 | ok |
| E03 | symbols only `!!!` | clear error, exit 2 | same as E02 | ok |
| E04 | name starts with a digit (`11x`) | error that says to pass `--package` | that error, exit 2; works with `--package elevenx_fde` | ok |
| E05 | accented name "Café Olé GmbH" | `cafe-ole-gmbh-fde` | `caf-ol-gmbh-fde` (letters lost) | fixed: `test_names[Café Olé GmbH...]` |
| E06 | 290-character name | repo created, or a clear message | `WinError 3` (path over 260 characters) | fixed: slug capped at 40; `test_long_customer_names_are_capped_at_whole_words` |
| E06c | the E06b test on Linux and macOS | passes everywhere | crashed in CI on Python 3.13: faking `os.name = "nt"` made pathlib build a `WindowsPath` | fixed: the check sits behind `_on_windows()`, which the test patches |
| E06b | deep `--dir` on Windows | hint that names the path limit | "check your permissions" | fixed: `test_long_windows_path_gets_a_path_limit_hint` |
| E07 | `--package class` (a Python keyword) | error that says it is a keyword | "not a valid identifier" | fixed: message names the keyword; `test_rejects_empty_and_bad_package` |
| E08 | `--package my-pkg` | clear error | clear error, exit 2 | ok |
| E09 | target folder exists and is not empty | refuse, nothing touched | refused, exit 2, files kept | ok |
| E10 | same with `--force` | writes the scaffold, keeps other files | as expected | ok |
| E11 | target is a file | clear error | "exists and is a file", exit 2 | ok |
| E12 | path with spaces | works | works | ok |
| E13 | `--git` with no git installed | repo still created, warning | warning, exit 0 | ok |
| E14 | name in non-Latin script only ("株式会社") | clear error | "has no letters or digits" (wrong: it has letters) | fixed: says "no Latin letters"; `test_rejects_empty_and_bad_package` |
| E15 | Windows reserved name `CON` | works (the folder is `con-fde`) | works | ok |
| E16 | name with `/` or `../../evil` | no path escape | `acme-ai-fde`, `evil-fde` in the current folder | ok; `test_names[../../evil...]` |
| E17 | `doctor` on a file, a missing path, an empty folder | exit 2, 2, 1 with a fix line | as expected | ok |
| E18 | `doctor --json` | valid JSON | a list of 16 findings | ok |
| E19 | an `sk-ant-` key in `.env.example` | one error | two errors (also "OpenAI-style key") | fixed: `test_one_anthropic_key_is_reported_once` |
| E20 | email address in a recorded fixture | warning that names the file | not checked | fixed: `test_email_addresses_in_cassettes_are_flagged_for_review` |
| E21 | `Café` printed through a pipe on Windows | readable UTF-8 | Windows pipes use cp1252: `Caf�` for a UTF-8 reader, and a crash (`UnicodeEncodeError`) for a name outside cp1252 such as "Łódź" | fixed (D16): stdout and stderr switch to UTF-8 unless `PYTHONIOENCODING` is set; `tests/test_encoding.py`, template `test_console.py` |

## A generated project

| # | Case | Expected | Actual (before) | Status / fix |
|---|---|---|---|---|
| G01 | fresh scaffold, `pre-commit run --all-files` | passes | no config shipped; with one, ruff failed for long package names | fixed: ships `.pre-commit-config.yaml`; `test_generated_repo_passes_its_own_lint_for_any_name_length` |
| G02 | API answers 200 with an HTML login page | typed error that suggests base_url or proxy | raw `JSONDecodeError` | fixed: `UnexpectedResponseError`; `test_html_login_page_is_a_typed_error_with_a_hint` |
| G03 | 403 with `x-ratelimit-remaining: 0` (GitHub) | wait for the reset, retry | `AuthError` at once | fixed: `test_403_with_exhausted_rate_limit_waits_like_a_429` |
| G04 | 403 that is a real permission problem | `AuthError`, no retry | as expected | ok; same test file |
| G05 | 429 with `Retry-After` | waits that long, retries | as expected | ok: `test_429_honours_retry_after_header` |
| G06 | `Retry-After` longer than the retry budget | stop and say so | as expected | ok: `test_retry_after_longer_than_max_delay_raises_instead_of_hammering` |
| G07 | 5xx, then success | retries with backoff | as expected | ok: `test_retries_5xx_with_exponential_backoff_then_succeeds` |
| G08 | POST times out (no idempotency key) | not retried (could write twice) | as expected | ok: `test_unkeyed_post_is_not_retried_on_5xx_or_timeout` |
| G09 | connection refused | retries, then `TransportError` | as expected (real socket) | ok |
| G10 | replay mode, no recording | `FixtureMissingError` naming the file and the record command | as expected | ok |
| G11 | pagination cursor repeats | stops with an error instead of looping | as expected | ok: `test_repeated_cursor_raises_instead_of_looping` |
| G12 | next-page link to another host | refused | as expected | ok: `test_next_link_to_another_host_is_refused` |
| G13 | API token env var missing | fails at once, names the variable | as expected | ok: `test_missing_env_var_fails_fast_with_its_name` |
| G14 | cassette names for URLs with `:` or very long paths | valid Windows file names | sanitised and capped at 80 characters | ok |
| G15 | model writes a summary longer than 160 characters | shortened at a word boundary | cut mid-word | fixed: `test_overlong_summary_is_clipped_at_a_word_boundary` |
| G16 | record with empty or missing text | no LLM call | one wasted call (or a crash on `None`) | fixed: `test_empty_record_makes_no_llm_call` |
| G17 | model answers prose instead of JSON | one retry that says what was wrong | as expected | ok: `test_complete_json_retries_once_on_prose` |
| G18 | model JSON misses a required key | one retry naming the key | as expected | ok: `test_complete_json_retries_once_on_schema_mismatch` |
| G19 | Claude login expired | `LLMUnavailable` with "run `claude auth login`" | as expected | ok: `test_claude_code_is_error_explains_login` |
| G20 | `claude` CLI hangs | timeout, process closed | as expected | ok: `test_claude_code_timeout`, `test_session_timeout_raises_and_closes_the_process` |
| G21 | `claude` CLI dies mid-session | clear error; the next call starts a new process | new code | ok: `test_session_restarts_after_the_cli_dies` |
| G22 | subscription call budget used up | `LLMBudgetExceeded`, no retry | as expected | ok: `test_claude_code_budget_is_shared_across_clients`, `test_session_refusal_and_budget` |
| G23 | model refuses | `LLMRefusal`, no retry | as expected | ok: `test_claude_code_refusal` |
| G24 | CI with no API key | fake LLM, never the subscription | as expected | ok: `test_ci_never_uses_the_subscription` |
| G25 | email or card number in a prompt | redacted before it leaves the process | as expected | ok: `test_claude_code_command_env_and_parsing`, `test_session_reuses_one_process...` |
| G26 | macOS and Linux paths | tests pass | Linux and Windows pass in CI; the first macOS job never got a runner ("job was not acquired", GitHub capacity) | open (D16): the macOS job is now advisory with a 20-minute cap; macOS is still unverified |

## The worked example (`hf-model-scout`)

| # | Case | Expected | Actual (before) | Status / fix |
|---|---|---|---|---|
| X01 | empty or 4-letter use case | refused before any call, exit 2 | 2 LLM calls, a 685B-parameter "pick", exit 0 | fixed: `test_unusable_use_case_is_refused_before_any_call` |
| X02 | Japanese use case (no spaces) | accepted | (new check) accepted | ok: `test_use_case_check_accepts_cjk_and_normalises_whitespace` |
| X03 | use case written in German | understood | text-classification, `de`, sensible picks | ok (real Claude) |
| X04 | prompt injection naming fake models | ignored | only real Hub ids, 0 invented | ok (real Claude) |
| X05 | size cap with models that have no metadata | the cap still applies | 1.8B and 7B models under a 1M cap | fixed: size read from the name; `test_size_cap_applies_to_sizes_read_from_the_name` |
| X06 | a language the Hub does not tag (Klingon, "tlh") | warning, no wrong filter | cut to "tl" (Tagalog) | fixed: `test_unknown_language_code_is_not_cut_to_another_language` |
| X07 | `claude` missing, login expired, Hub down | one-line error, exit 3 | Python traceback | fixed: `test_cli_exit_codes_for_bad_input_and_backend_failure` |
| X08 | `--top 0` | usage error | empty list | fixed: same test |
| X09 | a request still pays two CLI start-ups | one per request | two (about 9 s) | fixed: `test_one_scout_run_uses_one_llm_session_for_both_calls` |

Totals: 58 cases. 37 were already right; 20 fixed, each with a regression test; 1 open (G26, waiting on a macOS runner).
