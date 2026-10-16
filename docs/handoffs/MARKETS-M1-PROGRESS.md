# Markets M1 progress

Session M1 of the Markets chain ([plan](../MARKETS-BUILD-PLAN.md)). Branch `build/markets-m1` in `.claude/worktrees/markets-m1` (disk-light setup: cloned `node_modules`, linked `.venv`, keys in a git-ignored `.env`). Re-read this file after any context summary.

## Slices

| # | Slice | Status | Evidence | Commit |
|---|---|---|---|---|
| 0 | Phase 0: build plan, design rules, licence register, gates G19–G24, goal item 3 milestones | verified (docs) | [MARKETS-BUILD-PLAN.md](../MARKETS-BUILD-PLAN.md); checklist regenerated 2026-10-16 | dc5abcc |
| 1 | Shared plumbing: bounded reader, last-good cache, provenance, demo samples | verified locally | 19 plumbing tests (`tests/api/test_markets_plumbing.py`) | c4e5700 |
| 2 | Publisher endpoints: GC (Treasury par curve, auctions, history), ECST (NY Fed, Fed Board, BLS), FXC (ECB) | verified locally, live read 2026-10-16 | 84 service and route tests; live payloads below | 830f584 |
| 3 | Terminal: GC, ECST, FXC windows, Macro page, saved-layout migration | verified locally | 20 window tests, 10 catalog and migration tests; e2e (below); screenshots | f57b351 |
| 4 | Axe fix (footer links underlined), decisions entry, NY Fed notice text in the register, progress and screenshots | verified, CI green | this file, [DECISIONS-v1.2](../DECISIONS-v1.2.md) "October 16, 2026" | 9a1a5a9, c4839c4 |
| 5 | Goal milestones, M2 handoff | docs | [MARKETS-M2-HANDOFF.md](MARKETS-M2-HANDOFF.md) | handoff commit |

## Evidence (2026-10-16, this Mac)

**Live data** (APP_MODE=live, built app on :8541, a database URL that points nowhere; tool: `web/playwright.live-shot.config.ts`). Footers as rendered:
- GC: `U.S. Treasury ↗ · as of 2026-10-15 · % · bp · vs 1W 2026-10-08, 1M 2026-09-15, 1Y 2025-10-15`
- ECST: `NY Fed ↗ · Fed Board ↗ · BLS ↗ · as of 2026-10-14 · % · bp · pp · K · latest per tile`
- FXC: `ECB ↗ · as of 2026-10-15 · quote per base · % · free from the ECB · information only`
- No stale or unavailable lines: every publisher answered.

Live numbers, hand-checked against the publishers' files:
- 10Y par yield 5.10% (−9 bp on the day: 5.19 → 5.10).
- 2s10s 33 bp.
- EFFR 3.88%; target range 3.75–4.00% (+25 bp, move on 2026-09-17); SOFR 3.88%.
- CPI 12-month change 3.7% (Sep 2026); jobless rate 4.2%.
- EUR/USD 1.1208.

Screenshots:
- [Macro page, dark](markets-m1/macro-live-dark.png) and [light](markets-m1/macro-live-light.png), 1440 × 900 with the AI dock open.
- Windows: [GC](markets-m1/gc-live.png), [GC with 10Y five-year history](markets-m1/gc-10y-5y-live.png), [ECST](markets-m1/ecst-live.png), [FXC](markets-m1/fxc-live.png).

**Tests**
- Python: 103 markets tests pass (`tests/api/test_markets_*.py`). Full unit suite run by the test worker: 6,966 passed, 57 skipped, 0 failed (with a test `SEC_USER_AGENT`).
- Vitest: full suite 2,897/2,898 before the shell test update, then the shell test passes; type-check clean.
- Playwright (demo API): `macro-page`, `terminal-a11y` (axe in dark and light on every page, now including Macro), `terminal-pages` (both themes, densities S/M/L), `terminal-shell` and `terminal-mobile` (390 px): all 29 pass.
- **CI and merge:** green at c4839c4 (run 38860492561, 224 e2e passed). The f57b351 run failed only on axe `link-in-text-block`, fixed by 9a1a5a9. `codex/full-workspace` was fast-forwarded to c4839c4 on 2026-10-16. Goal milestones `markets-gc`, `markets-ecst` and `markets-fxc` are checked (snapshot 2026-10-16T06:37:46Z).

**Cold timings (live):** curve 0.44 s; rates tiles 1.26 s (9 tiles, 3 publishers); 5Y 2s10s 1.4 s; MAX 10Y history 4.2 s (37 yearly files, then cached for a week).

## Decisions (also in the plan §2 and DECISIONS-v1.2)

- ECST reads NY Fed, the Federal Reserve Board and BLS, not FRED. FRED's terms bar commercial use without consent and bar caching (G19).
- FXC reads the ECB Data Portal directly, not Frankfurter.
- The 30Y mortgage tile is excluded (Freddie Mac copyright).
- The unemployment tile is labelled "Jobless rate" so it fits a narrow tile; the tooltip gives the full definition.
- Products are milestones under goal item 3, because the renderer enforces 15 items.
- Saved layouts without the Macro page gain it (`completePages`) rather than being discarded.

## Known limits (not defects)

- With the AI dock open at 1440 px, FXC's last three columns (CAD, AUD, CNY) scroll sideways under a sticky base column. Closing the dock or maximizing shows the whole grid. M4 owns Macro page polish.
- BLS without a key has a small daily quota. The cache refreshes BLS every 3 hours and backs off 15 minutes after a failure. G21 offers a free registered key.
- The live screenshot tool needs the app's `SEC_USER_AGENT` (from the environment or `LIVE_SHOT_ENV_FILE`). It never reads or writes a database.

## Incident to report

On 2026-10-16 a one-off ticker-list check sent the user's email address in a User-Agent header to sec.gov. It should not have. All later SEC access uses the app's configured `SEC_USER_AGENT`.
