// Render diagrams/*.mmd to SVG with Mermaid in headless Chrome, after the embedded Inter font has loaded.
//
//   node render_diagrams.cjs <config.json> <fonts.css> <chrome-path> <out-dir> <diagram.mmd>...
//
// mermaid-cli measures labels before a web font loads, which clips text when the font is not installed.
// This script waits for document.fonts.load("Inter") first, so labels are measured in the font they are drawn in.
// Modules come from GUIDE_NODE_MODULES (if set) or ./node_modules (npm install in docs/guide).
"use strict";
const fs = require("fs");
const path = require("path");

const nm = process.env.GUIDE_NODE_MODULES || path.join(__dirname, "node_modules");
const puppeteer = require(path.join(nm, "puppeteer"));
const mermaidJs = path.join(nm, "mermaid", "dist", "mermaid.min.js");

async function main() {
  const [configPath, fontsPath, chrome, outDir, ...diagrams] = process.argv.slice(2);
  const config = JSON.parse(fs.readFileSync(configPath, "utf8"));
  const fontCss = fs.readFileSync(fontsPath, "utf8");
  const browser = await puppeteer.launch({ executablePath: chrome, args: ["--no-sandbox"], headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent(`<!DOCTYPE html><html><head><style>${fontCss}</style></head><body></body></html>`);
    await page.addScriptTag({ path: mermaidJs });
    const loaded = await page.evaluate(async () => {
      await document.fonts.load('16px "Inter"');
      await document.fonts.load('600 16px "Inter"');
      return document.fonts.check('16px "Inter"');
    });
    if (!loaded) throw new Error("Inter did not load; check docs/design/fonts");
    await page.evaluate((cfg) => window.mermaid.initialize({ startOnLoad: false, ...cfg }), config);
    for (const src of diagrams) {
      const text = fs.readFileSync(src, "utf8");
      const id = path.basename(src, ".mmd").replace(/[^a-z0-9]/gi, "-");
      // Serialize through the DOM as XML: mermaid's string output is HTML (e.g. a bare <br>), not valid SVG.
      const svg = await page.evaluate(
        async (id, text) => {
          const { svg } = await window.mermaid.render(id, text);
          const host = document.createElement("div");
          host.innerHTML = svg;
          document.body.appendChild(host);
          const xml = new XMLSerializer().serializeToString(host.querySelector("svg"));
          host.remove();
          return xml;
        },
        id,
        text,
      );
      const out = path.join(outDir, path.basename(src, ".mmd") + ".svg");
      fs.writeFileSync(out, svg.replace(/(<svg\b[^>]*>)/, `$1<style>${fontCss}</style>`), "utf8");
      console.log(`diagram: ${path.basename(out)}`);
    }
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err.message || err);
  process.exit(1);
});
