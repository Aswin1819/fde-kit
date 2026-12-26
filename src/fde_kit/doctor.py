"""`fde-kit doctor`: check a generated customer repo for missing pieces.

Each check returns zero or more Findings. ``error`` means the repo is not
shippable (missing module, broken dataset, outreach over 100 words, a leaked
key). ``warn`` means it works but isn't finished (unfilled TODO(fde) markers,
no recorded fixtures, no eval report yet). ``--strict`` treats warnings as
errors, which is what you want right before sending the memo.
"""

from __future__ import annotations

import ast
import json
import re
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path

from ._term import style

TODO_MARKER = "TODO(fde)"
OUTREACH_START = "<!-- message:start -->"
OUTREACH_END = "<!-- message:end -->"
OUTREACH_MAX_WORDS = 100
MIN_EVAL_CASES = 10
MEMO_SECTIONS = [
    "Customer scenario",
    "Integration friction",
    "Fixes",
    "Metrics",
    "week 1",
]
_SECRET_PATTERNS = [
    ("Anthropic API key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("OpenAI-style key", re.compile(r"\bsk-(?!ant-)(?:proj-|svcacct-)?[A-Za-z0-9_\-]{32,}")),  # not sk-ant-
    ("Stripe key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{16,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("Private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
]
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
#: Addresses that are not personal data: documentation domains and no-reply senders.
_PLACEHOLDER_EMAIL = re.compile(r"@(?:[\w.-]+\.)?(?:example\.(?:com|org|net)|test|invalid|localhost)$|noreply", re.I)
_SCAN_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "build", "dist"}
_SCAN_SUFFIXES = {".py", ".md", ".toml", ".yaml", ".yml", ".json", ".jsonl", ".txt", ".cfg", ".ini", ".env", ""}


@dataclass
class Finding:
    check: str
    level: str  # "ok" | "warn" | "error"
    message: str
    fix: str = ""


def _read(path: Path) -> str:
    """Read text without crashing on a stray non-UTF-8 file."""
    return path.read_text(encoding="utf-8", errors="replace")


def _required_files(package: str) -> list[tuple[str, str]]:
    p = f"src/{package}"
    return [
        ("fde.toml", "manifest"),
        ("README.md", "docs"),
        ("pyproject.toml", "packaging"),
        (".env.example", "config"),
        (".github/workflows/ci.yml", "ci"),
        (f"{p}/connectors/base.py", "connector framework"),
        (f"{p}/connectors/auth.py", "connector framework"),
        (f"{p}/connectors/pagination.py", "connector framework"),
        (f"{p}/connectors/ratelimit.py", "connector framework"),
        (f"{p}/connectors/fixtures.py", "recorded-fixture testing"),
        (f"{p}/pii.py", "PII redaction"),
        (f"{p}/observability.py", "logging/tracing"),
        (f"{p}/llm.py", "LLM client"),
        (f"{p}/evals/harness.py", "eval harness"),
        (f"{p}/evals/scorers.py", "eval scorers"),
        ("evals/run_evals.py", "eval entrypoint"),
        ("evals/thresholds.json", "eval quality gate"),
        ("tests/test_pii.py", "PII tests"),
        ("docs/CUSTOMER_BRIEF.md", "template"),
        ("docs/DEPLOYMENT_MEMO.md", "template"),
        ("docs/RUNBOOK.md", "template"),
        ("docs/LOOM_SCRIPT.md", "template"),
        ("docs/OUTREACH.md", "template"),
    ]


def load_manifest(root: Path) -> tuple[dict | None, list[Finding]]:
    path = root / "fde.toml"
    if not path.exists():
        return None, [
            Finding(
                "manifest",
                "error",
                "fde.toml not found: this does not look like an fde-kit repo.",
                "Run `fde-kit new <customer>` or point doctor at the generated folder.",
            )
        ]
    try:
        data = tomllib.loads(_read(path)).get("fde", {})
    except tomllib.TOMLDecodeError as exc:
        return None, [Finding("manifest", "error", f"fde.toml is not valid TOML: {exc}")]
    if not data.get("package"):
        return None, [Finding("manifest", "error", "fde.toml has no [fde].package entry.")]
    return data, [Finding("manifest", "ok", f"fde.toml found (customer: {data.get('customer', '?')}).")]


def check_required_files(root: Path, package: str) -> list[Finding]:
    missing = [(f, why) for f, why in _required_files(package) if not (root / f).exists()]
    if not missing:
        return [Finding("files", "ok", "All required files present.")]
    return [
        Finding("files", "error", f"Missing {f} ({why}).", "Restore it from a fresh `fde-kit new` scaffold.")
        for f, why in missing
    ]


def check_connectors(root: Path, package: str) -> list[Finding]:
    folder = root / "src" / package / "connectors"
    if not folder.is_dir():
        return []  # already reported as missing files
    subclasses: list[str] = []
    for py in folder.glob("*.py"):
        if py.name in {"base.py", "__init__.py"}:
            continue
        try:
            tree = ast.parse(_read(py))
        except SyntaxError as exc:
            return [Finding("connectors", "error", f"{py.name} does not parse: {exc}")]
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")
                    if name == "RestConnector":
                        subclasses.append(f"{py.stem}.{node.name}")
    if not subclasses:
        return [
            Finding(
                "connectors",
                "error",
                "No RestConnector subclass found in connectors/.",
                "Add a class like `class AcmeConnector(RestConnector)` for the customer's API.",
            )
        ]
    return [Finding("connectors", "ok", f"Connectors: {', '.join(sorted(subclasses))}.")]


def check_fixtures(root: Path) -> list[Finding]:
    cassettes = list((root / "tests" / "fixtures").rglob("*.json")) if (root / "tests" / "fixtures").exists() else []
    if not cassettes:
        return [
            Finding(
                "fixtures",
                "warn",
                "No recorded fixtures under tests/fixtures/.",
                "Record real responses once: `FDE_FIXTURES=record pytest -m live`.",
            )
        ]
    bad = []
    for c in cassettes:
        try:
            json.loads(c.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            bad.append(c.name)
    if bad:
        return [Finding("fixtures", "error", f"Unreadable fixture files: {', '.join(bad[:5])}.")]
    findings = [Finding("fixtures", "ok", f"{len(cassettes)} recorded fixture file(s).")]
    # The recorder scrubs credentials and sensitive keys, not free text: an email inside a
    # ticket body is committed as-is. Flag it so a person decides before the repo is shared.
    with_emails = []
    for c in cassettes:
        found = {m.lower() for m in _EMAIL.findall(_read(c)) if not _PLACEHOLDER_EMAIL.search(m)}
        if found:
            with_emails.append(f"{c.name} ({len(found)})")
    if with_emails:
        findings.append(
            Finding(
                "fixtures",
                "warn",
                f"Email addresses in recorded fixtures: {', '.join(with_emails[:5])}.",
                "Check they are not customer personal data; replace them (e.g. ana@example.com) before sharing.",
            )
        )
    return findings


def check_eval_datasets(root: Path) -> list[Finding]:
    folder = root / "evals" / "datasets"
    files = sorted(folder.glob("*.jsonl")) if folder.exists() else []
    if not files:
        return [Finding("evals", "error", "No eval datasets (evals/datasets/*.jsonl).")]
    findings: list[Finding] = []
    for f in files:
        ids: set[str | int] = set()
        count = 0
        for lineno, line in enumerate(_read(f).splitlines(), start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                findings.append(Finding("evals", "error", f"{f.name}:{lineno} is not valid JSON ({exc.msg})."))
                break
            if not isinstance(row, dict) or "id" not in row or "input" not in row:
                findings.append(Finding("evals", "error", f"{f.name}:{lineno} needs at least `id` and `input`."))
                break
            if not isinstance(row["id"], (str, int)):
                findings.append(Finding("evals", "error", f"{f.name}:{lineno} `id` must be a string or number."))
                break
            if row["id"] in ids:
                findings.append(Finding("evals", "error", f"{f.name}:{lineno} duplicate id {row['id']!r}."))
                break
            ids.add(row["id"])
            count += 1
        else:
            if count < MIN_EVAL_CASES:
                findings.append(
                    Finding(
                        "evals",
                        "warn",
                        f"{f.name} has {count} cases (< {MIN_EVAL_CASES}).",
                        "Add cases from real customer data and known failure modes.",
                    )
                )
            else:
                findings.append(Finding("evals", "ok", f"{f.name}: {count} cases."))
    thresholds = root / "evals" / "thresholds.json"
    if thresholds.exists():
        try:
            json.loads(thresholds.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            findings.append(Finding("evals", "error", "evals/thresholds.json is not valid JSON."))
    reports = list((root / "evals" / "reports").glob("*.md")) if (root / "evals" / "reports").exists() else []
    if not reports:
        findings.append(
            Finding(
                "evals",
                "warn",
                "No eval report in evals/reports/ yet.",
                "Run `FDE_FAKE_LLM=1 python evals/run_evals.py` (offline), then commit the report your memo quotes.",
            )
        )
    return findings


def check_ci_gate(root: Path) -> list[Finding]:
    wf = root / ".github" / "workflows" / "ci.yml"
    if not wf.exists():
        return []
    text = _read(wf)
    if "run_evals.py" in text and "--gate" in text:
        return [Finding("ci", "ok", "CI runs tests and the eval quality gate.")]
    return [
        Finding(
            "ci",
            "error",
            "CI workflow does not run `evals/run_evals.py --gate`.",
            "Add a step: `python evals/run_evals.py --gate`.",
        )
    ]


def check_todos(root: Path) -> list[Finding]:
    findings = []
    for doc in sorted((root / "docs").glob("*.md")) if (root / "docs").exists() else []:
        n = _read(doc).count(TODO_MARKER)
        if n:
            findings.append(Finding("docs", "warn", f"docs/{doc.name}: {n} unfilled {TODO_MARKER} marker(s)."))
    return findings or [Finding("docs", "ok", "No unfilled TODO(fde) markers in docs/.")]


def outreach_word_count(text: str) -> int | None:
    if OUTREACH_START not in text or OUTREACH_END not in text:
        return None
    body = text.split(OUTREACH_START, 1)[1].split(OUTREACH_END, 1)[0]
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S)
    return len(re.findall(r"\S+", body))


def check_outreach(root: Path) -> list[Finding]:
    path = root / "docs" / "OUTREACH.md"
    if not path.exists():
        return []
    count = outreach_word_count(_read(path))
    if count is None:
        return [
            Finding(
                "outreach",
                "error",
                "docs/OUTREACH.md has no message markers.",
                f"Wrap the message in {OUTREACH_START} ... {OUTREACH_END}.",
            )
        ]
    if count > OUTREACH_MAX_WORDS:
        return [
            Finding(
                "outreach",
                "error",
                f"Outreach message is {count} words (max {OUTREACH_MAX_WORDS}).",
                "Cut the hook or the problem line; keep the metric and the friction point.",
            )
        ]
    return [Finding("outreach", "ok", f"Outreach message is {count} words.")]


def check_memo(root: Path) -> list[Finding]:
    path = root / "docs" / "DEPLOYMENT_MEMO.md"
    if not path.exists():
        return []
    text = _read(path).lower()
    missing = [s for s in MEMO_SECTIONS if s.lower() not in text]
    if missing:
        return [Finding("memo", "error", f"DEPLOYMENT_MEMO.md is missing sections: {', '.join(missing)}.")]
    return [Finding("memo", "ok", "Deployment memo has all required sections.")]


def _scannable(path: Path) -> bool:
    # ".env.example" has the suffix ".example": match env files by name, not suffix.
    return path.name.startswith(".env") or path.suffix in _SCAN_SUFFIXES


def _gitignore_ignores_env(gitignore: Path) -> bool:
    """True if a .gitignore line ignores ``.env`` itself (``!.env.example`` does not count)."""
    if not gitignore.exists():
        return False
    for raw in _read(gitignore).splitlines():
        line = raw.strip()
        if line in {".env", "/.env", ".env*", ".env.*", "*.env", "**/.env"}:
            return True
    return False


def check_secrets(root: Path) -> list[Finding]:
    findings = []
    for path in root.rglob("*"):
        if any(part in _SCAN_SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if not path.is_file() or not _scannable(path) or path.stat().st_size > 2_000_000:
            continue
        if path.name == ".env":
            continue  # local secrets file is expected; gitignore check below covers it
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pattern in _SECRET_PATTERNS:
            if pattern.search(text):
                findings.append(
                    Finding(
                        "secrets",
                        "error",
                        f"Possible {label} in {path.relative_to(root).as_posix()}.",
                        "Remove it, rotate the key, and load it from the environment.",
                    )
                )
    if (root / ".env").exists() and not _gitignore_ignores_env(root / ".gitignore"):
        findings.append(Finding("secrets", "error", ".env exists but is not in .gitignore."))
    return findings or [Finding("secrets", "ok", "No secrets found in tracked-looking files.")]


def run_doctor(root: Path) -> list[Finding]:
    root = Path(root).resolve()
    manifest, findings = load_manifest(root)
    if manifest is None:
        return findings
    package = manifest["package"]
    for check in (
        lambda: check_required_files(root, package),
        lambda: check_connectors(root, package),
        lambda: check_fixtures(root),
        lambda: check_eval_datasets(root),
        lambda: check_ci_gate(root),
        lambda: check_memo(root),
        lambda: check_outreach(root),
        lambda: check_todos(root),
        lambda: check_secrets(root),
    ):
        findings.extend(check())
    return findings


def exit_code(findings: list[Finding], strict: bool = False) -> int:
    levels = {f.level for f in findings}
    if "error" in levels or (strict and "warn" in levels):
        return 1
    return 0


def format_findings(findings: list[Finding], *, color: bool = False) -> str:
    """Human-readable report. ``color`` adds ANSI styling (the CLI decides)."""
    icon = {"ok": ("ok", "green"), "warn": ("warn", "yellow"), "error": ("FAIL", "red")}
    lines = []
    for f in findings:
        label, colour = icon.get(f.level, ("??", "dim"))
        tag = style(f"[{label:^4}]", "bold", colour, enabled=color)
        lines.append(f"{tag} {f.check:<11} {f.message}")
        if f.fix and f.level != "ok":
            lines.append(f"{'':19}{style('fix:', 'cyan', enabled=color)} {f.fix}")
    errors = sum(f.level == "error" for f in findings)
    warns = sum(f.level == "warn" for f in findings)
    summary = f"{errors} error(s), {warns} warning(s)."
    summary_colour = "red" if errors else ("yellow" if warns else "green")
    lines.append("")
    lines.append(style(summary, "bold", summary_colour, enabled=color))
    return "\n".join(lines)


def findings_json(findings: list[Finding]) -> str:
    return json.dumps([asdict(f) for f in findings], indent=2)
