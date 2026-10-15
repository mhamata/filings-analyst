# Phase 3 spec: the v3 terminal in the real app

Written 2026-10-15 by the Session 2 main loop. Inputs: [prototype inventory](PROTOTYPE-INVENTORY.md), [web app inventory](WEB-APP-INVENTORY.md), [v3 design brief](../HANDOFF-terminal-v3-modern-rust.md), [build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md) row 3. Status words follow AGENTS.md: planned, implemented, verified, deployed. Everything below is **planned** until the progress record says otherwise.

## Client outcome

An analyst, advisor or individual investor opens the real app and works in a modern, dense terminal on real corpus data:
- several windows side by side (company snapshot, statements, price chart, filings reader, news and filings feed, both calendars and more) that stay on the same company through colour link groups;
- a command line and palette that open any function for any covered issuer;
- an AI dock that streams the app's real verified answers with citations that open the exact highlighted passage.

Every number keeps its source and date. Windows whose data the corpus cannot supply (consensus estimates, call transcripts, 13F holders, options-implied move) say so plainly instead of showing a stand-in. Nothing the current app can do is lost: the classic three-pane workspace stays available until the terminal proves parity. That includes both calendars, reader, research notes, alerts, exports and ingestion.

## Acceptance evidence (exit evidence for phase 3)

Each item names its proof. Run against the real built app served by FastAPI. "Demo API" is the Playwright server (`APP_MODE=demo`, synthetic fixtures). "Local corpus" means uvicorn on the local full-corpus Postgres, with web enrichment and answers that call paid models disabled.

| # | Requirement | Proof |
|---|---|---|
| A1 | v3 tokens (Geist and Geist Mono, graphite neutrals, indigo accent, tuned light palette, 10px windows, chip function codes, S/M/L density, 120–180 ms motion honouring reduced motion) drive the terminal; hosted feature components pick them up through the existing token names | Vitest snapshot of computed tokens; Playwright screenshots, one per theme |
| A2 | 5 pages × 2 themes × 3 densities render with no console errors, no horizontal overflow and no window render failure, on the demo API **and** on the local corpus for 4 real issuers: one with an upcoming print, one reported within the last 30 days, one with a recent 10-Q, and one no-fact company (APA, DTE, SYF, TFC, VMRK or XEL). Every window shows data, an explicit empty state or an explicit "not available" reason, and never another issuer's data | `e2e/terminal-pages.spec.ts` (demo) + `e2e-corpus/terminal-corpus.spec.ts` (local corpus) logs |
| A3 | Strict command grammar (D3): an unknown symbol (`ZZZZ DES`) is refused with "Nothing changed" and a suggestion; `AAPL DES` opens DES for AAPL; a directory symbol not in the corpus shows its coverage state; function codes that are also tickers resolve per D3 | Vitest parser tests + e2e |
| A4 | `TICKER FA Q ADJ` opens FA quarterly with the adjusted basis requested; because no adjusted basis exists in `financial_schemas`, the window shows GAAP with a visible "adjusted basis not available" notice instead of silently showing GAAP | Vitest + e2e |
| A5 | Window manager: drag-move snaps to the 24×12 grid with a ghost; dot grid only while dragging; 8 resize handles (minimum 4×3); drag onto a title band swaps; drops never overlap (D4); Tile only arranges open windows; Undo (button, command, Ctrl/Cmd+Z, close toast) restores geometry and closed windows; maximize; keyboard move/resize; layout persists across reload with a reset | Vitest reducer tests + e2e |
| A6 | Link groups: changing a group's issuer re-targets every unpinned window in the group; pinned windows stay; the toast lists kept issuers; the multi-issuer warning appears for 2+ issuers among non-global windows on the page and clears when reduced | Vitest + e2e |
| A7 | AI dock on the real answer stream (`POST /api/answers`, CONTRACT-answers-v1 unchanged): status label, word count and caret while `status`/`progress` frames arrive; verified answer at `answer`; rating at `done`; error and 409 paths show the setup banner and keep the question; context follows the focused window or is locked | e2e on demo API (the demo stream follows the real contract) |
| A8 | Coverage block on every grounded answer: answered, withheld/not found, exact source scope (`filing_scope.message`, web tiers); a chosen filing scope restricts evidence (server-enforced) | e2e |
| A9 | A citation chip opens the cited filing in CF, scrolls to the passage and highlights it; the highlighted text equals `evidence_span.text`; fact and derived citations show formula and inputs | e2e |
| A10 | 390px: `scrollWidth <= 390` on every page; one window at a time with a switcher; sticky command bar; AI sheet closed by default (off-screen, not focusable) and opened from a button with focus management; 44px touch targets | e2e mobile project |
| A11 | Accessibility: axe-core scan of every page in both themes with **zero serious or critical** violations; keyboard-only journey (open function, move and resize a window, change link group, ask AI, open citation) without a pointer; focus-visible; live regions for toasts and the warning; every shortcut documented in the help sheet and none colliding with classic hotkeys | `e2e/terminal-a11y.spec.ts` with `@axe-core/playwright` |
| A12 | Provenance: every number shows source and as-of; statement headers show start–end dates; GAAP and adjusted never merged; no client-side recomputation of multiples, surprise, EV or DSO (server/Rust-core values with evidence ids only) | Code review + e2e spot checks |
| A13 | Event states (upcoming, released, 10-Q filed) come from the calendar plus filings; consensus, frozen snapshot, implied move and call-live states render "not available" | Vitest + local-corpus e2e |
| A14 | Earnings and economic calendars keep their current behaviour (AGENTS.md scope) and are reachable as CAL and ECO windows | Existing calendar e2e specs still pass + terminal e2e |
| A15 | No regression: the full vitest suite, `npm run lint`, `npm run build` and the full existing Playwright suite pass; classic workspace unchanged at `/` | Logs |

