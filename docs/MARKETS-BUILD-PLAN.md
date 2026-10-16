# Markets build plan (M1–M4)

Written 2026-10-16 by Session M1. This is the shared brief for the autonomous "Markets" chain (M1–M4). It follows [the autonomous build protocol](AUTONOMOUS-BUILD-SESSIONS.md), whose gates still apply. Status words follow AGENTS.md: **planned**, **implemented**, **verified** (tests and a live check on this Mac), **deployed** (nothing here is deployed).

## 1. Client outcome

A client opens the **Macro** page (or types a function code) and reads rates, the Treasury curve, FX, energy, positioning and world macro in seconds. Every number has its source, as-of date and units on one footer line. Nothing comes from an unlicensed feed, and nothing stale is shown as current.

The chain replaces dependence on Yahoo (unlicensed for paying clients) for macro context. It does **not** replace Yahoo price bars in `G`. Paid vendors (Intrinio, Massive) and live exchange data are out of scope.

## 2. Source decisions made in M1 (deviations from the 2026-10-16 brief)

Primary terms pages were read on 2026-10-16. Research notes: `side-session-notes/…/licence-register-research.md` (outside the repo).

| Brief said | M1 decision | Why |
|---|---|---|
| ECST from the FRED API | **ECST reads the primary publishers**: NY Fed Markets API (EFFR, target range, SOFR), Federal Reserve Board Data Download (prime, M2) and the BLS public API (CPI, core CPI, unemployment, payrolls). FRED is not called. | FRED's full terms (fred.stlouisfed.org/legal, Prohibitions j and p, API prohibition l) bar "any commercial use without the prior written consent of the Bank" and bar storing or caching FRED content. A paid product on FRED would repeat the Yahoo problem. The primary publishers allow business use with attribution. Gate **G19** records the option of asking St. Louis Fed for consent. |
| ECST alias `FRED` | **Dropped.** Aliases are `RATES` only. | The product no longer uses FRED, and FRED® is a registered mark. |
| 30Y mortgage tile | **Excluded.** | The only free series (Freddie Mac PMMS) is "Copyright … Freddie Mac. Reprinted with permission"; Freddie Mac's terms forbid display without a licence. |
| FXC from Frankfurter | **FXC reads the ECB Data Portal directly** (`data-api.ecb.europa.eu`, dataset EXR). | Frankfurter v1 is deprecated, and v2 blends 104 central banks, which would mix sources. ECB direct keeps one publisher and one licence. |
| goal-progress: one item per product | **One milestone per product under goal item 3** (source coverage). | `scripts/render_goal_progress.py` enforces exactly 15 goal items. A product is a verified milestone, not a new goal. |

## 3. Design rules (every window)

- **Numbers first.** Labels are 3 words or fewer. Definitions go in tooltips (`title`). No prose paragraphs.
- **One footer line:** source · as-of date · units, with a source link (`↗`). Required notices go on the same line or one more line, never a paragraph.
- **Colour only for up and down moves** (`--up`, `--down`). Amber (`--warn`) only for stale or warning states. One indigo accent (`--accent`) for the selected series. Geist for UI, Geist Mono with tabular numerals for data.
- **Units:** yields and rates in %, their changes in **bp**; other percentages (CPI YoY, unemployment) change in **pp**; levels change in **%**. Every column header names its unit.
- **Keyboard:** single keys switch ranges inside a focused window: `1` = 1M, `3` = 3M, `Y` = 1Y, `5` = 5Y, `X` = MAX. Arrow keys move through table rows and grid cells. `Enter` selects the focused row or cell for the chart. Keys never fire while typing in an input.
- **Unavailable state is one line:** `Treasury feed unavailable · last good 2026-10-15`.
- **Stale state:** when a refresh fails but a previous good read exists, the data stays with an amber line `Stale · source unavailable since 06:10 ET · last good 2026-10-15`. Beyond the source's maximum age the numbers are withdrawn and only the unavailable line shows.
- **Never mix sources silently.** A window that combines sources (ECST) labels each tile's publisher. Derived numbers (FX crosses, spreads, YoY) say so in the tooltip.
- **Demo mode** (`APP_MODE=demo`, used by the e2e suite) serves recorded fixtures labelled `DEMO · recorded 2026-10-16 sample`, never as current data.
- **Theme:** form controls set explicit colours from the terminal tokens, or Linux CI fails axe in the dark theme.
- **Not Godel:** no amber-on-black, no all-monospace, no boxed ASCII look. Information architecture borrows from Bloomberg and Godel (function codes, dense windows, keyboard flow) inside the approved v3 visual language.

