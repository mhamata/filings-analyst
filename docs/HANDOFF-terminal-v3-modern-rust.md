# Handoff: Filings Analyst terminal v3 (modern visual pass + Rust plan)

> Repo copy, committed 2026-10-14. Files this document calls "this folder" (prototype source `terminal-v2-src/`, screenshots, local HTML copies) live in `/Users/zazu/Desktop/Filings-Analyst-Design-Review-2026-10-14/`, which is not under version control.

Written 2026-10-14 by Claude (Opus 5.5). The previous session ended at about 415k context, so the work continues in a fresh session.

## Done, with evidence

| Item | Where | Evidence |
|---|---|---|
| Independent review of the Codex prototype | `claude-second-opinion-2026-10-14.md` (this folder) | Ten ranked problems, missing capabilities, keep list, P0 vs later, layout, DES split, Rust section |
| Godel / Bloomberg research notes | `terminal-v2-src/godel-bloomberg-research-2026-10-14.md` | Cited. Godel from official docs only (no account created). Bloomberg from public sources only |
| v2 interactive render | Artifact https://claude.ai/artifact/H9i2N1XG2QNgFasatnCRqX (version 1). Local copy `filings-analyst-terminal-v2-claude.html` | See "Verified" below |
| v2 source | `terminal-v2-src/`: `p1-style.html` (tokens + components), `p2-markup.html` (shell), `p3-data.js` (fictional fixtures), `p4-windows.js` (18 window renderers `R.X`, chart `P.G`), `p5-app.js` (window manager, command parser, AI engine, demo clock, keyboard, boot) | `./build.sh` writes `filings-analyst-terminal-v2.html` (artifact page, no doctype) and `standalone.html` (double-click). Rebuild is byte-identical to the published local copy |

Verified on v2 (headless Chromium through the puppeteer MCP, `file://` URL):

- All 6 clock phases × 5 pages render with no errors, in light and dark.
- Command parser: `AAPL DES` is refused; `NSTR FA Q ADJ` works.
- Window manager: drag-to-swap, resize, split placement, Tile and Undo.
- Link-group menu, including the multi-issuer warning.
- AI: source-scope exclusion and the coverage block; citations open the highlighted paragraph.
- 390px width has no horizontal scroll.

The in-app browser pane renders local files as static snapshots with scripts off, so use the puppeteer MCP for testing.

## User feedback and decisions (2026-10-14)

- Likes v2's content and interactions: "everything looks great".
- Dislikes the look: "looks very old and too much like Godel." Wants a **modern** feel that still reads as a financial terminal.
- Wants **Rust** for speed and as a foundation for future tools.
- **Pending decision:** which UI layer (see Rust plan, Option A vs B). Ask this first.

## Next step 1: v3 modern visual pass (behaviour unchanged)

What reads as old or Godel-like in v2:

- Amber monospace function codes everywhere.
- Condensed sans throughout.
- Grid-line workspace background.
- Square boxes with hard 1px borders.
- Dashed provenance badges.
- Uppercase letter-spaced labels on everything.
- A monospace hint bar.

Target: dense like Linear, Raycast or Zed, not consumer fintech.

- **Type:** Geist for UI and Geist Mono for numbers (both on Google Fonts). Labels in sentence case; uppercase only for tiny section eyebrows. Keep tabular figures.
- **Colour:**
  - Graphite neutrals with a slight blue bias. Dark: bg about `#0B0D10`, panel `#121519`, raised `#171B21`, hairline `rgba(255,255,255,.07)`.
  - One accent, an electric blue/indigo (about `#6E8BFF`), for focus and interactive elements.
  - Green and red stay semantic. Amber only for warning and live states.
  - Link groups keep four colours, shown as small dots or pills.
  - Light mode is first-class, with its own tuned palette.
- **Shape:**
  - Windows with 10px radius, hairline border, soft layered shadow.
  - 32px header with a 13px medium title.
  - Function code as a small muted chip, not amber caps.
  - No background grid; a faint dot grid appears only while dragging.
