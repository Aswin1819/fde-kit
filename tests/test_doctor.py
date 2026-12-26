import json

import pytest

from fde_kit.cli import main
from fde_kit.doctor import exit_code, outreach_word_count, run_doctor
from fde_kit.scaffold import scaffold


@pytest.fixture
def repo(tmp_path):
    scaffold("Acme AI", tmp_path / "r")
    return tmp_path / "r"


def levels(findings, check):
    return [f.level for f in findings if f.check == check]


def test_fresh_scaffold_has_no_errors_only_todo_warnings(repo):
    findings = run_doctor(repo)
    assert exit_code(findings) == 0
    assert "warn" in levels(findings, "docs")
    assert "warn" in levels(findings, "fixtures")
    assert exit_code(findings, strict=True) == 1


def test_not_a_repo(tmp_path):
    findings = run_doctor(tmp_path)
    assert findings[0].level == "error" and "fde.toml" in findings[0].message


def test_missing_module_is_an_error(repo):
    (repo / "src/acme_ai_fde/pii.py").unlink()
    findings = run_doctor(repo)
    assert any(f.level == "error" and "pii.py" in f.message for f in findings)


def test_long_outreach_is_an_error(repo):
    path = repo / "docs/OUTREACH.md"
    text = path.read_text()
    path.write_text(text.replace("Worth 15 minutes this week?", "word " * 120))
    assert "error" in levels(run_doctor(repo), "outreach")


def test_outreach_word_count_ignores_comments():
    assert outreach_word_count("x <!-- message:start --> a b <!-- note --> c <!-- message:end --> y") == 3
    assert outreach_word_count("no markers") is None


def test_broken_dataset_and_missing_gate(repo):
    (repo / "evals/datasets/smoke.jsonl").write_text('{"id": "a", "input": {}}\n{not json}\n')
    ci = repo / ".github/workflows/ci.yml"
    ci.write_text(ci.read_text().replace("--gate", ""))
    findings = run_doctor(repo)
    assert "error" in levels(findings, "evals")
    assert "error" in levels(findings, "ci")


def test_connector_subclass_required(repo):
    (repo / "src/acme_ai_fde/connectors/customer.py").write_text("x = 1\n")
    assert "error" in levels(run_doctor(repo), "connectors")


def test_secret_detection(repo):
    (repo / "notes.md").write_text("key: sk-ant-" + "a" * 30)
    assert "error" in levels(run_doctor(repo), "secrets")


def test_filled_repo_passes_strict(repo):
    for doc in (repo / "docs").glob("*.md"):
        doc.write_text(doc.read_text().replace("TODO(fde)", "done"))
    (repo / "tests/fixtures/cassettes/GET_api_x_000000000000.json").write_text('{"response": {"status": 200}}')
    rows = [json.dumps({"id": f"c{i}", "input": {}}) for i in range(12)]
    (repo / "evals/datasets/smoke.jsonl").write_text("\n".join(rows) + "\n")
    (repo / "evals/reports/latest.md").write_text("# report\n")
    findings = run_doctor(repo)
    assert exit_code(findings, strict=True) == 0, [f for f in findings if f.level != "ok"]


def test_cli_doctor_json(repo, capsys):
    code = main(["doctor", str(repo), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and any(d["check"] == "files" for d in data)


def test_secret_scan_covers_env_example_and_new_key_formats(tmp_path):
    from fde_kit.doctor import check_secrets

    (tmp_path / ".env.example").write_text("OPENAI_API_KEY=sk-proj-" + "a1B2" * 10 + "\n", encoding="utf-8")
    assert any(f.level == "error" for f in check_secrets(tmp_path))


def test_negated_gitignore_line_does_not_count_as_ignoring_env(tmp_path):
    from fde_kit.doctor import check_secrets

    (tmp_path / ".env").write_text("X=1\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("!.env.example\n", encoding="utf-8")
    assert any("not in .gitignore" in f.message for f in check_secrets(tmp_path))
    (tmp_path / ".gitignore").write_text(".env\n!.env.example\n", encoding="utf-8")
    assert not any(f.level == "error" for f in check_secrets(tmp_path))


def test_unhashable_dataset_id_is_a_finding_not_a_crash(tmp_path):
    from fde_kit.doctor import check_eval_datasets

    d = tmp_path / "evals" / "datasets"
    d.mkdir(parents=True)
    (d / "x.jsonl").write_text('{"id": ["a"], "input": "hi"}\n', encoding="utf-8")
    assert any("must be a string" in f.message for f in check_eval_datasets(tmp_path))


def test_email_addresses_in_cassettes_are_flagged_for_review(repo):
    # Scenario: a recorded ticket body carried a customer's email. The recorder scrubs keys, not free text.
    cassettes = repo / "tests/fixtures/cassettes"
    body = {"text": '[{"body": "Call me back, jane.doe@contoso-mail.com", "bot": "builds@noreply.github.com"}]'}
    (cassettes / "GET_api_tickets_1.json").write_text(json.dumps({"response": body}), encoding="utf-8")
    (cassettes / "GET_api_users_2.json").write_text('{"email": "ana@example.com", "x": "a@b.test"}', encoding="utf-8")
    findings = [f for f in run_doctor(repo) if f.check == "fixtures"]
    warns = [f for f in findings if f.level == "warn"]
    assert len(warns) == 1 and "GET_api_tickets_1.json (1)" in warns[0].message
    assert "GET_api_users_2" not in warns[0].message  # placeholder domains are fine
    assert "ok" in [f.level for f in findings]


def test_one_anthropic_key_is_reported_once(repo):
    # Hand-over scenario: an sk-ant- key was also reported as an "OpenAI-style key" (two errors, one secret).
    (repo / ".env.example").write_text("ANTHROPIC_API_KEY=sk-ant-api03-" + "A" * 40 + "\n", encoding="utf-8")
    secrets = [f for f in run_doctor(repo) if f.check == "secrets" and f.level == "error"]
    assert len(secrets) == 1 and "Anthropic" in secrets[0].message
    (repo / ".env.example").write_text("OPENAI_API_KEY=sk-proj-" + "b" * 40 + "\n", encoding="utf-8")
    assert any("OpenAI" in f.message for f in run_doctor(repo) if f.check == "secrets")