## 4. Function codes and pages

Existing codes, aliases, page words, options and commands were checked in `web/src/terminal/catalog.ts` on 2026-10-16. No new word collides with them.

| Code | Aliases | Title | Session | Shadows a live ticker? |
|---|---|---|---|---|
| `GC` | `YC`, `UST` | Treasury curve | M1 | no |
| `ECST` | `RATES` | Rates & macro | M1 | no |
| `FXC` | `FX` | FX cross rates | M1 | **FXC** (Invesco CurrencyShares CAD) |
| `COT` | `CFTC` | Futures positioning | M2 | no |
| `SI` | — | Short interest | M2 (gate G20) | **SI** (Shoulder Innovations) |
| `NRG` | `EIA`, `OIL` | Energy | M2 | **NRG** (NRG Energy) |
| `WMAC` | `INTL` | World macro | M3 | no |
| `FACT` | `FF` | Factor returns | M3 (gate G23) | **FACT** (FACT II Acquisition), **FF** (FutureFuel) |
| `ETF` | — | Fund holdings | M4 | no |
| page `MACRO` | `MAC` | Macro page | M1 shell | **MAC** (Macerich) |

A reserved word never means a ticker; the existing `$` prefix forces one (`$NRG`, `$MAC`), as it already does for `W` (Wayfair) and `G` (Genpact). The help sheet states this.

The **Macro** page (`Alt+6`) default layout on the 24 × 12 grid: `GC` (0,0,9,6) · `ECST` (9,0,8,6) · `FXC` (17,0,7,6) · `NRG` (0,6,8,6) · `COT` (8,6,8,6) · `WMAC` (16,6,8,6). Codes whose session has not landed render the standard placeholder that names their session. `SI` joins the Company page in M2.

All Macro windows are `global: true, single: true` (one per page, not bound to an issuer).

## 5. Window specs

### 5.1 GC — Treasury curve (M1)

- **Curve chart:** par yield curve today vs 1W, 1M and 1Y ago (nearest observation on or before each date; the legend shows the actual dates). Tenors on a maturity axis, labels 1M … 30Y.
- **Tenor table:** 1M, 1.5M, 2M, 3M, 4M, 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y, 30Y. Columns: Yield %, Δ1D bp, Δ1W bp, Δ1M bp. Arrow keys move rows; `Enter` charts that tenor's history.
- **Spreads:** 2s10s and 3m10y in bp, with Δ1D, Δ1W, Δ1M.
- **Auctions tab:** last 30 completed auctions: date, security (term, type), high yield (bills: investment rate; FRNs: discount margin; TIPS: real yield), bid-to-cover, offering size.
- **History:** selected tenor or spread, ranges 1M 3M 1Y 5Y MAX (keys).
- **Sources:** daily par yield curve CSV (home.treasury.gov `daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve`), one file per year, about 16 KB; FiscalData `v1/accounting/od/auctions_query`.
- **Footer:** `U.S. Treasury · par yields as of 2026-10-15 · % / bp · indicative quotes ↗`.

### 5.2 ECST — Rates & macro tiles (M1)

Tiles show label, last value, change, sparkline (about 1Y) and observation date. Clicking or `Enter` on a tile opens its full chart (ranges 1Y 5Y MAX).

| Tile | Publisher | Series | Value | Change |
|---|---|---|---|---|
| EFFR | NY Fed | EFFR | % | bp vs prior day |
| Fed target | NY Fed | EFFR target range | lower–upper % | bp vs prior change |
| SOFR | NY Fed | SOFR | % | bp vs prior day |
| Prime | Fed Board H.15 | RIFSPBLP_N.WW (weekly avg) | % | bp vs prior week |
| M2 YoY | Fed Board H.6 | M2.M (SA) | YoY % (derived) | pp vs prior month |
| CPI YoY | BLS | CUSR0000SA0 | YoY % (derived) | pp vs prior month |
| Core CPI YoY | BLS | CUSR0000SA0L1E | YoY % (derived) | pp vs prior month |
| Jobless rate | BLS | LNS14000000 (unemployment rate) | % | pp vs prior month |
| Payrolls Δ | BLS | CES0000000001 | monthly change, thousands (derived) | prior month's change |

Excluded: 30Y mortgage (Freddie Mac copyright), anything from S&P, Dow Jones, ICE BofA, Cboe, University of Michigan, Optimal Blue or other private owners. GDP and PCE need a BEA key (an account gate); they arrive through WMAC (M3) from licence-clean sources instead.

