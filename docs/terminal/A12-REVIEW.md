# A12 review: no client-side financial recomputation, and provenance in the DOM

Reviewed 2026-10-15 in worktree `build-session-2` (read-only; nothing run). Rule under test: `PHASE-3-SPEC.md` A12 and the builder rule "do not recompute financial values client-side", plus the S3.3 bar-move decision. Status words per AGENTS.md: everything below is a code-reading finding, not a verified run.

## Answer first

| Question | Result |
|---|---|
| Financial figures computed in the browser that the server does not supply (class c) | **2**, both inside the hosted classic `PriceChart` that G renders. None in `windows/*.tsx`, `windows/*.ts` or `dock/`. |
| Allowed derived displays (class b) | 5 (ERN next-day move, DES 52-week position bar, VAL days-apart flag, NOTE thesis grading, VAL EV-bridge layout) |
| Provenance gaps (check 1) | 9 fields in DES, VAL, KPI, QM, OWN lack an evidence id and/or an as-of in the DOM. Worst: DES multiples, VAL unselected multiples and peer medians, QM P/E. |
| Ordering (check 2) | **KPI fails**: oldest quarter first, newest hidden when narrow. FA and ERN pass. |

Method: read every file under `web/src/terminal/` (grepped the shell, layout, store, parser and dock for numeric operations; read all 18 window files that carry numbers), then every `features/` and `lib/` helper they import that touches numbers: `features/financials/models.ts`, `features/company-metrics/models.ts`, `features/ownership/models.ts`, `features/watchlist/models.ts`, `features/charts/PriceChart.tsx` and `indicators.ts`, `lib/format.ts`. Server contracts checked in `api/metrics_schemas.py`, `api/schemas.py`, `api/watchlist_schemas.py`, `api/services/company_metrics.py`, `api/services/financial_values.py`.

## Findings table A: violations (class c)

| # | file:line | expression | Problem | Server field that should supply it | Severity |
|---|---|---|---|---|---|
| V1 | `web/src/features/charts/PriceChart.tsx:91` (rendered by `terminal/windows/G.tsx:47`) | `bar.close - bars[selected-1].close` and `(bar.close / bars[selected-1].close - 1) * 100`, shown as "Change vs prior bar" | A move from two bar closes, but the readout (lines 89-90) prints only the selected bar's timestamp and OHLCV. The prior bar's date and close are not shown, so S3.3's condition ("both bar dates and closes shown") is not met. Visible in the default G view. | No per-bar change field exists (bars carry OHLCV only). Fix in the component: print the prior bar's date and close beside the change (satisfies S3.3), or hide the row when `compact` is set by the terminal. | Medium |
| V2 | `PriceChart.tsx:59-60` (`volume: sma(bars.map(b => b.volume), 20)`), drawn at `:136-138`, read out at `:154-155` as "Volume SMA 20"; reached from `G.tsx:32,47` when the window is 330px or taller | 20-bar simple average of volume computed in the browser, inputs not listed | A computed market statistic with no stated inputs. Not one of the A12 named figures, but it is a derived number the server does not supply to this window. | `StatsOut.volume_context` (`api/schemas.py:230-241`: `average`, `current`, `relative`, `session_date`, `from_date`, `to_date`, `sessions`) on `GET /api/market/{t}/stats`. The web client already types it (`api/models.ts:168`) and the classic `MarketOverview.tsx:38` shows it; G does not. | Low |

Not violations but noted: `indicators.ts` (SMA, EMA, Bollinger, RSI, MACD, VWAP) is computed eagerly at `PriceChart.tsx:59` but never displayed in G, which passes only `["volume"]` or `[]` (`G.tsx:47`). If a later slice exposes indicator toggles in G, each one becomes a class (c) item.

## Findings table B: allowed derived displays (class b)

