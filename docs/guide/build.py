"""Build docs/guide/fde-kit-guide.pdf from fde-kit-guide.md.

    cd docs/guide
    npm install                      # once: mermaid + puppeteer (PUPPETEER_SKIP_DOWNLOAD=1 reuses system Chrome)
    pip install markdown pymupdf     # once
    python build.py                  # diagrams -> SVG, Markdown -> HTML, Chrome -> PDF, TOC page numbers
    python build.py --skip-diagrams  # reuse existing SVGs
    python build.py --png            # also write page previews to build/pages/ for checking

Optional env: GUIDE_NODE_MODULES (node_modules installed elsewhere, e.g. on another drive),
GUIDE_BUILD_DIR (scratch folder, default docs/guide/build), CHROME (browser path).

Steps:
Colours and fonts come from docs/design/tokens.json (see docs/design/README.md); Inter and JetBrains Mono
are embedded from docs/design/fonts, so the PDF looks the same on any machine.

1. Render diagrams/*.mmd to SVG with Mermaid in the installed Chrome (render_diagrams.cjs), themed from
   the tokens, after Inter has loaded, with Inter embedded in each SVG.
2. Convert the Markdown to HTML, add a cover page and a table of contents.
3. Print the HTML to PDF with headless Chrome (page numbers come from CSS @page margin boxes).
4. Find the page of every heading in that PDF, write the numbers into the TOC, print again.
Set CHROME=<path> if Chrome or Edge is not found automatically.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import markdown
import pymupdf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "design"))
from design_tokens import font_face_css, get  # noqa: E402

TOKENS_CSS = HERE.parent / "design" / "tokens.css"
SRC = HERE / "fde-kit-guide.md"
CSS = HERE / "guide.css"
OUT_HTML = HERE / "fde-kit-guide.html"
OUT_PDF = HERE / "fde-kit-guide.pdf"
BUILD = Path(os.environ.get("GUIDE_BUILD_DIR") or HERE / "build")
TOC_END = "@@TOC-END@@"

CHROME_CANDIDATES = [
    os.environ.get("CHROME", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
    shutil.which("chromium-browser") or "",
]


def find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if c and Path(c).exists():
            return c
    sys.exit("Chrome/Edge not found; set CHROME=<path to chrome executable>")


def mermaid_config() -> Path:
    """mermaid.json (layout) plus a theme built from the design tokens, written to the build folder."""
    cfg = json.loads((HERE / "mermaid.json").read_text(encoding="utf-8"))
    c = lambda name: get(f"semantic.color.{name}")  # noqa: E731
    d = lambda name: get(f"component.diagram.{name}")  # noqa: E731
    cfg["theme"] = "base"
    cfg["themeVariables"] = {
        **cfg.get("themeVariables", {}),
        "fontFamily": "Inter, ui-sans-serif, system-ui, sans-serif",
        "background": c("bg"),
        "primaryColor": d("node-bg"),
        "primaryBorderColor": d("node-border"),
        "primaryTextColor": d("node-text"),
        "secondaryColor": d("highlight-bg"),
        "secondaryBorderColor": d("highlight-border"),
        "secondaryTextColor": d("node-text"),
        "tertiaryColor": c("surface-raised"),
        "tertiaryBorderColor": d("node-border"),
        "lineColor": d("edge"),
        "textColor": c("text"),
        "edgeLabelBackground": c("bg"),
        "clusterBkg": c("surface"),
        "clusterBorder": d("node-border"),
        "actorBkg": d("highlight-bg"),
        "actorBorder": d("highlight-border"),
        "actorTextColor": d("node-text"),
        "actorLineColor": d("node-border"),
        "signalColor": c("text-muted"),
        "signalTextColor": c("text"),
        "labelBoxBkgColor": c("surface"),
        "labelBoxBorderColor": d("node-border"),
        "labelTextColor": c("text"),
        "loopTextColor": c("text"),
        "noteBkgColor": c("info-soft"),
        "noteBorderColor": c("info"),
        "noteTextColor": c("text"),
        "activationBkgColor": c("surface-raised"),
        "activationBorderColor": d("node-border"),
        "sequenceNumberColor": c("on-accent"),
    }
    BUILD.mkdir(parents=True, exist_ok=True)
    out = BUILD / "mermaid.theme.json"
    out.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return out


def font_css_file() -> Path:
    """Inter as an embedded @font-face, for the diagram page and inside each SVG."""
    out = BUILD / "mermaid.fonts.css"
    out.write_text(font_face_css("Inter"), encoding="utf-8")
    return out


def render_diagrams(chrome: str) -> None:
    node = shutil.which("node")
    if not node:
        sys.exit("Node.js missing: diagrams need node and `npm install` in docs/guide (or GUIDE_NODE_MODULES)")
    modules = Path(os.environ.get("GUIDE_NODE_MODULES") or HERE / "node_modules")
    if not (modules / "mermaid").exists():
        sys.exit("mermaid missing: run `npm install` in docs/guide first (or set GUIDE_NODE_MODULES)")
    # {{semantic.color.accent}}-style placeholders in the .mmd files become token values.
    staged = BUILD / "diagrams"
    staged.mkdir(parents=True, exist_ok=True)
    sources = []
    for src in sorted((HERE / "diagrams").glob("*.mmd")):
        text = re.sub(r"\{\{([a-z0-9.\-]+)\}\}", lambda m: get(m.group(1)), src.read_text(encoding="utf-8"))
        (staged / src.name).write_text(text, encoding="utf-8")
        sources.append(str(staged / src.name))
    env = {**os.environ, "GUIDE_NODE_MODULES": str(modules)}
    cmd = [
        node,
        str(HERE / "render_diagrams.cjs"),
        str(mermaid_config()),
        str(font_css_file()),
        chrome,
        str(HERE / "diagrams"),
        *sources,
    ]
    subprocess.run(cmd, cwd=HERE, env=env, check=True)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def build_html(page_numbers: dict[str, int] | None = None) -> tuple[str, list[tuple[int, str, str]]]:
    md_text = SRC.read_text(encoding="utf-8")
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists"])

    headings: list[tuple[int, str, str]] = []

    def add_id(m: re.Match) -> str:
        level, inner = int(m.group(1)), m.group(2)
        text = html.unescape(re.sub(r"<[^>]+>", "", inner))
        hid = slugify(text)
        headings.append((level, text, hid))
        return f'<h{level} id="{hid}">{inner}</h{level}>'

    body = re.sub(r"<h([23])>(.*?)</h\1>", add_id, body)
    # Images become numbered figures with captions taken from the alt text.
    fig = 0

    def figure(m: re.Match) -> str:
        nonlocal fig
        fig += 1
        alt, src = m.group(1), m.group(2)
        return f'<figure><img src="{src}" alt="{alt}"><figcaption>Figure {fig}. {alt}</figcaption></figure>'

    body = re.sub(r'<p><img alt="([^"]*)" src="([^"]*)"\s*/?></p>', figure, body)

    toc_rows = []
    for level, text, hid in headings:
        num = page_numbers.get(hid, "") if page_numbers else "00"
        toc_rows.append(
            f'<li class="toc-l{level}"><a href="#{hid}"><span class="toc-text">{html.escape(text)}</span>'
            f'<span class="toc-dots"></span><span class="toc-page">{num}</span></a></li>'
        )

    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>fde-kit: the learning guide</title>
<style>{font_face_css("Inter", "JetBrains Mono")}
{TOKENS_CSS.read_text(encoding="utf-8")}
{CSS.read_text(encoding="utf-8")}</style></head>
<body>
<section class="cover">
  <div class="cover-kicker">Learning guide</div>
  <h1>fde-kit</h1>
  <p class="cover-sub">A scaffolding CLI for two-to-three-day customer integrations,<br>
  and a worked example on the Hugging Face Hub API.</p>
  <ul class="cover-list">
    <li>What it solves, and how the pieces fit</li>
    <li>Every component, and why it was built that way</li>
    <li>The worked example end to end, with real eval numbers</li>
    <li>Running, testing, interviewing, exercises</li>
  </ul>
  <p class="cover-meta">fde-kit 0.1.0 &middot; 24 December 2026</p>
</section>
<section class="toc">
  <h1 class="toc-title">Contents</h1>
  <ol class="toc-list">{"".join(toc_rows)}</ol>
  <span class="marker">{TOC_END}</span>
</section>
<main>{body}</main>
</body></html>"""
    return doc, headings