### 5.3 FXC — FX cross rates (M1)

- **Grid:** 8 × 8 matrix of USD, EUR, JPY, GBP, CHF, CAD, AUD, CNY. Cell = units of the column currency per 1 row currency. View toggle: Rate · Δ1D % · Δ1M % (keys `R`, `D`, `M`). Arrow keys move cells; `Enter` charts the pair.
- **History chart:** selected pair, ranges 1M 3M 1Y 5Y MAX (MAX uses ECB monthly averages, labelled).
- **Label:** "daily reference rates". Crosses other than EUR/x are derived from the ECB's EUR rates (tooltip).
- **Footer:** `ECB euro reference rates · 2026-10-15 · free from the ECB · information only ↗`.

### 5.4 COT — Futures positioning (M2)

Per contract: net non-commercial (legacy) or managed-money (disaggregated) position, weekly change, 3-year percentile, and a net-position chart. Contract picker by group (rates, FX, equity index, energy, metals, grains). Source: CFTC Public Reporting Environment (Socrata). Dataset ids **confirmed by M2 on 2026-10-16** from the PRE view metadata (`publicreporting.cftc.gov/api/views/<id>.json`): `6dca-aqww` "Legacy - Futures Only", `72hh-3qpy` "Disaggregated - Futures Only", `gpe5-46if` "TFF - Futures Only". Rates, FX and equity index use Legacy non-commercial; energy, metals and grains use Disaggregated managed money. The 35 contract codes were checked against the 2026-10-06 report.

### 5.5 SI — Short interest (M2, gate G20)

Short shares, days to cover, change vs prior report, 1-year history, daily short-sale volume ratio, linked to the issuer group, replacing the Yahoo short-interest row in `OWN`. **The FINRA terms read on 2026-10-16 give no standing right to show these datasets to paying subscribers** (API terms 3.3(a), 3.6; finra.org terms limit content to non-commercial use). M2 must re-read the dataset-specific terms; if they do not authorise display, keep G20 open and skip SI, as the brief instructs.

**M2 reading (2026-10-16): G20 stays open; SI skipped; OWN unchanged.** FINRA's "Specific Terms for Equity Data" (developer.finra.org, last updated 2022-12-20) cover all datasets in the `otcMarket` group, which holds Equity Short Interest and Reg SHO daily volume. They allow redistribution to end users (§2.3) with FINRA named as owner and source, but: use is "only for Developer's non-commercial personal or professional use" (§2.2); the developer "may not charge or collect from an End User any fee for such End User's receipt and use of the Equity Data", and bundling is allowed only with "no additional or incremental fee" (§2.3(b)); and access needs FINRA Query API credentials (Public, Firm or Organization), an account step. Showing the data inside a paid research product is therefore not clearly authorised.

### 5.6 NRG — Energy (M2)

Crude, gasoline and distillate inventories vs the 5-year range (weekly); US crude production; WTI, Brent and Henry Hub spot. Source: EIA API v2 (key `EIA_API_KEY` in the git-ignored `.env`; production secret is gate G24). Footer cites "Source: U.S. Energy Information Administration" with the release date.

**M2 finding (2026-10-16): spot prices are gated (G25).** EIA's spot-price tables name their source as "Refinitiv, an LSEG business" (petroleum spot and the Henry Hub spot), and EIA's reuse page says information "licensed by private ... companies" may be protected and needs the owner's permission beyond fair use. NRG therefore ships EIA's own survey data only: crude, gasoline and distillate stocks vs the 5-year range, and crude production. The reader takes any EIA series, so WTI (`RWTC`), Brent (`RBRTE`) and Henry Hub (`RNGWHHD`) are a catalog entry and three rows away once G25 clears. The release date comes from the "Release Date:" line of EIA's weekly stocks page.

### 5.7 WMAC — World macro (M3)

Country grid (G7 plus CN, IN, BR, AU, KR, MX, ZA, EA): GDP growth, CPI, unemployment, policy rate, 10Y yield, each cell dated. Sources: World Bank (CC BY 4.0, per-indicator source check) and OECD if its terms page confirms CC BY 4.0 (M3 reads it in the in-app browser; WebFetch got 403). **IMF is a gate (G22):** commercial reuse needs written permission. Never mix vintages silently: each cell carries its own period and source.

### 5.8 FACT — Factor returns (M3, gate G23)