Prototype-only scaffolding is **not** ported: the demo clock phases, "Run earnings day", the scripted transcript and the fictional-data badges. The runtime trust-mode badge (`/api/runtime`) replaces them.

## Decisions (made by the main loop; recorded here, revisit only with new evidence)

- **D1 Route.** The terminal lives at `/terminal` (path check in `main.tsx`; no react-router needed; FastAPI's history fallback already serves `index.html`). Classic stays the default at `/` with a visible "Open terminal" link; the terminal has an "Open classic workspace" link. Switching the default is a later decision, after A1–A15 pass.
- **D2 Tokens.** The v3 token block (prototype inventory §1.1) goes in `web/src/terminal/terminal-tokens.css`, scoped to `.term` under `:root[data-theme=dark|light]`. Inside `.term` the existing token names (`--bg`, `--raised`, `--border`, `--text`, `--muted`, `--accent`, `--up`, `--down`, `--amber`, ...) are re-pointed at v3 values, so hosted feature components restyle with no edits. Add `--font-ui` and `--font-mono` tokens (IBM Plex defaults in `global.css`, Geist inside `.term`) and replace the 39 literal "IBM Plex" font strings with them. Also define the two latent tokens the inventory found (`--text-muted` → `--muted`, `--mono` → `--font-mono`). `tokens.css` and its Python generator are untouched; the classic palette is unchanged.
- **D3 Grammar.** Tokens are upper-cased; order: `[TICKER] [FUNCTION] [ARGS...]`, or a page, or a command (`TILE UNDO HELP AI`). In a command of two or more tokens, the first token is a ticker when it is in the symbol directory (`/api/symbols`) and is followed by a function or argument. A single token that is both a function code and a ticker means the **function** (open in the focused group); `$TICKER` forces the ticker reading, and choosing an issuer row in the palette loads that issuer directly. Unknown tokens refuse the whole command ("Nothing changed", suggestion by edit distance, as in the prototype). Enter completes the top suggestion only when the typed token is not itself valid.
- **D4 Drops.** A body drop that would overlap another window is rejected: the window returns to its origin with a toast "That space is taken. Drop on a title bar to swap." Swap stays on the title band.
- **D5 z-order.** Renumber z to 1..n on every focus (no unbounded counter).
- **D6 Keys.** In the terminal: `` ` ``, `/` and Ctrl/Cmd+K focus the command line (it replaces the symbol search there); Ctrl/Cmd+J asks the AI about the focused window; Alt+1..5 switch pages; Ctrl/Cmd+Z undo; F6 cycles windows; Ctrl+M maximize; Ctrl+Shift+arrows move or resize per prototype §6.5. Classic hotkeys are not bound inside the terminal. Help sheet lists them all.
- **D7 Undo scope.** Undo covers open, close, split, move, resize, tile and keyboard move/resize, as in the prototype. Link, pin and page changes are not undoable; the help sheet says so.
- **D8 One window per function per group** (prototype reuse rule); CF and the AI-hosted reader are single-instance per page because `ReaderSurface` is single-instance by design.
- **D9 Ticker seam.** Each window renders inside a `WindowScope` context that carries its effective issuer (`pin || groups[link]`). New terminal window components take the issuer from that context and call the existing query hooks in `web/src/api/queries.ts` with it explicitly. Classic feature components are hosted only where they already take the ticker as a prop or are issuer-independent (calendars). Where hosting one requires the global `useAppStore.ticker`, introduce `useActiveTicker()`, which reads the window context or falls back to the global store. Migrate only the components a window actually hosts.
- **D10 Persistence.** Browser-local only (DECISIONS-v1.2 treats personal research as browser-local), under a new `preferenceStorage` key `fa-terminal-v1` with its own validator; storage failure degrades silently; a Reset control clears it. AI threads, undo history and command history are not persisted.
- **D11 Streaming.** The real stream sends a word count and then the verified answer in one frame. The dock shows status, word count and caret during progress, then the answer. No token-by-token reveal is simulated.
- **D12 Source scope.** The dock's scope control offers what the contract supports: the company's corpus (default), an exact filing scope of 1–2 accessions, and the web tiers the runtime allows. The prototype's transcript, estimates and press-release toggles are not offered (no such sources).

## Slices

| Slice | Content | Depends on |
|---|---|---|
| S3.1 Foundation | D1, D2 tokens and fonts; terminal shell (command bar, page tabs, context ribbon, tray, status line, trust-mode badge); layout store with pages, windows, groups, focus, undo and persistence (D10); window manager (A5); link groups and warning (A6); parser and palette over `/api/symbols` (A3, D3); keyboard (D6); window registry for all 18 functions, rendering a placeholder per kind; narrow mode below 760px; vitest for all pure logic | none |
| S3.2 Windows A | DES, FA, G, CF, N, CAL, ECO on real endpoints (prototype inventory §7.2) | S3.1 |
| S3.3 Windows B | PROF, VAL, KPI, OWN, ERN, GUID, EVT, QM, NOTE with explicit partial and "not available" states; EE and TR as honest no-source windows | S3.1 |
| S3.4 AI dock | A7–A9 and D11–D12 on `askStream`; Ctrl/Cmd+J; bottom sheet at 390px | S3.1, CF from S3.2 |
| S3.5 Acceptance | A2, A10, A11 (adds `@axe-core/playwright` dev dependency), A13–A15; local-corpus run; screenshots; record in goal items 5 and 6 | S3.2–S3.4 |

## Builder rules

- Code lives in `web/src/terminal/` (shell, store, window manager, parser, palette, dock) and `web/src/terminal/windows/` (one file per function). Tests in `web/tests/terminal-*.test.ts(x)`, e2e in `web/e2e/terminal-*.spec.ts`.
- Do not change the classic shell's behaviour or its e2e contracts (role names "Ask a question", tablists, `Panes` navigation).
- Do not recompute financial values client-side; display server values with their evidence and dates.
- Do not change `docs/CONTRACT-answers-v1.md` or the API's answer behaviour. No new backend endpoints in phase 3 unless a window cannot be built otherwise; if one is needed, stop and report.
- Shared `web/node_modules` is installed in the worktree; check `df -h /System/Volumes/Data` before `npm run build` or Playwright runs.
