# Markets M2 handoff (from M1, 2026-10-16)

The shared brief is [the Markets build plan](../MARKETS-BUILD-PLAN.md): window specs, design rules, licence register, session map and acceptance evidence. Read it first, then [AUTONOMOUS-BUILD-SESSIONS.md](../AUTONOMOUS-BUILD-SESSIONS.md) for the protocol. M1's slice log is [MARKETS-M1-PROGRESS.md](MARKETS-M1-PROGRESS.md).

## 1. What M1 owned

| Item | Status | Evidence |
|---|---|---|
| Phase 0: plan, design rules, licence register, session map, acceptance evidence, goal milestones | Complete | [plan](../MARKETS-BUILD-PLAN.md), goal item 3 milestones `markets-*` |
| Shared plumbing: reader, last-good cache, provenance, demo samples | Complete | `tests/api/test_markets_plumbing.py` |
| GC: Treasury curve, tenor table in bp, spreads, auctions, history | Complete (CI below) | live screenshot [gc-live.png](markets-m1/gc-live.png), tests |
| ECST: 9 tiles from NY Fed, Fed Board, BLS with notices | Complete (CI below) | [ecst-live.png](markets-m1/ecst-live.png), tests |
| FXC: 8 × 8 ECB cross rates with history | Complete (CI below) | [fxc-live.png](markets-m1/fxc-live.png), tests |
| Macro page shell (MACRO, MAC, Alt+6) | Shell complete; polish is M4's | [macro-live-dark.png](markets-m1/macro-live-dark.png), axe e2e in both themes |

**CI:** see §6.

## 2. What changed (newest first)

All commits are on `build/markets-m1`; nothing is deployed.
- c4839c4: decisions entry and M1 evidence.
- 9a1a5a9: underline the footer source links (axe).
- f57b351: GC, ECST and FXC windows and the Macro page.
- 830f584: `/api/macro` endpoints.
- c4e5700: the plumbing.
- dc5abcc: the plan and gates.

**Decisions** (DECISIONS-v1.2, "October 16, 2026"):
- No FRED (its terms bar commercial use without consent and bar caching; G19). ECST reads NY Fed, Board and BLS directly.
- FXC reads the ECB directly.
- 30Y mortgage is excluded.
- The FRED alias is dropped.

## 3. Open defects and restrictions

- **None known.**
- **Limit:** with the AI dock open at 1440 px, FXC's CAD, AUD and CNY columns scroll sideways under a sticky base column (M4 polish).
- **Limit:** BLS runs without a key and refreshes every 3 hours (G21 for a key).

## 4. Pending approvals

G19–G24 in [PENDING-APPROVALS.md](PENDING-APPROVALS.md):
- G19 FRED consent (optional).
- **G20 FINRA (decides SI)**.
- G21 BLS key.
- G22 IMF.
- G23 Ken French.
- G24 production secrets.

## 5. M2's work: SI, COT, NRG