Mkt-RF, SMB, HML, RMW, CMA and MOM over 1M, 3M, YTD and 1Y, with a cumulative chart. Source: Kenneth R. French Data Library. **Its page carries only a copyright line and no terms, and the returns derive from CRSP.** M3 implements against recorded fixtures behind a disabled-by-default switch, and keeps G23 open until written permission exists. If M3 judges that wasted work, it records that and skips.

### 5.9 G studies (M3)

SMA 20/50/200, RSI 14 and MACD (12, 26, 9) toggles inside `G`, computed in the browser from the bars `G` already loads. The study code takes plain `{date, close}` arrays and never imports the price source, so a licensed feed can replace Yahoo later. `G` keeps its existing source label. Accepted by the user on 2026-10-16.

### 5.10 OWN 13F tab and ETF window (M4)

- **OWN 13F holders:** from the SEC Form 13F structured data sets (quarterly zips, 35–96 MB).
- **ETF / fund holdings:** from SEC Form N-PORT data sets (440–690 MB per quarter).
- **Disk bound:** never store a whole N-PORT zip. Read the zip's central directory with HTTP range requests and stream only the needed members (submission, registrant, holdings) through a filter that keeps the tracked funds and issuers. The working set must stay under 500 MB, and the step stops if free disk falls below 1.5 GB.
- **SEC fair access:** at most 10 requests per second, with a User-Agent built from the app's configured `SEC_USER_AGENT` (never a personal address). Footer cites the SEC and states the data is not a substitute for the filings.

## 6. Shared plumbing (M1 builds, M2–M4 reuse)

- **Reader:** `api/services/public_source.py` provides one bounded GET per call. It enforces a byte limit, a connect/read timeout and an overall deadline, sends no redirects, and uses a bounded number of slots per publisher. Errors are sanitised: no key ever appears in a message or a `source_url`. The reader returns the bytes, `retrieved_at`, a display `source_url` and the HTTP status.
- **Last-good cache:** `api/services/public_cache.py` holds a per-key TTL for fresh reads. It keeps the last good parsed result with its timestamp, serves it as **stale** (labelled) while the source fails and the result is younger than the source's maximum age, then withdraws it. Concurrent misses are single-flight. Failures back off (30 s by default, 15 min for BLS to protect its daily quota). It is in memory only; no disk mirror.
- **Provenance schema:** `api/markets_schemas.py` defines `SourceRef` (id, publisher, name, page URL, terms URL, notice) and `Provenance` (sources, as_of, retrieved_at, units, availability, stale, last_good, message, is_synthetic), shared by every endpoint.
- **Routes:** `api/routes/macro.py` under `/api/macro/...`. The path never contains "fred" or "fed". The gateway passes these through uncached (not in `rust/fa-gateway` `classify`), so no Rust build is needed.
- **Fixtures:** `tests/fixtures/markets/<publisher>/…`, recorded on 2026-10-16 and trimmed. One fixture set serves the unit tests and demo mode.
- **Web:** windows live in `web/src/terminal/windows/{GC,ECST,FXC}.tsx`. Shared pieces go in `marketKit.tsx`: footer, unavailable and stale lines, `LineChart` (SVG, hover readout), range-key hook, arrow-key table hook, and bp/pp/% formatters. Styles are in `windowsM.css`. Query hooks are in `web/src/api/markets.ts`. Regenerate `web/src/api/types.ts` once per API change (CI diffs it).

## 7. Licence register

Read 2026-10-16. Not legal advice. "Gate" means the session must not ship display of that data to paying clients until the user has the permission.

