"""Tiny terminal styling helper (stdlib only).

Colour is on when the stream is a TTY, off when ``NO_COLOR`` is set
(https://no-color.org), and forced on by ``FORCE_COLOR``. On Windows the
VT mode is enabled once so ANSI codes render in a plain console.
"""

from __future__ import annotations

import codecs
import os
import sys
from typing import TextIO

_CODES = {
    "bold": "1",
    "dim": "2",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "blue": "34",
    "cyan": "36",
}
_vt_enabled = False


def _enable_windows_vt() -> None:
    global _vt_enabled
    if _vt_enabled or os.name != "nt":
        return
    _vt_enabled = True
    try:  # pragma: no cover - Windows only
        import ctypes

        kernel32 = getattr(ctypes, "windll").kernel32  # noqa: B009 - windll only exists on Windows
        for handle_id in (-11, -12):  # stdout, stderr
            handle = kernel32.GetStdHandle(handle_id)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def use_color(stream: TextIO | None = None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR", "0") not in ("", "0"):
        return True
    isatty = getattr(stream, "isatty", None)
    return bool(isatty and isatty())


def style(text: str, *names: str, enabled: bool = True) -> str:
    """Wrap ``text`` in ANSI codes for ``names`` (e.g. "bold", "red")."""
    if not enabled or not names:
        return text
    _enable_windows_vt()
    codes = ";".join(_CODES[n] for n in names)
    return f"\033[{codes}m{text}\033[0m"


def error(message: str, hint: str = "", stream: TextIO | None = None) -> None:
    """Print ``error: message`` and an optional ``hint:`` line to stderr."""
    stream = stream or sys.stderr
    color = use_color(stream)
    print(f"{style('error:', 'bold', 'red', enabled=color)} {message}", file=stream)
    if hint:
        print(f"  {style('hint:', 'bold', 'cyan', enabled=color)} {hint}", file=stream)


def warning(message: str, stream: TextIO | None = None) -> None:
    stream = stream or sys.stderr
    color = use_color(stream)
    print(f"{style('warning:', 'bold', 'yellow', enabled=color)} {message}", file=stream)


# Same code as the generated repo's console.py (edge case E21: cp1252 pipes on Windows).
def _is_utf8(encoding: str | None) -> bool:
    try:
        return codecs.lookup(encoding or "").name == "utf-8"
    except LookupError:
        return False


def utf8_stdio() -> None:
    """Make stdout and stderr write UTF-8, unless the user chose an encoding.

    ``PYTHONIOENCODING`` wins when set: it is an explicit choice. Streams that are
    already UTF-8 (a modern Windows console, Linux and macOS terminals, ``PYTHONUTF8=1``)
    are left alone. Unencodable characters (lone surrogates) become backslash escapes
    instead of crashing.
    """
    if os.environ.get("PYTHONIOENCODING"):
        return
    for stream in (sys.stdout, sys.stderr):
        if stream is None or _is_utf8(getattr(stream, "encoding", None)):
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:  # a replaced stream that is not a TextIOWrapper
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (ValueError, OSError):  # e.g. a detached stream
            continue