- **Command bar:** ⌘K palette style. Floating results with icons, the selected row highlighted, and key hints. `` ` `` and `/` still focus it.
- **AI dock:** frosted panel (`backdrop-filter`). Answer cards with soft borders, citations as inline numbered chips, and a streaming caret.
- **Data presentation:** larger KPI numbers (about 20px) with an inline sparkline in each tile. Delta chips with ▲/▼. Fewer borders; more spacing and grouping.
- **Motion:** 120–180ms ease-out on snap, focus and open. Respect reduced motion.
- **Keep:** density S/M/L, every window, the phases, all behaviour, and every safety affordance (dated provenance, coverage block, pinned/linked state, multi-issuer warning).

Implementation:

- Most of the work is in `p1-style.html` tokens and components.
- Make small markup changes in the `renderHead` (p5) and `pill`/`pv` helpers (p4) for the chip-style codes.
- The chart reads CSS variables at draw time, so retoken rather than hardcode.
- Rebuild, test with puppeteer as above, then republish to the same artifact. Read it first with `Artifact action:"read" url:<above>`, then publish with `url`.
- Show the user one screenshot per theme.

## Next step 2: Rust plan (recommendation, pending the user's choice)

**Recommended: Option A, Rust core + Tauri 2 shell + web UI.**

- **Rust owns the speed-critical, future-proof parts:**
  - The calculation engine: fiscal calendar, TTM, EV bridge, surprise.
  - The XBRL and filing parser, and filing diff.
  - A search index (tantivy).
  - A local cache (SQLite or DuckDB).
  - The streaming gateway (axum + tokio).
  - Alerts.
- **The calculation engine compiles to WASM** so browser recalculations match the server exactly.
- **Dense grids and charts render on canvas/WebGL**, driven from Rust/WASM where profiling justifies it.
- **The UI stays TypeScript/React** inside Tauri on desktop, and ships unchanged as a web app for individual investors.
- **AI orchestration stays in Python (LangGraph)** behind the Rust gateway at first, so the existing evals and verification evidence still apply.

**Option B: fully native Rust UI (GPUI from the Zed editor, or Iced/Slint/egui).**

- Highest rendering headroom and a single language.
- Costs:
  - Desktop-only, so no browser access for retail users or locked-down fund desktops.
  - Accessibility support is still limited.
  - You build your own grid, chart and text components.
  - Young APIs, a smaller hiring pool, and slower UI iteration.

**Option C: Rust-in-browser UI (Leptos/Dioxus).** One language, but DOM-bound, so no speed gain over React. Not recommended for speed.

Phasing, using the strangler pattern so verified behaviour is never lost:

1. Rust calculation crate with golden tests against today's Python outputs in `fa/` (fiscal.py, facts.py, earnings.py, analytics.py), exposed via PyO3.
2. Rust axum gateway in front of FastAPI for quotes, filings, events and SSE.
3. Tauri shell plus the v3 UI.
4. Port filing parse and diff and search.
5. Revisit native UI only if profiling shows the webview is the bottleneck.

Project rules that apply when implementation starts (AGENTS.md):

- Define the client outcome and acceptance evidence per slice.
- Update `docs/goal-progress.json` and regenerate the checklist.
- Consult `docs/DECISIONS-v1.2.md` before changing calculations, persistence or access.

## Starting prompt for the fresh session

> Continue from /Users/zazu/Desktop/Filings-Analyst-Design-Review-2026-10-14/HANDOFF-terminal-v3-modern-rust.md. First ask me Option A or B for the Rust UI layer. Then do the v3 modern visual pass on terminal-v2-src (behaviour unchanged), test it with puppeteer, and republish to the same artifact.

## Checkpoint 2026-10-14 (session 2): decision made, v3 published

**Decision:** the user chose **Option A**: Rust core, Tauri 2 shell and web UI. Option B (native Rust UI) is not being pursued.

**v3 modern visual pass: done and published.**

- **Published.** Artifact https://claude.ai/artifact/H9i2N1XG2QNgFasatnCRqX, version 2 (id 1792026611-946b). Before republishing, the live v1 was diffed against the local v2 build: identical apart from the publish skeleton.
- **Local copies.**
  - `filings-analyst-terminal-v3-claude.html` (double-click).
  - Screenshots: `terminal-v3-dark.png` (Live print, release, palette open) and `terminal-v3-light.png` (call live).
  - Untouched v2 source: `terminal-v2-src-baseline-2026-10-14/`.
- **What changed.**
  - `p1-style.html` was rewritten: Geist and Geist Mono, graphite tokens, indigo accent, amber only for warning and live states, 10px windows, chip function codes, tinted link pills, and a dot grid shown only while dragging.
  - Also in `p1-style.html`: a ⌘K-style palette, a frosted AI dock, a numbered citation chip, a thin streaming caret, and 120–180ms motion that respects reduced motion.
  - Small markup and copy edits in p2–p5:
    - A search icon, palette row icons and a key-hint footer.
    - Sentence-case pills and phase chips.
    - Tile sparklines, drawn only from existing fixture series. Pre-print tiles stop at Q2, so no Q3 actuals leak.
    - ▲/▼ delta chips.
    - Chart and KPI accents moved from amber to indigo, with legends updated to match.
  - `GAP` went from 4 to 8px. Snapping cells are unchanged.
  - The drag, command-parser and AI code is byte-identical to v2.
- **Verified with puppeteer** (headless Chromium, `file://`):
  - 6 phases × 5 pages × 2 themes = 60 renders, with no render failures, overflow or console errors (run twice, the second after the final fixes).
  - Geist faces load.
  - `AAPL DES` is refused and `NSTR FA Q ADJ` works.
  - Drag-move snaps and shows the dot grid only while dragging. Resize, drag-to-swap (drop on the title band), Tile and Undo all work.
  - The link menu works, and the multi-issuer warning fires and clears.
  - The AI answer streams with its caret. Coverage block present, and citations open the highlighted paragraph in CF.
  - At 390px there is no horizontal scroll and the AI sheet rests off-screen.

**Next step:** Rust phase 1 (calculation crate plus golden tests against `fa/` via PyO3). First define the client outcome and acceptance evidence, consult `docs/DECISIONS-v1.2.md`, and record the slice in `docs/goal-progress.json` per AGENTS.md. Start it in a fresh session.
