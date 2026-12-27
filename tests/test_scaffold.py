import re
import subprocess
import sys

import pytest

from fde_kit.cli import main
from fde_kit.scaffold import Names, ScaffoldError, scaffold

TOKEN = re.compile(r"__(CUSTOMER|SLUG|PACKAGE|CLASS|ENV_PREFIX|DATE|KIT_VERSION)__")


@pytest.mark.parametrize(
    "customer,slug,package,cls",
    [
        ("Acme AI", "acme-ai", "acme_ai_fde", "AcmeAI"),
        ("hugging face", "hugging-face", "hugging_face_fde", "HuggingFace"),
        ("  Weird--Name!! 2 ", "weird-name-2", "weird_name_2_fde", "WeirdName2"),
        ("11x", "11x", None, "C11x"),
        # scenario edge cases: accents fold to plain letters (they used to vanish: "caf-ol-gmbh")
        ("Café Olé GmbH", "cafe-ole-gmbh", "cafe_ole_gmbh_fde", "CafeOleGmbH"),
        ("Zürich Straßenbahn", "zurich-strassenbahn", "zurich_strassenbahn_fde", "ZurichStrassenbahn"),
        ("Øresund Æble Łódź", "oresund-aeble-lodz", "oresund_aeble_lodz_fde", "OresundAebleLodz"),
        ("Acme/AI", "acme-ai", "acme_ai_fde", "AcmeAI"),
        ("../../evil", "evil", "evil_fde", "Evil"),  # no path escape: the slug is letters only
    ],
)
def test_names(customer, slug, package, cls):
    if package is None:
        with pytest.raises(ScaffoldError):
            Names.from_customer(customer)
        assert Names.from_customer(customer, "elevenx").class_name == cls
        return
    n = Names.from_customer(customer)
    assert (n.slug, n.package, n.class_name) == (slug, package, cls)


def test_rejects_empty_and_bad_package():
    with pytest.raises(ScaffoldError):
        Names.from_customer("!!!")
    with pytest.raises(ScaffoldError):
        Names.from_customer("Acme", package="Bad-Name")
    with pytest.raises(ScaffoldError, match="keyword"):
        Names.from_customer("Acme", package="class")
    with pytest.raises(ScaffoldError, match="Latin letters"):
        Names.from_customer("株式会社")


def test_long_customer_names_are_capped_at_whole_words(tmp_path):
    # A 290-char name made a WinError 3 (path over 260 chars) instead of a repo.
    long = "Very Long Customer Name " * 12
    n = Names.from_customer(long)
    assert len(n.slug) <= 40 and n.slug == "very-long-customer-name-very-long"
    assert n.package == "very_long_customer_name_very_long_fde"
    assert Names.from_customer("x" * 80).slug == "x" * 40  # one huge word is cut, not dropped
    names, files = scaffold(long, tmp_path / f"{n.slug}-fde")
    assert files and names.customer == long.strip()  # the full name stays in the docs


def test_scaffold_renders_everything(tmp_path):
    dest = tmp_path / "acme"
    _names, written = scaffold("Acme AI", dest)
    rel = {p.relative_to(dest).as_posix() for p in written}
    for expected in [
        "fde.toml",
        ".gitignore",
        ".env.example",
        ".github/workflows/ci.yml",
        "src/acme_ai_fde/connectors/base.py",
        "src/acme_ai_fde/pii.py",
        "src/acme_ai_fde/evals/harness.py",
        "evals/run_evals.py",
        "docs/DEPLOYMENT_MEMO.md",
        "docs/OUTREACH.md",
        "tests/test_connector.py",
    ]:
        assert expected in rel, expected
    for p in written:
        assert not TOKEN.search(p.as_posix()), p
        assert not TOKEN.search(p.read_text(encoding="utf-8")), p
    assert "class AcmeAIConnector(RestConnector)" in (dest / "src/acme_ai_fde/connectors/customer.py").read_text()
    assert "ACME_AI_API_TOKEN" in (dest / ".env.example").read_text()
    assert not any("__pycache__" in p.as_posix() for p in written)


def test_refuses_non_empty_dir_unless_forced(tmp_path):
    (tmp_path / "x.txt").write_text("keep")
    with pytest.raises(ScaffoldError):
        scaffold("Acme", tmp_path)
    scaffold("Acme", tmp_path, force=True)
    assert (tmp_path / "x.txt").read_text() == "keep"


def test_cli_new_and_exit_codes(tmp_path, capsys):
    assert main(["new", "Acme AI", "--dir", str(tmp_path / "a")]) == 0
    assert "AcmeAIConnector" in capsys.readouterr().out
    assert main(["new", "Acme AI", "--dir", str(tmp_path / "a")]) == 2  # exists