| # | file:line | expression | Why allowed | Remaining caveat |
|---|---|---|---|---|
| B1 | `windows/marketMove.ts:38`, shown at `ERN.tsx:57-75` | `reaction.close / base.close - 1` | S3.3 decision: both bar dates and both closes are printed (`ERN.tsx:72`, repeated in the title at `:70`); only computed when a source states the release session (`marketMove.ts:19-21`); refuses a reaction session that has not closed (`:37`). | Closes print at 2 decimals (`perShare`) while the move uses unrounded closes, so a reader may be 0.01 off when recomputing. The server already computes dated start/end price returns for `PerformanceRow` (`api/metrics_schemas.py:145-156`); an earnings-reaction row there would remove the client computation. Optional. |
| B2 | `DES.tsx:80` | `(range.value - range.low) / (range.high - range.low) * 100`, clamped 0-100 | Bar position from the server's 52-week `low`, `high` and `value` (`api/schemas.py:216-221`); the element is `aria-hidden`, no number is shown, and the low, high and "as of" are printed (`DES.tsx:82,84`). | None. |
| B3 | `VAL.tsx:66-75` (flag at `:90`), `sharedB.tsx:222-228` | `Math.abs(daysBetween(balanceDate, observedDate))` | Date arithmetic on two server dates, both printed in the pill title. Not a financial value. `STALE_DAYS = 60` is a display threshold. | None. |
| B4 | `thesis.ts:77-80` | `value >= threshold / 100`, `(value * 100).toFixed(2)` | Compares a server value to the user's own threshold; prints the value, period and evidence id (`NOTE.tsx:82-84`). No new financial value. | It picks the comparison unit from the metric key (`%` vs `pp` vs `$`), not from the server `unit`. Correct today (`financial_values.py:506` makes percent-display rows "pp", `fa/analytics.py:131` is `(a-b)*100`), but nothing enforces it. Read `point.unit` and refuse a mismatch. Low. |
| B5 | `VAL.tsx:80,82-100` | destructures `[cap, debt, cash, ebitda] = figure.inputs`, prints "+", "−", "÷" | Layout only; EV is explicitly not summed (`:98`). | Positional contract with the server (documented in `company_metrics.py:319-322`). When PENDING-APPROVALS Q2 adds minority interest or leases, the signs would mislabel. Ask the server for an input role, or match on label. Low. |

## Findings table C: display formatting only (class a)

| Site | What it does |
|---|---|
| `sharedB.tsx:153-195` (`money`, `exact`, `percent`, `points`, `multiple`, `perShare`, `shares`, `metric`, `change`) | Intl and `toFixed` rounding; `percent` multiplies a server ratio by 100 (`:165`); sign prefixes. |
| `features/financials/models.ts:82-85` | `statementValue`: `value / 1e6` for the "USD m" toggle; the "Exact" toggle prints the raw value. |
| `lib/format.ts:19-21,24,28,41`; `features/company-metrics/models.ts:19`; `features/ownership/models.ts:28` | Unit scaling and ratio-to-percent for display (used by DES tiles, DES multiples, OWN facts). |
| `features/watchlist/models.ts:25-30` | `quoteChange` formats the server's `change_pct`; returns null unless every server quote field is present. |
| `DES.tsx:63-66,181-182`; `QM.tsx:140` | Sign and up/down tone chosen from the server's `change`, `change_pct`, `yoy`. |
| `KPI.tsx:20-34`; `waKit.tsx:70-85` | Min/max scaling of server values to pixels (bars, sparkline). Labels are formatted server values. |
| `QM.tsx:69-74,99-103` | Sorts by server `price`, `change_pct` or next-print date. No sort uses a computed value. |
| `eventState.ts:153-156,164-173`; `QM.tsx:53-54` | Whole-day and hour arithmetic on dates (countdown, "In 12d"). Not financial values. |
| `QM.tsx:65`; `OWN.tsx:94,117`; `G.tsx:33` | Alert-notice count, row slice and count, chart height. Not financial values. |
| `dock/*` | No numeric operations on financial values; citations show the server's fact and derived cells. |

