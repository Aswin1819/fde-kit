"""Console output that survives Windows pipes.

When output is piped or redirected on Windows, Python encodes it with the ANSI code page
(cp1252 on most machines), not UTF-8. A customer name such as "Café" then reaches a UTF-8
reader as "Caf�", and a character outside cp1252 ("Łódź", "株式会社") raises
UnicodeEncodeError in the middle of a run. Call ``utf8_stdio()`` once at the start of an
entry point.
"""

from __future__ import annotations

import codecs
import os
import sys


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
