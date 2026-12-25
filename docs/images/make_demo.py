"""Render docs/images/demo.svg from a real run of the CLI.

    python docs/images/make_demo.py

Runs `fde-kit new` and `fde-kit doctor` in a temporary folder and draws their
actual output as a terminal window, so the image never drifts from the tool.
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

OUT = Path(__file__).with_name("demo.svg")
FONT = 14
LINE = 20
CHAR_W = 8.4
PAD = 20
TITLE_H = 34

# Slate neutrals, semantic colours, blue accent (dark terminal).
BG, FG, DIM = "#0f172a", "#e2e8f0", "#94a3b8"
COLOURS = {"ok": "#4ade80", "warn": "#facc15", "fail": "#f87171", "accent": "#60a5fa"}


def run(args: list[str], cwd: Path) -> str:
    env = {**os.environ, "NO_COLOR": "1"}
    out = subprocess.run(
        [sys.executable, "-m", "fde_kit", *args], cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    return out.stdout + out.stderr


def shorten(text: str) -> str:
    # Keep the doctor section short: collapse per-file TODO warnings into one line.
    lines = text.splitlines()
    todo = [ln for ln in lines if "unfilled TODO(fde)" in ln]
    kept = [ln for ln in lines if "unfilled TODO(fde)" not in ln]
    if todo:
        idx = next(i for i, ln in enumerate(lines) if "unfilled TODO(fde)" in ln)
        kept.insert(idx, f"[warn] docs        {len(todo)} docs still have TODO(fde) markers to fill.")
    return "\n".join(kept)


def _nbsp(fragment: str) -> str:
    """Spaces outside tags become non-breaking, so every renderer keeps the column layout."""
    return re.sub(r"(<[^>]*>)|( )", lambda m: m.group(1) or "\u00a0", fragment)


def colour_line(line: str) -> str:
    return _nbsp(_colour(line))


def _colour(line: str) -> str:
    esc = html.escape(line)
    if line.startswith("$ "):
        return f'<tspan fill="{COLOURS["accent"]}">$</tspan> <tspan font-weight="bold">{esc[2:]}</tspan>'
    esc = re.sub(r"^\[ ok \]", f'<tspan fill="{COLOURS["ok"]}" font-weight="bold">[ ok ]</tspan>', esc)
    esc = re.sub(r"^\[warn\]", f'<tspan fill="{COLOURS["warn"]}" font-weight="bold">[warn]</tspan>', esc)
    esc = re.sub(r"^\[FAIL\]", f'<tspan fill="{COLOURS["fail"]}" font-weight="bold">[FAIL]</tspan>', esc)
    esc = re.sub(r"^created", f'<tspan fill="{COLOURS["ok"]}" font-weight="bold">created</tspan>', esc)
    esc = re.sub(r"(# .*)$", rf'<tspan fill="{DIM}">\1</tspan>', esc)
    if line.startswith("next steps") or re.match(r"^\d+ error", line):
        esc = f'<tspan font-weight="bold">{esc}</tspan>'
    return esc


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        new = run(["new", "Acme AI"], cwd)
        doctor = run(["doctor", "acme-ai-fde"], cwd)
    new = "\n".join(ln for ln in new.splitlines() if "venv" not in ln and "pip install" not in ln)
    text = f'$ fde-kit new "Acme AI"\n{new.rstrip()}\n\n$ fde-kit doctor acme-ai-fde\n{shorten(doctor).rstrip()}'
    lines = text.splitlines()
    width = int(max(len(ln) for ln in lines) * CHAR_W + 2 * PAD)
    height = TITLE_H + PAD + len(lines) * LINE + PAD
    body = "\n".join(
        f'<text x="{PAD}" y="{TITLE_H + PAD + (i + 1) * LINE - 5}" xml:space="preserve">{colour_line(ln)}</text>'
        for i, ln in enumerate(lines)
    )
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}"
     role="img" aria-label="Terminal: fde-kit new scaffolds a repo, fde-kit doctor checks it">
<rect width="{width}" height="{height}" rx="10" fill="{BG}"/>
<rect width="{width}" height="{TITLE_H}" rx="10" fill="#1e293b"/>
<rect y="{TITLE_H - 10}" width="{width}" height="10" fill="#1e293b"/>
<circle cx="20" cy="17" r="6" fill="#f87171"/><circle cx="40" cy="17" r="6" fill="#facc15"/>
<circle cx="60" cy="17" r="6" fill="#4ade80"/>
<text x="{width / 2}" y="22" fill="{DIM}" font-family="Inter, system-ui, sans-serif" font-size="13"
      text-anchor="middle">fde-kit</text>
<g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="{FONT}" fill="{FG}">
{body}
</g>
</svg>
"""
    OUT.write_text(svg, encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
