"""Edge case E21: output piped on Windows used the ANSI code page (cp1252)."""

import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
TEXT = "Łódź Café 株式会社"


def _run(code: str, **env: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    base["PYTHONPATH"] = str(SRC)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, env={**base, **env}, timeout=60)


# Simulates a Windows pipe on every OS: stdout starts out as strict cp1252.
CP1252_PIPE = "import sys; sys.stdout.reconfigure(encoding='cp1252', errors='strict'); "
FIXED = "from hf_model_scout.console import utf8_stdio; utf8_stdio(); "
PRINT = f"print({TEXT!r})"


def test_cp1252_pipe_gets_utf8_instead_of_a_crash():
    before = _run(CP1252_PIPE + PRINT)
    assert before.returncode != 0 and b"UnicodeEncodeError" in before.stderr

    after = _run(CP1252_PIPE + FIXED + PRINT)
    assert after.returncode == 0, after.stderr
    assert after.stdout.decode("utf-8").strip() == TEXT


def test_pythonioencoding_is_respected():
    out = _run(FIXED + PRINT, PYTHONIOENCODING="cp1252:replace")
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith(b"?\xf3d? Caf\xe9")
