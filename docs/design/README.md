# Design tokens

Every fde-kit visual (the README demo and banner, the guide's diagrams and PDF) takes its colours and
fonts from `tokens.json`. That keeps them on the shared portfolio system: slate neutrals, Inter, semantic
colours, and a blue accent, in light and dark.

| File | What it is |
|---|---|
| `tokens.json` | Source of truth, in three layers: primitive (raw values), semantic (purpose: `text`, `accent`, `success`...), and component (`terminal`, `diagram`). `dark.semantic` overrides the semantic layer for dark mode. |
| `tokens.css` | Generated CSS custom properties (`--color-accent`, `--font-sans`...). Dark mode is the `.dark` class. Do not edit it by hand. |
| `design_tokens.py` | Lets the Python scripts read tokens (`get("semantic.color.accent")`) and embed the fonts. |
| `check_contrast.py` | Checks every text and background pair against WCAG AA (4.5:1) in both modes. It exits 1 if any pair fails. |
| `fonts/` | Inter and JetBrains Mono (latin subset, variable weight), under the SIL Open Font License (see the `*-OFL.txt` files). They are embedded, so images and the PDF render the same on any machine. |

## Change a colour

1. Edit `tokens.json`.
2. Regenerate the CSS with the ui-ux-pro-max design-system token generator, or any DTCG-to-CSS tool:
   `node <design-system skill>/scripts/generate-tokens.cjs --config docs/design/tokens.json -o docs/design/tokens.css`
3. Run `python docs/design/check_contrast.py`. It must report every pair passing.
4. Re-render the visuals:
   `python docs/images/make_demo.py`, `python docs/images/make_banner.py`, and
   `cd docs/guide && python build.py`.

## Rules

- **Never use colour alone for meaning.** Status always has a text label as well: `[ ok ]`, `[warn]`,
  `[FAIL]`, "ScaffoldError".
- **Body text is at least 4.5:1.** In light mode, muted text is slate-700 and subtle text is slate-600;
  slate-500 is too light on slate-100.
- **Two typefaces at most:** Inter for text, JetBrains Mono for code and terminal output.
- **One accent colour:** blue-600 in light mode, blue-400 in dark mode. Use it for things you act on
  (commands, links), not for decoration.
- **Diagram sources (`docs/guide/diagrams/*.mmd`) contain no raw hex.** They write `{{semantic.color.error}}`,
  and `build.py` substitutes the value.
