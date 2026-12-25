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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "design"))
from design_tokens import font_face_css, get

OUT = Path(__file__).with_name("demo.svg")
FONT = 14
LINE = 20
CHAR_W = 8.4
PAD = 20
TITLE_H = 34

# Colours from docs/design/tokens.json (component.terminal): slate neutrals, semantic colours, blue accent.
BG, CHROME, FG, DIM = (get(f"component.terminal.{k}") for k in ("bg", "chrome", "text", "dim"))
COLOURS = {k: get(f"component.terminal.{k}") for k in ("ok", "warn", "fail")} | {
    "accent": get("component.terminal.prompt")
}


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
        return f'<tspan fill="{COLOURS["accent"]}">$</tspan> <tspan font-weight="600">{esc[2:]}</tspan>'
    esc = re.sub(r"^\[ ok \]", f'<tspan fill="{COLOURS["ok"]}" font-weight="600">[ ok ]</tspan>', esc)
    esc = re.sub(r"^\[warn\]", f'<tspan fill="{COLOURS["warn"]}" font-weight="600">[warn]</tspan>', esc)
    esc = re.sub(r"^\[FAIL\]", f'<tspan fill="{COLOURS["fail"]}" font-weight="600">[FAIL]</tspan>', esc)
    esc = re.sub(r"^created", f'<tspan fill="{COLOURS["ok"]}" font-weight="600">created</tspan>', esc)
    esc = re.sub(r"(# .*)$", rf'<tspan fill="{DIM}">\1</tspan>', esc)
    if line.startswith("next steps") or re.match(r"^\d+ error", line):
        esc = f'<tspan font-weight="600">{esc}</tspan>'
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
<title>fde-kit new scaffolds a customer repo; fde-kit doctor checks it</title>
<style>{font_face_css("JetBrains Mono")}</style>
<rect width="{width}" height="{height}" rx="12" fill="{BG}"/>
<rect width="{width}" height="{TITLE_H}" rx="12" fill="{CHROME}"/>
<rect y="{TITLE_H - 12}" width="{width}" height="12" fill="{CHROME}"/>
<g aria-hidden="true"><circle cx="20" cy="17" r="6" fill="{COLOURS["fail"]}"/>
<circle cx="40" cy="17" r="6" fill="{COLOURS["warn"]}"/><circle cx="60" cy="17" r="6" fill="{COLOURS["ok"]}"/></g>
<text x="{width / 2}" y="22" fill="{DIM}" font-family="{get("semantic.font.mono")}" font-size="13"
      font-weight="500" text-anchor="middle">fde-kit</text>
<g font-family="{get("semantic.font.mono")}" font-size="{FONT}" fill="{FG}">
{body}
</g>
</svg>
"""
    OUT.write_text(svg, encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