## Check 1: source or evidence id, and as-of, in the DOM

"V" is visible text. "A" is a `title` or `aria-label` attribute (in the DOM, but hover or screen-reader only; nothing prints). Verdicts: PASS, PARTIAL, FAIL.

| Window | Field | Source or evidence | As-of or period | Verdict and gap |
|---|---|---|---|---|
| FA | statement cells (`FA.tsx:95-104`) | A: evidence id, form, filed, accession, formula, derived flag; V in the inspector on hover, focus or select | V: header label plus `start to end` (`:91`, `periodRange :36-39`) | PASS. Evidence id is never visible text without interaction. TTM headers fall back to "Ending {end}" when the server sends no `start` (`:38`). |
| VAL | price, market cap (`VAL.tsx:150-155`) | V: source link | V: quote time | PASS |
| VAL | "Now" multiples, unselected rows (`:166`) | A: formula only | none | **FAIL**. No evidence id or as-of until the row is selected. |
| VAL | selected figure inputs and EV bridge (`:49-60,94-101`) | V: evidence badge or market source | V: per-input dates | PASS |
| VAL | peer context (`:122-131`) | V for the company value; **none for the median** | company period label only; `peer_reference_period_end` is not shown | **FAIL** for medians (no peer as-of, no peer evidence). |
| KPI | quarterly cells (`KPI.tsx:80-84`, `cellTitle :44-48`) | A: evidence id and kind | V: period label and `period_end`; A: `start to end` | PASS (attribute-only). Header omits `period_start` for flow metrics. |
| KPI | YoY column (`:85`) | **none** (`row.yoy.evidence_id` unused) | none (compared periods not shown) | **FAIL** |
| KPI | company KPIs and narrative metrics (`:117-138`) | V: evidence badge with form and filed date | V: printed period headers | PASS |
| ERN | actuals (`ERN.tsx:44`, `EvidenceValue`) | A: id, form, filed | V: row header with `start to end` (`:40`) | PASS |
| ERN | releases and next-day move (`:99-117`) | V: form and filing date button | V: release date and basis; both bar dates and closes | PASS |
| DES | quote, 52-week range, market cap, next print | V: source label, schedule source | V: observed and "as of" times | PASS |
| DES | TTM P/E, P/S, EV/EBITDA, FCF yield (`DES.tsx:143-153`) | **none until expanded** (detail list is only rendered when `expanded`, `:152`) | none until expanded | **FAIL**. These are the headline valuation numbers. |
| DES | headline tiles (`:175-186`) | V: form; A: accession and formula | V: period label and filed date | PARTIAL. No evidence id; no `start to end`. |
| QM | last price, Chg (`QM.tsx:138-140`) | A: server message | A: observed time on price only; Chg has no as-of | PARTIAL |
| QM | next print (`:141`) | none (server `source_name` not shown) | V: date and time, expected or confirmed | PARTIAL |
| QM | Rev YoY (`:37`) | A: evidence id | A: period vs year-ago | PASS (attribute-only) |
| QM | P/E (`:47`) | A: formula only | none (no price time, no EPS period) | **FAIL** |
| OWN | ownership facts (`OWN.tsx:56-57`) | V: evidence badge | V: period label | PASS |
| OWN | holders (`:30-32`) | V: form and filed button | A: `as_of_text` | PASS |
| OWN | short interest (`:78-83`) | V: source link | V: retrieved time only; the figure's own date is not stated | PARTIAL |
| OWN | insiders (`:105-110`) | V: SEC link `Form {form}` | V: transaction and filed dates | PASS (no accession or evidence id; the SEC link is the source) |

