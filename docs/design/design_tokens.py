"""Read docs/design/tokens.json from the scripts that draw fde-kit's images (demo, guide, banner).

One source for colours and fonts: change tokens.json, re-run the scripts, and every visual follows.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKENS = json.loads((HERE / "tokens.json").read_text(encoding="utf-8"))
FONTS = {
    "Inter": HERE / "fonts" / "Inter-Variable-latin.woff2",
    "JetBrains Mono": HERE / "fonts" / "JetBrainsMono-Variable-latin.woff2",
}


def _resolve(value: str) -> str:
    while isinstance(value, str) and value.startswith("{"):
        node = TOKENS
        for key in value[1:-1].split("."):
            node = node[key]
        value = node["$value"]
    return value


def get(path: str, *, dark: bool = False) -> str:
    """`get("semantic.color.accent")`, `get("component.terminal.ok")`; dark=True applies the dark overrides."""
    if dark and path.startswith("semantic."):
        node = TOKENS["dark"]
        try:
            for key in path.split("."):
                node = node[key]
            return _resolve(node["$value"])
        except KeyError:
            pass
    node = TOKENS
    for key in path.split("."):
        node = node[key]
    return _resolve(node["$value"])


def font_face_css(*families: str) -> str:
    """@font-face rules with the font embedded, so an SVG shown as <img> or a PDF renders in the right font."""
    rules = []
    for family in families:
        data = base64.b64encode(FONTS[family].read_bytes()).decode("ascii")
        rules.append(
            f"@font-face{{font-family:'{family}';font-weight:100 900;font-display:block;"
            f"src:url(data:font/woff2;base64,{data}) format('woff2');}}"
        )
    return "".join(rules)