| Source | Used by | Terms read | Commercial display | Required notice / attribution | Caching and storage | Key | Verdict |
|---|---|---|---|---|---|---|---|
| U.S. Treasury par yield curve (home.treasury.gov) and Fiscal Data API | GC | fiscaldata.treasury.gov/api-documentation, /about-us; home.treasury.gov interest-rate pages | Yes: data may be used "for non-commercial or commercial purposes" | None required. We cite "U.S. Treasury" and mark par yields as indicative | None stated | No | OK |
| NY Fed reference rates and Markets API | ECST | newyorkfed.org/privacy/termsofuse (updated 2023-06-09) | Yes: licence to "use, copy, and distribute Content for your personal or business purposes" | The terms' templates, filled in (shipped verbatim in `api/services/macro_rates.py`): "The EFFR and SOFR data are subject to the Terms of Use posted at newyorkfed.org. The New York Fed is not responsible for publication of the EFFR and SOFR data by Filings Analyst, does not sanction or endorse any particular republication, and has no liability for your use." · "Filings Analyst is not affiliated with the New York Fed. The New York Fed does not sanction, endorse, or recommend any products or services offered by Filings Analyst." · the DTCC Solutions sentence for SOFR. The non-affiliation line must appear "as prominently as practicable" in materials describing the product (M4 checks the marketing pages) | None stated; automated access allowed if it does not interfere | No | OK with notice |
| Federal Reserve Board (H.15, H.6 data download) | ECST | federalreserve.gov/disclaimer.htm | Yes: "in the public domain and may be copied and distributed without permission" | "Please cite to the Board as the source"; no seal or logo | None stated | No | OK |
| BLS public data API | ECST | bls.gov/developers/termsOfService.htm | Yes (public domain) | Must state "BLS.gov cannot vouch for the data or analyses derived from these data after the data have been retrieved from BLS.gov." and cite the retrieval date | Not stated. Unregistered use has a small daily query quota, so the cache keeps reads to a few per day | Optional (`BLS_API_KEY`; gate G21 to register) | OK with notice |
| ECB euro reference rates (Data Portal) | FXC | ecb.europa.eu/services/disclaimer; reference-rates page | Yes, with conditions | Cite the ECB; tell paying users, on each access, that the rates are available free from the ECB; "The reference rates are published for information purposes only. Using the rates for transaction purposes is strongly discouraged." State derived crosses | None stated | No | OK with notice |
| FRED API | (not used) | fred.stlouisfed.org/docs/api/terms_of_use.html; fred.stlouisfed.org/legal | **No** without the Bank's prior written consent (Prohibition j); no storing or caching (p, API l) | "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis." No FRED in hostnames | Prohibited | Yes (held in `.env`, unused) | **Gate G19** |
| Freddie Mac PMMS | (excluded) | freddiemac.com/terms | No: no display or redistribution without a licence | n/a | Prohibited | n/a | Excluded |
| CFTC COT (Public Reporting Environment) | COT | cftc.gov/WebPolicy; COT page | Yes (public domain) | "Source: U.S. Commodity Futures Trading Commission, Commitments of Traders"; no seal | None stated; Socrata throttling | No | OK |
| FINRA short interest, Reg SHO daily volume | SI | developer.finra.org/finra-api-terms-service; finra.org/terms-of-use; Specific Terms for Equity Data (re-read by M2 2026-10-16: non-commercial use only §2.2, no fee for the data §2.3(b)) | **No standing right found** | FINRA as owner and source (wording in dataset-specific terms) | No bulk copies or databases from the site | OAuth | **Gate G20** |
| EIA API v2 | NRG | eia.gov/about/copyrights_reuse.php; eia.gov/opendata; spot-price source notes (M2 2026-10-16) | Yes (public domain) for EIA survey data (stocks, production); **spot prices are Refinitiv/LSEG-sourced: gate G25** | "Source: U.S. Energy Information Administration (release date)"; no EIA logo | Not addressed; 5,000 rows per request; throttled | Yes (`EIA_API_KEY`) | OK with notice; production secret G24 |
| OECD SDMX API | WMAC | terms page returned 403; must be read in a browser | Unclear (likely CC BY 4.0) | Likely "OECD (year), dataset, URL, accessed date" | Unknown | No | M3 confirms before use |
| IMF DataMapper / SDMX | (WMAC, excluded) | imf.org/en/about/copyright-and-terms | Commercial reuse needs written permission from copyright@imf.org | "Source: International Monetary Fund, database" | Bulk automated download needs permission | No | **Gate G22** |
| World Bank Indicators API | WMAC | data.worldbank.org/summary-terms-of-use | Yes: datasets CC BY 4.0, "commercial or noncommercial purposes at no cost" | "The World Bank: dataset name: data source"; per-indicator third-party check | None | No | OK with attribution |
| Ken French Data Library | FACT | data_library.html | Unclear: copyright line only; CRSP-derived | Cite Fama and French | None stated | No | **Gate G23** |
| SEC Form 13F and N-PORT data sets | OWN, ETF | sec.gov/about/privacy-information; data set pages | Yes: may be "copied or further distributed … without the SEC's permission" | Cite the SEC; not a substitute for filings; no SEC or EDGAR marks in names | None; 10 requests/s, declared User-Agent | No | OK |
| Yahoo price bars | G (existing) | n/a | Not licensed for paying clients (2026-10-16 decision) | existing label kept | n/a | n/a | Unchanged; studies are source-independent |

## 8. Session map