def test_generated_repo_tests_and_evals_pass(tmp_path):
    """The acceptance test: a fresh scaffold passes its own test suite and eval gate offline."""
    dest = tmp_path / "gen"
    scaffold("Gen Co", dest)
    env_cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    r = subprocess.run(env_cmd, cwd=dest, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
    assert " passed" in r.stdout
    r = subprocess.run(
        [sys.executable, "evals/run_evals.py", "--gate"],
        cwd=dest,
        capture_output=True,
        text=True,
        timeout=300,
        env={**__import__("os").environ, "FDE_FAKE_LLM": "1"},
    )
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert "quality gate passed" in r.stdout


def test_template_has_no_raw_dotfiles():
    """Wheels drop dotfiles from package data; template dotfiles must be named dot-<name>."""
    from fde_kit.scaffold import template_root

    assert [p for p in template_root().rglob(".*") if p.is_file() and "__pycache__" not in p.parts] == []


def test_cli_exit_codes_and_hints(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.chdir(tmp_path)
    assert main(["new", "Acme AI"]) == 0
    out = capsys.readouterr().out
    assert "created" in out
    assert "fde-kit doctor" in out and "FDE_FAKE_LLM=1" in out

    assert main(["new", "Acme AI"]) == 2  # folder exists
    err = capsys.readouterr().err
    assert "error:" in err and "hint:" in err and "--force" in err

    assert main(["new", "!!!"]) == 2
    assert "hint:" in capsys.readouterr().err

    assert main(["doctor", "does-not-exist"]) == 2
    assert "not a folder" in capsys.readouterr().err

    assert main(["doctor", "acme-ai-fde"]) == 0
    assert "\033[" not in capsys.readouterr().out  # NO_COLOR respected
    assert main(["doctor", "acme-ai-fde", "--strict"]) == 1


def test_help_has_examples(capsys):
    for cmd in (["new", "--help"], ["doctor", "--help"]):
        with pytest.raises(SystemExit) as exc:
            main(cmd)
        assert exc.value.code == 0
        assert "examples:" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ['Acme "Labs"', 'Acme """ x', "Back\\slash", "Tab\there"])
def test_names_that_would_break_toml_or_python_are_rejected(bad):
    with pytest.raises(ScaffoldError) as exc:
        Names.from_customer(bad)
    assert exc.value.hint


def test_env_prefix_never_starts_with_a_digit():
    assert Names.from_customer("11x", "elevenx_fde").env_prefix == "C_11X"
    assert Names.from_customer("Acme AI").env_prefix == "ACME_AI"


def test_failed_render_leaves_no_half_written_repo(tmp_path, monkeypatch):
    import fde_kit.scaffold as sc

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(sc, "_render_tree", boom)
    with pytest.raises(OSError):
        scaffold("Acme AI", tmp_path / "acme")
    assert not (tmp_path / "acme").exists()
    assert list(tmp_path.iterdir()) == []  # staging folder cleaned up too


def test_python_dash_m_works():
    out = subprocess.run([sys.executable, "-m", "fde_kit", "version"], capture_output=True, text=True, check=True)
    assert out.stdout.startswith("fde-kit ")


def test_long_windows_path_gets_a_path_limit_hint(tmp_path, capsys, monkeypatch):
    import fde_kit.cli as cli

    def too_long(*a, **k):
        raise FileNotFoundError(3, "The system cannot find the path specified")

    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli, "scaffold", too_long)
    monkeypatch.setattr(cli, "_on_windows", lambda: True)
    deep = tmp_path / ("d" * 200)
    assert main(["new", "Acme", "--dir", str(deep)]) == 2
    assert "260 characters" in capsys.readouterr().err
    assert main(["new", "Acme", "--dir", str(tmp_path / "short")]) == 2
    assert "permissions" in capsys.readouterr().err


@pytest.mark.parametrize(
    "customer", ["Ax", "Very Long Customer Name " * 12, "Café Olé Logistics & Freight Services Ltd"]
)
def test_generated_repo_passes_its_own_lint_for_any_name_length(tmp_path, customer):
    # Scenario: a fresh "Contoso Clinics" scaffold failed its own pre-commit ruff hook (an import line grew
    # past 120 chars once the package name was substituted).
    ruff = pytest.importorskip("ruff")
    del ruff
    dest = tmp_path / "repo"
    scaffold(customer, dest)
    for args in (["check", "--no-cache", "."], ["format", "--no-cache", "--check", "."]):
        r = subprocess.run([sys.executable, "-m", "ruff", *args], cwd=dest, capture_output=True, text=True)
        assert r.returncode == 0, f"ruff {args[0]} on {customer!r}:\n{r.stdout[-1500:]}{r.stderr[-500:]}"
