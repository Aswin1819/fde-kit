"""Edge case E21: on Windows, piped output used the ANSI code page (cp1252).

"Café" reached a UTF-8 reader as "Caf�", and a name outside cp1252 ("Łódź") crashed the CLI
with UnicodeEncodeError. These tests run the real CLI in a subprocess, with stdout and stderr
forced to strict cp1252 first, so they behave the same on Linux, macOS and Windows.
"""

import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
NAME = "Łódź Café"
CP1252_PIPE = (
    "import sys; sys.stdout.reconfigure(encoding='cp1252', errors='strict'); "
    "sys.stderr.reconfigure(encoding='cp1252', errors='strict'); "
)


def _run(code: str, *args: str, cwd: Path, **env: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    base.update(PYTHONPATH=str(SRC), NO_COLOR="1", **env)
    return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, cwd=cwd, env=base, timeout=120)


def test_cli_writes_utf8_through_a_cp1252_pipe(tmp_path):
    code = CP1252_PIPE + "from fde_kit.cli import main; raise SystemExit(main(sys.argv[1:]))"
    out = _run(code, "new", NAME, "--dir", "repo", cwd=tmp_path)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    assert f"for {NAME} in repo" in out.stdout.decode("utf-8")
    assert (tmp_path / "repo" / "src" / "lodz_cafe_fde").is_dir()


def test_errors_also_reach_stderr_as_utf8(tmp_path):
    code = CP1252_PIPE + "from fde_kit.cli import main; raise SystemExit(main(sys.argv[1:]))"
    out = _run(code, "new", "株式会社", cwd=tmp_path)
    assert out.returncode == 2
    assert "株式会社" in out.stderr.decode("utf-8")


def test_pythonioencoding_is_respected(tmp_path):
    out = _run(
        "import sys; from fde_kit.cli import main; raise SystemExit(main(sys.argv[1:]))",
        "new",
        NAME,
        "--dir",
        "repo",
        cwd=tmp_path,
        PYTHONIOENCODING="cp1252:replace",
    )
    assert out.returncode == 0, out.stderr
    assert b"?\xf3d? Caf\xe9" in out.stdout
