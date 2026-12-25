"""Render the repo banner (GitHub social preview and README header) from the design tokens.

    python docs/images/make_banner.py          # writes banner-dark-1280x640.png and banner-light-1280x640.png

The banner is HTML/CSS with Inter and JetBrains Mono embedded, screenshotted by headless Chrome at the
exact size GitHub asks for (1280x640). Content stays inside a 64 px safe margin, so crops keep it whole.
Set CHROME=<path> if Chrome or Edge is not found automatically.
"""

from __future__ import annotations

import html
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "design"))
from design_tokens import font_face_css, get  # noqa: E402

W, H = 1280, 640
CHROME_CANDIDATES = [
    os.environ.get("CHROME", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]

# The terminal card shows real CLI output lines (see make_demo.py), shortened.
TERMINAL = [
    ("prompt", 'fde-kit new "Acme AI"'),
    ("ok", "created 45 files for Acme AI in acme-ai-fde"),
    ("dim", "  connector AcmeAIConnector · evals · PII · Claude"),
    ("blank", ""),
    ("prompt", "fde-kit doctor acme-ai-fde"),
    ("okline", "[ ok ] connectors  customer.AcmeAIConnector"),
    ("okline", "[ ok ] ci          tests + eval quality gate"),
    ("warnline", "[warn] docs        6 docs have TODO(fde) to fill"),
]


def terminal_html() -> str:
    rows = []
    for kind, text in TERMINAL:
        esc = html.escape(text)
        if kind == "prompt":
            rows.append(f'<div><span class="p">$</span> <b>{esc}</b></div>')
        elif kind == "ok":
            head, _, rest = esc.partition(" ")
            rows.append(f'<div><span class="ok">{head}</span> {rest}</div>')
        elif kind == "okline":
            rows.append(f'<div><span class="ok">[ ok ]</span>{esc[6:]}</div>')
        elif kind == "warnline":
            rows.append(f'<div><span class="warn">[warn]</span>{esc[6:]}</div>')
        elif kind == "dim":
            rows.append(f'<div class="dim">{esc}</div>')
        else:
            rows.append("<div>&nbsp;</div>")
    return "\n".join(rows)


def page(dark: bool) -> str:
    c = lambda name: get(f"semantic.color.{name}", dark=dark)  # noqa: E731
    t = lambda name: get(f"component.terminal.{name}")  # noqa: E731
    grid = get("primitive.color.slate.800") if dark else get("primitive.color.slate.200")
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
{font_face_css("Inter", "JetBrains Mono")}
* {{ box-sizing: border-box; margin: 0; }}
html, body {{ width: {W}px; height: {H}px; overflow: hidden; }}
body {{ background: {c("bg")}; color: {c("text")}; font-family: {get("semantic.font.sans")};
       font-feature-settings: "cv11", "ss01"; position: relative; }}
.grid {{ position: absolute; inset: 0; background-image:
         linear-gradient({grid} 1px, transparent 1px), linear-gradient(90deg, {grid} 1px, transparent 1px);
         background-size: 40px 40px; opacity: .55;
         mask-image: radial-gradient(ellipse at 78% 50%, #000 0%, transparent 70%);
         -webkit-mask-image: radial-gradient(ellipse at 78% 50%, #000 0%, transparent 70%); }}
.wrap {{ position: absolute; inset: 64px; display: flex; align-items: center; gap: 56px; }}
.copy {{ flex: 1 1 0; min-width: 0; }}
.bar {{ width: 64px; height: 6px; border-radius: 3px; background: {c("accent")}; margin-bottom: 28px; }}
.kicker {{ font-size: 18px; font-weight: 600; letter-spacing: .14em; text-transform: uppercase;
          color: {c("accent")}; }}
h1 {{ font-size: 112px; font-weight: 800; letter-spacing: -.045em; line-height: 1; margin: 18px 0 22px; }}
.sub {{ font-size: 26px; line-height: 1.38; color: {c("text-muted")}; max-width: 520px; }}
.chips {{ display: flex; gap: 10px; margin-top: 32px; }}
.chip {{ font-size: 16px; font-weight: 500; padding: 7px 14px; border-radius: 999px; color: {c("text")};
        background: {c("surface-raised")}; border: 1px solid {c("border")}; }}
.term {{ flex: 0 0 560px; border-radius: 14px; overflow: hidden; background: {t("bg")};
        box-shadow: 0 24px 60px -20px rgba(2, 6, 23, {".7" if dark else ".35"});
        border: 1px solid {get("primitive.color.slate.700") if dark else get("primitive.color.slate.800")}; }}
.chrome {{ height: 38px; background: {t("chrome")}; display: flex; align-items: center; gap: 8px; padding: 0 16px; }}
.dot {{ width: 12px; height: 12px; border-radius: 50%; }}
.body {{ padding: 22px 24px 26px; font: 15.5px/1.7 {get("semantic.font.mono")}; color: {t("text")};
        }}
.body div {{ white-space: pre; }}
.body b {{ font-weight: 600; }}
.p {{ color: {t("prompt")}; }} .ok {{ color: {t("ok")}; font-weight: 600; }}
.warn {{ color: {t("warn")}; font-weight: 600; }} .dim {{ color: {t("dim")}; }}
</style></head><body>
<div class="grid" aria-hidden="true"></div>
<div class="wrap">
  <div class="copy">
    <div class="bar" aria-hidden="true"></div>
    <div class="kicker">Forward-deployed engineering</div>
    <h1>fde-kit</h1>
    <p class="sub">One command scaffolds a customer integration repo: connector, evals, PII redaction,
    a Claude client and the memo.</p>
    <div class="chips"><span class="chip">Python 3.11+</span><span class="chip">stdlib-only CLI</span>
    <span class="chip">MIT</span></div>
  </div>
  <div class="term" role="img" aria-label="Terminal: fde-kit new, then fde-kit doctor">
    <div class="chrome" aria-hidden="true"><span class="dot" style="background:{t("fail")}"></span>
      <span class="dot" style="background:{t("warn")}"></span>
      <span class="dot" style="background:{t("ok")}"></span></div>
    <div class="body">{terminal_html()}</div>
  </div>
</div>
</body></html>"""


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        if candidate and Path(candidate).exists():
            return candidate
    sys.exit("Chrome/Edge not found; set CHROME=<path to chrome executable>")


def main() -> None:
    chrome = find_chrome()
    with tempfile.TemporaryDirectory() as tmp:
        for mode in ("dark", "light"):
            src = Path(tmp) / f"banner-{mode}.html"
            src.write_text(page(dark=mode == "dark"), encoding="utf-8")
            out = HERE / f"banner-{mode}-{W}x{H}.png"
            subprocess.run(
                [
                    chrome,
                    "--headless=new",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=1",
                    f"--user-data-dir={Path(tmp) / 'profile'}",
                    f"--window-size={W},{H}",
                    "--virtual-time-budget=5000",
                    f"--screenshot={out}",
                    src.as_uri(),
                ],
                check=True,
                capture_output=True,
                timeout=120,
            )
            print(f"wrote {out.name}")


if __name__ == "__main__":
    main()
