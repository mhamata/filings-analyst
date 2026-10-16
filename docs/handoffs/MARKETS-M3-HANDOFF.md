# Markets M3 handoff (from M2, 2026-10-16)

The shared brief is [the Markets build plan](../MARKETS-BUILD-PLAN.md): window specs, design rules, licence register, session map and acceptance evidence. Read it first, then [AUTONOMOUS-BUILD-SESSIONS.md](../AUTONOMOUS-BUILD-SESSIONS.md) for the protocol. M2's slice log is [MARKETS-M2-PROGRESS.md](MARKETS-M2-PROGRESS.md); M1's brief, with the shared plumbing, is [MARKETS-M2-HANDOFF.md](MARKETS-M2-HANDOFF.md) §5.

## 1. What M2 owned

| Item | Status | Evidence |
|---|---|---|
| SI (FINRA short interest) | **Skipped: gate G20 stays open.** OWN keeps its Yahoo short-interest block | FINRA "Specific Terms for Equity Data" read 2026-10-16: §2.2 non-commercial use only, §2.3(b) no fee for the data; plan §5.5, [PENDING-APPROVALS.md](PENDING-APPROVALS.md) G20 |
| COT (CFTC Commitments of Traders) | Complete (CI below) | 35 contracts in six groups; dataset ids confirmed; `tests/api/test_markets_cot.py`; live [cot-live.png](markets-m2/cot-live.png), [cot-10y-5y-live.png](markets-m2/cot-10y-5y-live.png) |
| NRG (EIA petroleum) | **Complete except gate G25** (spot prices) | Stocks and production vs the 5-year range, with the EIA release date; `tests/api/test_markets_energy.py`; live [nrg-live.png](markets-m2/nrg-live.png), [nrg-crude-1y-live.png](markets-m2/nrg-crude-1y-live.png), degraded state [nrg-live-eia-timeout.png](markets-m2/nrg-live-eia-timeout.png) |
| Macro page | NRG and COT replace their placeholders; only WMAC keeps one | [macro-live-dark.png](markets-m2/macro-live-dark.png), [macro-live-light.png](markets-m2/macro-live-light.png); axe e2e in both themes |

**CI:** see §6.

## 2. What changed (newest first)

All commits are on `build/markets-m2`. Nothing is deployed.
- 83e421f: COT and NRG windows, hooks, vitest, Macro e2e, live-shot config (market keys passed from the env file, never printed).
- 261fc51: EIA reads split into a stable six-year query and an hourly six-week query; the release page gets its own slots, thread and a 15 s read limit (`public_source.read` gained optional `read_timeout`, default unchanged); COT market names and short labels.
- 2129749: progress log.
- 8f93a6e: `/api/macro/energy` and `/api/macro/energy/history`.
- 2c8e945: `/api/macro/cot` and `/api/macro/cot/history`.
- e8effe3: G20 reading, CFTC ids, G25.

## 3. Open defects and restrictions

- **No known defects.**
- **Limit, EIA API:** it now and then answers a new long query slowly (up to 25 s) and served a cached pre-release answer for one fixed query a day after the release (2026-10-16). NRG reads the last 42 days with a query that changes every hour. When one of its four reads fails, the window keeps its numbers and shows the reason on one amber line ([example](markets-m2/nrg-live-eia-timeout.png)). If EIA's page shows a release more than ten days after the data's week, an amber "EIA answer predates its … release" line appears.
- **Limit, EIA website:** `www.eia.gov` took 8–10 s per page on 2026-10-16. The release date therefore appears from the second NRG request after a server start (the first answer does not wait for it).
- **Limit, COT:** % OI shows only when the window is at least 400 px wide; the row tooltip always has it.
- Carried from M1: FXC's right columns scroll sideways beside the AI dock at 1440 px (M4 polish).

## 4. Pending approvals

G19–G25 in [PENDING-APPROVALS.md](PENDING-APPROVALS.md). New or changed in M2:
- **G20 FINRA:** still open, with M2's reading of the equity terms.
- **G25 EIA spot prices (new):** WTI, Brent and Henry Hub come from Refinitiv (LSEG). The reader takes any EIA series, so they are a catalog entry and three rows away.
- G24 (production secrets) now covers a working NRG: `EIA_API_KEY` must be set in production or NRG shows its unavailable line.

## 5. M3's work: WMAC, FACT, G studies

**Start (disk-light setup).** The app's own worktree creation failed for disk space in M1 and M2 (about 2.2 GB free on 2026-10-16). Use the same setup:

