"""fde-kit: scaffold and check a customer-deployment repo for a 2-3 day integration.

Exit codes:
  0  success (doctor: no errors; with --strict, no warnings either)
  1  doctor found problems
  2  usage error or the scaffold could not be written
  130  interrupted (Ctrl-C)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import __version__
from ._term import error, style, use_color, utf8_stdio, warning
from .doctor import exit_code, findings_json, format_findings, run_doctor
from .scaffold import Names, ScaffoldError, scaffold

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130

_NEW_EPILOG = """\
examples:
  fde-kit new "Acme AI"                     # writes ./acme-ai-fde
  fde-kit new "Acme AI" --dir work/acme --git
  fde-kit new "11x" --package elevenx_fde   # names that start with a digit need --package
"""

_DOCTOR_EPILOG = """\
examples:
  fde-kit doctor                  # check the repo in the current folder
  fde-kit doctor acme-ai-fde      # check another folder
  fde-kit doctor --strict         # warnings fail too: run this before you send the memo
  fde-kit doctor --json | jq .    # machine-readable

exit codes: 0 no errors, 1 errors (or warnings with --strict), 2 bad usage.
"""

_MAIN_EPILOG = """\
quickstart:
  fde-kit new "Acme AI"
  cd acme-ai-fde
  fde-kit doctor

Run `fde-kit <command> --help` for each command's options and examples.
"""


#: Longest destination folder that leaves room for the deepest template file under MAX_PATH.
WINDOWS_SAFE_DIR = 160


def _on_windows() -> bool:
    """A function, so tests can fake Windows without patching ``os.name`` (pathlib reads it)."""
    return os.name == "nt"


def _venv_commands() -> tuple[str, str]:
    if os.name == "nt":
        return ("python -m venv .venv", r".venv\Scripts\python -m pip install -e .[dev]")
    return ("python -m venv .venv", ".venv/bin/python -m pip install -e '.[dev]'")


def _cmd_new(args: argparse.Namespace) -> int:
    dest = Path(args.dir or ".")
    try:
        names = Names.from_customer(args.customer, args.package)
        dest = Path(args.dir) if args.dir else Path.cwd() / f"{names.slug}-fde"
        names, written = scaffold(args.customer, dest, package=args.package, force=args.force)
    except ScaffoldError as exc:
        error(str(exc), exc.hint)
        return EXIT_USAGE
    except OSError as exc:
        hint = "Check the folder path and your permissions."
        if _on_windows() and len(os.path.abspath(dest)) > WINDOWS_SAFE_DIR:
            hint = (
                "Windows paths stop at 260 characters and the repo nests up to ~90 deep: "
                "use a shorter --dir, or turn on long paths in Windows."
            )
        error(f"could not write the repo: {exc}", hint)
        return EXIT_USAGE

    if args.git:
        try:
            subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            warning(f"`git init` failed ({exc}); the repo was still created.")

    c = use_color()
    venv, install = _venv_commands()
    try:
        shown = dest.resolve().relative_to(Path.cwd().resolve())
    except ValueError:
        shown = dest
    print(
        f"{style('created', 'bold', 'green', enabled=c)} {len(written)} files for "
        f"{style(names.customer, 'bold', enabled=c)} in {shown}"
    )
    print(
        f"  package {style(names.package, 'blue', enabled=c)}, "
        f"connector {style(names.class_name + 'Connector', 'blue', enabled=c)}"
    )
    print()
    print(style("next steps", "bold", enabled=c))
    steps = [
        (f'cd "{shown}"' if " " in str(shown) else f"cd {shown}", ""),
        (venv, ""),
        (install, ""),
        ("pytest", "offline tests, recorded fixtures"),
        (
            "FDE_FAKE_LLM=1 python evals/run_evals.py --gate"
            if os.name != "nt"
            else "$env:FDE_FAKE_LLM=1; python evals/run_evals.py --gate",
            "offline eval + quality gate",
        ),
        ("fde-kit doctor", "what is still missing"),
    ]
    width = max(len(cmd) for cmd, _ in steps) + 4
    for cmd, note in steps:
        line = f"  {cmd}"
        if note:
            line = f"{line:<{width}} {style('# ' + note, 'dim', enabled=c)}"
        print(line)
    print()
    print(f"Then fill {style('docs/CUSTOMER_BRIEF.md', 'bold', enabled=c)} before writing connector code.")
    return EXIT_OK


def _cmd_doctor(args: argparse.Namespace) -> int:
    root = Path(args.path)
    if not root.is_dir():
        error(f"{root} is not a folder.", "Pass the path of a repo made by `fde-kit new`.")
        return EXIT_USAGE
    findings = run_doctor(root)
    if args.json:
        print(findings_json(findings))
    else:
        print(format_findings(findings, color=use_color()))
    return exit_code(findings, strict=args.strict)


def _cmd_version(_args: argparse.Namespace) -> int:
    print(f"fde-kit {__version__}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    fmt = argparse.RawDescriptionHelpFormatter
    parser = argparse.ArgumentParser(prog="fde-kit", description=__doc__, epilog=_MAIN_EPILOG, formatter_class=fmt)
    parser.add_argument("--version", action="version", version=f"fde-kit {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    new = sub.add_parser(
        "new",
        help="scaffold a customer-deployment repo",
        description="Write a new repo with a connector, eval harness, PII redaction, tracing and doc templates.",
        epilog=_NEW_EPILOG,
        formatter_class=fmt,
    )
    new.add_argument("customer", help='customer or target name, e.g. "Acme AI"')
    new.add_argument("--dir", help="destination folder (default: ./<slug>-fde)")
    new.add_argument("--package", help="Python package name (default: <slug>_fde)")
    new.add_argument(
        "--force",
        action="store_true",
        help="write into a folder that is not empty (overwrites files with the same name)",
    )
    new.add_argument("--git", action="store_true", help="run `git init` in the new repo")
    new.set_defaults(func=_cmd_new)

    doc = sub.add_parser(
        "doctor",
        help="check a generated repo for missing pieces",
        description="Check a generated repo: required files, connector, fixtures, evals, CI gate, docs and secrets.",
        epilog=_DOCTOR_EPILOG,
        formatter_class=fmt,
    )
    doc.add_argument("path", nargs="?", default=".", help="repo to check (default: current folder)")
    doc.add_argument("--strict", action="store_true", help="treat warnings as failures")
    doc.add_argument("--json", action="store_true", help="print findings as JSON")
    doc.set_defaults(func=_cmd_doctor)

    ver = sub.add_parser("version", help="print the version", description="Print the fde-kit version.")
    ver.set_defaults(func=_cmd_version)
    return parser


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