**Start (disk-light setup, if the app's worktree creation fails again for disk space):**

```bash
cd "/Users/zazu/Desktop/Projects/Stock Filing app"
git fetch origin
git worktree add ".claude/worktrees/markets-m2" -b build/markets-m2 origin/codex/full-workspace
cp -cR ".claude/worktrees/markets-m1/web/node_modules" ".claude/worktrees/markets-m2/web/"   # APFS clone; same lockfile
ln -s "/Users/zazu/Desktop/Projects/Stock Filing app/.venv" ".claude/worktrees/markets-m2/.venv"
grep -E '^(EIA_API_KEY|BLS_API_KEY)=' .env > ".claude/worktrees/markets-m2/.env"   # never print or commit
```

Then `df -h /`: stop heavy work below 1.5 GB free. The `.venv` symlink shows as untracked (`?? .venv`), so commit with explicit paths only. Never edit the main checkout.

**Order:**
1. **SI gate check first** (cheap, decides scope). Re-read FINRA's dataset-specific terms for Equity Short Interest and Reg SHO Daily Short Sale Volume (developer.finra.org catalog pages, and any "API Specific Terms").
   - If nothing authorises display to paying subscribers, keep G20 open, record the reading in the plan's register, and skip SI.
   - In that case `OWN` keeps its Yahoo short-interest block (`web/src/terminal/windows/OWN.tsx` `ShortInterest`, fed by `api/services/market.py`). Do not remove it without a replacement.
   - If SI proceeds: add the `SI` code to `catalog.ts` (no aliases), then make room on the Company page. It is full: six windows on the 24 × 12 grid, so re-lay it out without overlaps. Also update `web/tests/terminal-shell.test.tsx` and `web/e2e/terminal-helpers.ts` `PAGES`. A saved Company layout will not gain SI automatically, because `LATER_PAGES` handles new pages only; users open it with `SI`.
2. **COT** (CFTC Public Reporting Environment, Socrata).
   - Confirm the dataset ids from the catalog at publicreporting.cftc.gov. The research recalled `6dca-aqww` legacy, `72hh-3qpy` disaggregated and `gpe5-46if` TFF; all are unverified.
   - Per contract: net non-commercial (legacy) or managed-money (disaggregated) position, weekly change, 3-year percentile (state the method in the tooltip) and a chart. Acknowledge the CFTC in the footer.
3. **NRG** (EIA API v2, `EIA_API_KEY`). Weekly crude, gasoline and distillate inventories vs the 5-year range: the same week of year over the prior five years, excluding the current year. Also production, and WTI, Brent and Henry Hub spot. Cite "Source: U.S. Energy Information Administration" with the release date. Production needs G24.

**Reuse M1's plumbing (do not rediscover):**
- **Reader:** `api/services/public_source.read(publisher, label, url, *, params, json_body, max_bytes, deadline, accept)` raises `SourceError` with a safe message. Never put a key in a message or a `source_url`; pass keys in `params`, which are never echoed.
- **Cache:** `api/services/public_cache.LastGoodCache(ttl, max_age, retry_after, maxsize)`, used as `.get(key, load)`, gives `Outcome(value, stored_at, stale, error, expired)`. Include `public_data.is_demo()` in every key. The `tests/api` conftest clears all caches between tests.
- **Data helpers:** `api/services/public_data` provides:
  - `provenance(sources, label=, units=, as_of=, retrieved_at=, stale=, error=, withdrawn_as_of=, quiet_after_days=, today=)`, which builds the one-line states;
  - `today()` (frozen at 2026-10-16 in demo), `is_demo()`, `sample("publisher/file")`, `months_back`, `range_start` and `weekly`.
- **Samples:** under `api/markets_samples/<publisher>/`. They ship in the image (`tests/` does not), so keep them under about 150 KB each.
- **Schemas and routes:** schemas go in `api/markets_schemas.py` (`SourceRef`, `Provenance`, `SeriesOut`, `MarketRange`); routes in `api/routes/macro.py` under `/api/macro/...`. Never put "fred" or "fed" in a path.
- **API types:** after any API change run `.venv/bin/python -m api.openapi > web/openapi.json && npm --prefix web run types`. `web/openapi.json` is git-ignored; commit `web/src/api/types.ts`.
- **Web hooks:** in `web/src/api/markets.ts`, add yours with `useMacro`.
- **Window kit** (`web/src/terminal/windows/marketKit.tsx`): `fmt`, `signed`, `Change`, `StateLine`, `MarketFooter` (source links, as of, units, Notices), `LineChart`, `RangeSeg`, `rangeKey` (keys 1 3 Y 5 X), `moveFocus` (arrows; `data-cell` and `data-skip`). Styles are in `windowsM.css`; the `wm-pin` class keeps the footer in view.
- **Registry:** NRG and COT are already in `catalog.ts` (aliases EIA, OIL; CFTC) with `slice: "M2"`, and render `WindowPlaceholder` in `registry.tsx`. Replace those two entries.
- **Tests to copy:** `tests/api/test_markets_*.py` (fake `read` built from the samples, `public_data.is_demo` patched), `web/tests/terminal-windows-markets.test.tsx` (`vi.hoisted` hook mocks with fixtures generated from the demo API into `web/tests/fixtures/markets/`), and `web/e2e/macro-page.spec.ts`.
- **Live evidence:**
  ```bash
  cd web && npm run build && LIVE_SHOT_ENV_FILE="/Users/zazu/Desktop/Projects/Stock Filing app/.env" npx playwright test -c playwright.live-shot.config.ts
  ```
  This serves live mode on :8541 with no database. Add your windows to `web/e2e-live-shot/macro.spec.ts` and set `LIVE_SHOT_OUT` to your folder.

**Commands:**
- Python: `.venv/bin/python -m pytest tests/api/test_markets_*.py -q`. The full suite needs a test `SEC_USER_AGENT`.
- Web: `cd web && npx tsc --noEmit -p . && npx vitest run`.
- e2e: `cd web && npm run build && PYTHON=../.venv/bin/python npx playwright test e2e/macro-page.spec.ts e2e/terminal-a11y.spec.ts e2e/terminal-pages.spec.ts e2e/terminal-shell.spec.ts e2e/terminal-mobile.spec.ts`.
- CI takes about 19 minutes per push.

**Gotchas M1 hit:**
- zsh does not split `$VAR` into paths; use arrays (`P=(a b); git add "${P[@]}"`).
- The in-app preview reads the main checkout's `.claude/launch.json`, which must not be edited. Use the live-shot config.
- Live mode refuses to start without `DATABASE_URL` and a real `SEC_USER_AGENT`. The live-shot config handles both without a database.
- axe `link-in-text-block`: links in a footer line need an underline.
- After Enter replaces a list with a chart, move focus into the window (ECST and GC do this), or the range keys stop working.
- New global windows go in `GLOBAL_FUNCTIONS` in `web/e2e/terminal-helpers.ts`.
- **Never use the user's email address** in a User-Agent or anywhere else. M1 did this once with sec.gov; see the progress file.

**Merge:** after CI is green on `build/markets-m2`, fast-forward `codex/full-workspace` (`git push origin HEAD:codex/full-workspace`, never force). Never deploy.

**End:** write `MARKETS-M3-HANDOFF.md` and propose the M3 session.

## 6. Final state at hand-off

- **CI:** green at c4839c4 (run 38860492561, 18m22s, 224 e2e passed). The earlier run at f57b351 failed only on axe `link-in-text-block`, which 9a1a5a9 fixed.
- **Merge:** `codex/full-workspace` was fast-forwarded cdbd03b → c4839c4. This handoff's docs commit follows on both branches.
- **Goal progress:** milestones `markets-plan`, `markets-gc`, `markets-ecst` and `markets-fxc` are checked on goal item 3. `markets-macro-page` waits for M4. The checklist snapshot is **2026-10-16T06:37:46Z**.
- **Deployed:** nothing. Production is unchanged.
- **Disk:** 2.2 GB free at 06:25Z. M1's files use about 6 MB; the drop since the start came from other sessions' temp folders, which were left alone.
- **Node modules:** if `.claude/worktrees/markets-m1` has been cleaned up, clone `web/node_modules` from any worktree on the same `web/package-lock.json`, or run `npm ci` (about 400 MB) if disk allows.