```bash
cd "/Users/zazu/Desktop/Projects/Stock Filing app"
git fetch origin
git worktree add ".claude/worktrees/markets-m3" -b build/markets-m3 origin/codex/full-workspace
cp -cR ".claude/worktrees/markets-m2/web/node_modules" ".claude/worktrees/markets-m3/web/"   # APFS clone; same lockfile
ln -s "/Users/zazu/Desktop/Projects/Stock Filing app/.venv" ".claude/worktrees/markets-m3/.venv"
grep -E '^(EIA_API_KEY|BLS_API_KEY)=' .env > ".claude/worktrees/markets-m3/.env"   # never print or commit
git -C ".claude/worktrees/markets-m3" branch --unset-upstream   # so a bare push never targets codex/full-workspace
```

Then move the session into that folder (`change_directory`). Check `df -h /`: stop heavy work below 1.5 GB free. `.venv` shows as untracked, so commit with explicit paths only. Never edit the main checkout.

**Order:**
1. **G studies** (no licence question; accepted by the user on 2026-10-16): SMA 20/50/200, Wilder RSI 14 and MACD (12, 26, 9) toggles inside `G`, computed in the browser from the `{date, close}` bars `G` already loads. The study module must not import the price source; add a test that proves it. Unit tests use hand-computed values.
2. **WMAC** (plan §5.7): World Bank first (CC BY 4.0; check each indicator's source note, because some World Bank series republish IMF or private data). Read OECD's terms in the in-app browser (WebFetch got 403 in M1). The IMF is gate G22. Each cell carries its own period and source; never mix vintages silently. The Macro page slot is `WMAC` (16,7,8,5), about 300 px wide beside the AI dock, so design for that width (M2's first live screenshots clipped columns at it).
3. **FACT** (plan §5.8, gate G23): build behind a switch that is off by default, against recorded fixtures, or record why it was skipped.

**Reuse (do not rediscover):**
- Plumbing as in [MARKETS-M2-HANDOFF.md](MARKETS-M2-HANDOFF.md) §5: `public_source.read` (now with optional `read_timeout`; three connection slots per publisher name, a 4 s wait for a slot, so give a second host its own publisher name), `public_cache.LastGoodCache`, `public_data.provenance`, `markets_schemas`, `/api/macro` routes, `marketKit`, `useMacro`.
- M2's patterns: `api/services/cot.py` (one Socrata query per group, recorded per-group samples under 150 KB) and `api/services/energy.py` (stable long query plus hourly recent query, parallel reads, release page off the request path). Window patterns: `COT.tsx` and `NRG.tsx` (table, Enter opens the chart, Back returns focus to the row, range keys only in the chart).
- Fixtures: generate them from the services in demo mode (`model_dump(mode="json")`) into `web/tests/fixtures/markets/`.
- Live evidence: `cd web && npm run build && LIVE_SHOT_OUT=../docs/handoffs/markets-m3 LIVE_SHOT_ENV_FILE="/Users/zazu/Desktop/Projects/Stock Filing app/.env" npx playwright test -c playwright.live-shot.config.ts`. Do **not** set `PYTHON` to a relative path: the server starts from the repo root and exits 127. Add WMAC to `web/e2e-live-shot/macro.spec.ts`.
- e2e selectors: `getByRole("button", { name: "MAX" })` also matches a window's "Maximize" button; use `exact: true`.

**Commands:** as in the M2 handoff. The full Python suite: `SEC_USER_AGENT="FilingsAnalyst tests ci@filingsanalyst.test" .venv/bin/python -m pytest tests --ignore=tests/integration -q` (7,047 passed on 2026-10-16). CI also runs `npm run lint` (tsc), the full e2e suite and a Docker build; it takes about 19 minutes.

**Merge:** after CI is green on `build/markets-m3`, fast-forward `codex/full-workspace` (`git push origin HEAD:codex/full-workspace`, never force). Never deploy.

**End:** write `MARKETS-M4-HANDOFF.md` and propose the M4 session.

## 6. Final state at hand-off

- **CI:** green at 83e421f (run 38907530446, about 13 minutes): test (7,091 passed), python-shadow (7,008 passed), web, e2e (227 passed), image and rust. Earlier pushes e8effe3 and 8f93a6e were green too.
- **Merge:** `codex/full-workspace` was fast-forwarded ba45e1c → 83e421f. The evidence and this handoff's docs commits follow on both branches.
- **Goal progress:** milestones `markets-cot` and `markets-nrg` are checked on goal item 3. `markets-si` stays open (G20); the new `markets-nrg-spot` is open (G25); `markets-macro-page` waits for M4. The checklist snapshot is **2026-10-16T13:38:22Z**.
- **Deployed:** nothing. Production is unchanged.
- **Disk:** 2.2 GB free at 13:25Z. M2's files use about 2 MB (samples, fixtures, screenshots).