def print_pdf(chrome: str, html_path: Path, pdf_path: Path) -> None:
    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        "--allow-file-access-from-files",
        f"--print-to-pdf={pdf_path}",
        "--virtual-time-budget=15000",
        html_path.as_uri(),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=180)
    if not pdf_path.exists():
        sys.exit("Chrome did not write the PDF")


def heading_pages(pdf_path: Path, headings: list[tuple[int, str, str]]) -> dict[str, int]:
    doc = pymupdf.open(pdf_path)

    def norm(s: str) -> str:  # code spans gain spaces in extracted text; ignore all whitespace
        return re.sub(r"\s+", "", s)

    texts = [norm(p.get_text()) for p in doc]
    start = next((i for i, t in enumerate(texts) if TOC_END in t), 0) + 1
    pages: dict[str, int] = {}
    cursor = start
    for _, text, hid in headings:
        needle = norm(text)[:40]
        for i in range(cursor, len(texts)):
            if needle in texts[i]:
                pages[hid] = i + 1
                cursor = i
                break
    missing = [t for _, t, h in headings if h not in pages]
    if missing:
        print(f"warning: no page found for {missing}")
    return pages


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-diagrams", action="store_true")
    ap.add_argument("--png", action="store_true", help="write page previews to build/pages/")
    args = ap.parse_args()

    chrome = find_chrome()
    if not args.skip_diagrams:
        render_diagrams(chrome)
    BUILD.mkdir(parents=True, exist_ok=True)

    # Pass 1: placeholder page numbers.
    doc, headings = build_html()
    OUT_HTML.write_text(doc, encoding="utf-8")
    draft = BUILD / "pass1.pdf"
    print_pdf(chrome, OUT_HTML, draft)
    pages = heading_pages(draft, headings)

    # Pass 2: real page numbers (same widths, so pagination does not move).
    doc, _ = build_html(pages)
    OUT_HTML.write_text(doc, encoding="utf-8")
    print_pdf(chrome, OUT_HTML, OUT_PDF)
    final_pages = heading_pages(OUT_PDF, headings)
    if final_pages != pages:
        print("warning: pagination moved between passes; re-run to settle")

    pdf = pymupdf.open(OUT_PDF)
    print(f"wrote {OUT_PDF.name}: {pdf.page_count} pages")
    if args.png:
        out = BUILD / "pages"
        out.mkdir(exist_ok=True)
        for p in pdf:
            p.get_pixmap(dpi=70).save(out / f"page-{p.number + 1:02d}.png")
        print(f"previews: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
