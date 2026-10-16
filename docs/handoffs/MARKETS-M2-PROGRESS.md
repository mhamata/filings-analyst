# Markets M2 progress

Session M2 of the Markets chain ([plan](../MARKETS-BUILD-PLAN.md), brief [MARKETS-M2-HANDOFF.md](MARKETS-M2-HANDOFF.md)). Branch `build/markets-m2` in `.claude/worktrees/markets-m2`, cut from `origin/codex/full-workspace` @ ba45e1c (disk-light setup: `web/node_modules` APFS-cloned from markets-m1, `.venv` symlinked, `EIA_API_KEY` only in a git-ignored `.env`; no `BLS_API_KEY` exists). Re-read this file after any context summary.

## Slices

| # | Slice | Status | Evidence | Commit |
|---|---|---|---|---|
| 0 | SI gate check (FINRA terms), CFTC dataset ids, EIA licence check | verified (docs) | plan §5.4–5.6 and §7; G20 reading and new G25 in [PENDING-APPROVALS.md](PENDING-APPROVALS.md) | e8effe3 |
| 1 | COT backend: CFTC reader, percentile maths, `/api/macro/cot` routes | verified locally | 34 tests (`tests/api/test_markets_cot.py`) plus route tests; six group samples recorded live 2026-10-16 (39–78 KB) | 2c8e945 |
| 2 | NRG backend: EIA reader, 5-year range maths, `/api/macro/energy` routes | verified locally | 31 tests (`tests/api/test_markets_energy.py`); 177 markets API tests pass; samples recorded live (stocks 81 KB, production 27 KB) | 8f93a6e |
| 3 | COT and NRG windows, tests, e2e, live screenshots | planned | | |
| 4 | CI green, fast-forward, goal milestones, M3 handoff | planned | | |

## Decisions and findings (2026-10-16)

- **SI skipped; G20 stays open; OWN unchanged.** FINRA's "Specific Terms for Equity Data" (updated 2022-12-20) cover the `otcMarket` group (Equity Short Interest, Reg SHO daily). They allow redistribution to end users with FINRA named, but §2.2 limits use to "non-commercial personal or professional use", §2.3(b) forbids charging end users any fee for the data (bundling only with no incremental fee), and access needs FINRA Query API credentials. Not a clear right for a paid product.
- **CFTC dataset ids confirmed** from `publicreporting.cftc.gov/api/views/<id>.json`: `6dca-aqww` Legacy - Futures Only, `72hh-3qpy` Disaggregated - Futures Only, `gpe5-46if` TFF - Futures Only. The latest report on 2026-10-16 is dated 2026-10-06. All 35 chosen contract codes return rows for that date.
- **COT positions:** Legacy non-commercial for rates, FX and equity index; Disaggregated managed money for energy, metals and grains. One Socrata query per group (at most 8 contracts, about 37 months), so a group reads only what it shows and each recorded sample stays under 150 KB.
- **NRG spot prices gated (new G25).** EIA's spot tables cite "Refinitiv, an LSEG business"; EIA's reuse page treats material "licensed by private ... companies" as protected. NRG shows EIA survey data only: crude (ex SPR, `WCESTUS1`), gasoline (`WGTSTUS1`) and distillate (`WDISTUS1`) stocks, and crude field production (`WCRFPUS2`), each against its 5-year range.
- **EIA release date:** read from the "Release Date: MM/DD/YYYY" line of `eia.gov/dnav/pet/pet_stoc_wstk_dcu_nus_w.htm` (static HTML; the WPSR landing page fills its date by script). On 2026-10-16 it read 10/15/2026, the Columbus Day Thursday release for the week ending 2026-10-09.
- **EIA API flakiness:** the first stocks request returned HTTP 504; the retry answered in 1.4 s. The cache's retry window and last-good state cover this.

- **Hand checks (2026-10-16):** 10Y T-note non-commercial net −896,481 = 686,494 − 1,582,975 (CFTC row for 2026-10-06), Δ1W +4,134. Crude ex SPR 415.577 M bbl, Δ1W −8.557, matching EIA's own WPSR table 1 for the week ending 2026-10-09; its 5-year average 426.926 = mean of the weeks ending 2025-10-10, 2024-10-11, 2023-10-06, 2022-10-07, 2021-10-08.
- **EIA API caching quirk (2026-10-16):** the same production query sent with percent-encoded brackets (as Python `requests` sends it) returned data through 2026-10-02, while the literal-bracket form returned 2026-10-09; both said `X-Cache: MISS`. A query EIA had not seen before was current but sometimes took 6–25 s. The service therefore sends a row cap (`length`) that changes every hour, retries once on a timeout or 5xx, reads both routes and the release page in parallel, and flags "EIA answer predates its <date> release" when the page shows a release more than ten days after the data's week.
- **EIA website slowness:** `www.eia.gov` pages took 8–10 s to first byte at 08:45 ET (the reader's read limit is 8 s), while the API stayed fast. A failed release-date read is retried after 30 minutes and the window simply omits "released".

## Next step

Slice 3: COT and NRG windows in `web/src/terminal/windows/` (hooks in `web/src/api/markets.ts`, registry entries, vitest, e2e, live screenshots).