| Session | Builds | Ends with |
|---|---|---|
| **M1** | Phase 0 (this plan, goal milestones). Shared reader, cache and provenance. GC, ECST, FXC. Macro page shell with placeholders for NRG, COT, WMAC. | `docs/handoffs/MARKETS-M2-HANDOFF.md` and the M2 chip |
| **M2** | SI (only if G20 clears; otherwise logged and skipped), COT, NRG. SI on the Company page, replacing OWN's Yahoo short-interest row. | `MARKETS-M3-HANDOFF.md` |
| **M3** | WMAC (World Bank, plus OECD once its terms are confirmed), FACT (switch off until G23), G studies. | `MARKETS-M4-HANDOFF.md` |
| **M4** | OWN 13F tab, ETF holdings window with bounded N-PORT ingestion, Macro page polish, final review and report. | `docs/handoffs/MARKETS-FINAL-REPORT.md` |

Each session: worktree `build/markets-m<n>` from the latest `codex/full-workspace`, progress file `docs/handoffs/MARKETS-M<n>-PROGRESS.md`, gates in `PENDING-APPROVALS.md`, push its branch, fast-forward `codex/full-workspace` only after CI is green, never deploy.

**Disk-light setup** (used by M1 because the app's worktree creation failed for disk space):

```bash
git worktree add ".claude/worktrees/markets-m<n>" -b build/markets-m<n> origin/codex/full-workspace
cp -cR ".claude/worktrees/markets-m1/web/node_modules" ".claude/worktrees/markets-m<n>/web/"   # APFS clone, ~0 bytes
ln -s "/Users/zazu/Desktop/Projects/Stock Filing app/.venv" ".claude/worktrees/markets-m<n>/.venv"
grep -E '^(EIA_API_KEY|BLS_API_KEY)=' .env > ".claude/worktrees/markets-m<n>/.env"   # never print or commit
```

Check `df -h /` before heavy steps; below 1.5 GB free, stop, log, commit and hand off. No Rust builds and no detached processes.

## 9. Acceptance evidence per product

A product's milestone (goal item 3) is checked only when all of its evidence exists.

| Product | Evidence required |
|---|---|
| GC | Parser and calculation unit tests on recorded Treasury fixtures (bp changes, spreads, nearest-date lookups, year boundary, malformed input refused); route tests for fresh, stale and unavailable states; vitest for the window (table keys, range keys, unavailable line); live read on this Mac with a screenshot whose footer shows a current as-of date; axe clean in both themes on the Macro page; CI green. |
| ECST | Unit tests per publisher parser (NY Fed, Board CSV with identifier check, BLS JSON) and the derived values (YoY, payroll change); notice text present; tile state tests; live read screenshot with every tile dated; CI green. |
| FXC | ECB CSV parser tests; cross-rate maths (Decimal, inverse, identity diagonal); change views; grid arrow-key test; live read screenshot; ECB "free from the ECB" and information-only notices visible; CI green. |
| COT | Socrata parser tests with dataset ids confirmed from the catalog; percentile maths; live read screenshot. |
| SI | Either a written licence basis recorded in the register and the same evidence as above, or G20 open with SI skipped and OWN unchanged. |
| NRG | EIA parser tests; 5-year range maths (same week of year, excluding the current year); live read screenshot with the EIA release date. |
| WMAC | Per-source parser tests; per-cell period and source; OECD terms recorded; live read screenshot. |
| FACT | Parser tests on the recorded file; switch off by default; G23 recorded; switch on only after permission. |
| G studies | Indicator unit tests against hand-computed values (SMA, Wilder RSI, MACD), the source-independence test (no import of the price source), toggles in vitest, and a screenshot. |
| OWN 13F / ETF | Bounded ingestion that proves peak disk use stays under the limit (logged), parser tests on a trimmed fixture, a live screenshot, SEC citation, and no personal contact in the User-Agent. |
| Macro page | Default layout test (no overlaps, inside the grid), `Alt+6` and `MACRO`/`MAC` switch, axe dark and light, 390 px check. |

## 10. Gates raised by this plan

See [PENDING-APPROVALS.md](handoffs/PENDING-APPROVALS.md), G19–G25:
- **G19** FRED consent (optional).
- **G20** FINRA licence for SI.
- **G21** BLS registration key (optional).
- **G22** IMF permission.
- **G23** Ken French permission.
- **G24** production secrets for the markets keys.
- **G25** EIA spot prices (Refinitiv/LSEG-sourced) for NRG (raised by M2).