Suggested fixes, smallest first: (1) DES, VAL, QM: put every `inputs[].evidence_id` and its `period_end` or `observed_at` into the cell `title`, and render an "as of" pill (the market-cap pill at `DES.tsx:139` is the pattern). (2) KPI YoY: add `row.yoy.evidence_id` and the latest and year-ago period labels to the title. (3) VAL and QM medians: show `peer_reference_period_end`. (4) QM: show the calendar row's `source_name`.

## Check 2: newest period first

| Window | Order in the DOM | Narrow window shows | Verdict |
|---|---|---|---|
| **KPI** (`KPI.tsx:58,67,80-84`) | **Oldest first, newest last.** The server returns `history` oldest to newest: `builder.quarters` is sorted by end date (`financial_values.py:47`) and sliced `[-8:]` (`company_metrics.py:215`). KPI maps it as given. | Metric column plus the oldest quarters; the newest are off-screen to the right. The table sits in `.wb-tw { overflow-x: auto }` (`windowsB.css:55`) with no scroll-to-end (no `scrollLeft` or `scrollTo` anywhere under `web/src/terminal/`) and no sticky first column, so scrolling right also loses the row labels. | **FAIL** |
| FA (`FA.tsx:81`) | `visibleFinancialPeriods(...).reverse()`: newest first; for Annual + TTM the TTM column leads (`models.ts:66-67` sorts TTM after the annual of equal end, then reversed). | Line-item column (sticky, `windows-a.css:91`) plus the newest quarters. | PASS |
| ERN (`ERN.tsx:28`; releases from the server's descending sort, `reported_earnings.py:184`) | Actuals rows are reversed to newest first; releases newest first. | Top rows are the latest quarter and latest release. | PASS |

Reproduces the Medtronic screenshot: eight quarters ending Q1 FY2027 are Q2 FY2025 (2024-10-25) through Q1 FY2027, so a narrow KPI shows only the oldest, "Q2 2025 · 2024-10-25", while FA leads with Q1 2027. The default KPI size is 9 of 24 grid columns (`catalog.ts:35`); by CSS padding alone I estimate about five of eight quarter columns fit at 1440px width and one at the narrowest (not measured). On a 390px screen (one window at a time) KPI would show one or two of the oldest quarters.

Options, per the "present both" rule:

| Option | Change | Trade-off |
|---|---|---|
| A (recommended) | Render KPI newest first: reverse `header` and each `row.history` index like `FA.tsx:81` and `ERN.tsx:28`; add a sticky first column (copy `.wa-t` rules, `windows-a.css:91`); leave `Bars` chronological (it reads `row.history` directly, `KPI.tsx:14`). | Consistent with FA and ERN; deterministic; the newest value is visible at any width. Table reads right-to-older, the opposite of the chart. |
| B | Keep oldest to newest; set `scrollLeft = scrollWidth` on mount and on issuer change. | Chronological like the chart, but the scroll position resets on re-render, fights the keyboard tab stop that `scrollFocus.ts` adds, and still hides the oldest quarters. |

Add a test that the first data column header equals the newest period (`tests/terminal-windows-b-states.test.tsx:222-239` checks that periods render, not their order).

## Integrity risks that are not recomputation

| file:line | Risk | Fix |
|---|---|---|
| `KPI.tsx:58,81` and `ERN.tsx:26,42` | Columns are matched across metric rows by array index; the header comes from the longest row. If any row's history were shorter or offset, values would sit under the wrong quarter. The server builds all rows from the same slice today (`company_metrics.py:215`). | Match on `period_label` or `period_end`, and render "—" when absent. |
| `ERN.tsx:139` | Heading says "last eight quarters" even when fewer exist. | Use `quarters.length`. |

## Not verified

The app, the unit tests and the e2e suite were not run. Title and aria attributes count as "in the DOM" in check 1; hover-only provenance may not satisfy a reviewer who needs it visible or printable. The KPI width estimate is unmeasured; the Medtronic screenshot is the user's evidence. `layout.ts`, `store.ts`, `parser.ts` and `WindowFrame.tsx` were only grepped (geometry and command handling, no financial values).
