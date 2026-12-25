"""Check that every text/background pair in tokens.json meets WCAG AA (4.5:1), in light and dark.

python docs/design/check_contrast.py      # exit 1 if any pair fails
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

TOKENS = json.loads((Path(__file__).with_name("tokens.json")).read_text(encoding="utf-8"))
AA = 4.5


def resolve(value: str) -> str:
    while value.startswith("{"):
        node = TOKENS
        for key in value[1:-1].split("."):
            node = node[key]
        value = node["$value"]
    return value


def luminance(hex_colour: str) -> float:
    rgb = [int(hex_colour.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(fg: str, bg: str) -> float:
    a, b = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def palette(mode: str) -> dict[str, str]:
    colours = {k: resolve(v["$value"]) for k, v in TOKENS["semantic"]["color"].items()}
    if mode == "dark":
        colours.update({k: resolve(v["$value"]) for k, v in TOKENS["dark"]["semantic"]["color"].items()})
    return colours


TEXT = ["text", "text-muted", "text-subtle", "accent", "accent-strong", "success", "warning", "error", "info"]
BACKGROUNDS = ["bg", "surface", "surface-raised"]


def main() -> int:
    failures = 0
    rows: list[tuple[str, str, str, float]] = []
    for mode in ("light", "dark"):
        p = palette(mode)
        pairs = [(fg, bg) for fg in TEXT for bg in BACKGROUNDS]
        pairs += [(s, f"{s}-soft") for s in ("success", "warning", "error", "info")]
        pairs += [("accent", "accent-soft"), ("on-accent", "accent")]
        rows += [(mode, fg, bg, ratio(p[fg], p[bg])) for fg, bg in pairs]
    term = {k: resolve(v["$value"]) for k, v in TOKENS["component"]["terminal"].items()}
    for fg in ("text", "dim", "prompt", "ok", "warn", "fail"):
        rows.append(("terminal", fg, "bg", ratio(term[fg], term["bg"])))
    diagram = {k: resolve(v["$value"]) for k, v in TOKENS["component"]["diagram"].items()}
    rows.append(("diagram", "node-text", "node-bg", ratio(diagram["node-text"], diagram["node-bg"])))
    rows.append(("diagram", "node-text", "highlight-bg", ratio(diagram["node-text"], diagram["highlight-bg"])))
    for mode, fg, bg, r in rows:
        ok = r >= AA
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {mode:8} {fg:>14} on {bg:<15} {r:5.2f}:1")
    print(f"\n{len(rows) - failures}/{len(rows)} pairs meet WCAG AA ({AA}:1)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
