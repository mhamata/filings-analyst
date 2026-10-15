# Why six companies produce no derived facts (APA, DTE, SYF, TFC, VMRK, XEL)

Diagnosis only, 2026-10-15. Status: **verified** against the local corpus copy (read-only SELECTs, in-memory what-ifs); **no code, data or golden file was changed**. Every fix below is **proposed**, not implemented. Rust and Python agree (benchmark note, `docs/rust/CALC-BENCHMARK-2026-10-15.md` line 100), so this is a coverage and statement-building gap, not a parity bug.

## Answer first

The income statement of each company has no usable columns, and `analyze` draws every column from the income statement (`fa/analytics.py:308`). Two things empty it:

| Group | Companies | Direct cause | Class |
|---|---|---|---|
| No total-revenue concept the catalog knows | DTE, XEL (utilities), VMRK (REIT, after 2020) | Revenue is filed as `RegulatedAndUnregulatedOperatingRevenue` / `OperatingLeaseLeaseIncome`, which `METRICS["revenue"]` (`fa/facts.py:38`) does not list. The revenue "spine" has no recent rows. | (a) concept-mapping gap |
| No total-revenue concept exists at all | SYF, TFC (banks) | Banks file `InterestIncomeExpenseNet` + `NoninterestIncome`; no `Revenues`-family concept. Zero revenue rows, so zero income columns. | (a) mapping gap (needs a composite, not a synonym) |
| Revenue concept absent from the corpus source | APA (E&P) | The only revenue rows are four zero-valued 2020-21 rows from the pre-reorganisation holding shell. Total revenue is not in the stored `us-gaap`/`dei`/`ecd`/`srt` facts. | (c) data not in the source |
| (all six) | | The income table is not skipped when empty: the first existing statement supplies the axis, so balance sheet and cash flow, which have full proper-labelled columns, contribute nothing. | (d) design coupling |

Two notes that matter for priority:

1. The "old period label format" in the earlier notes is a **symptom**, not the cause, for APA and VMRK. Their only income columns are 2019-2021 quarters that predate the first stored filing (2021-09-30), so they carry exact-date labels (`Quarter ended 2021-03-31`), which `parse_label` rejects by design. Fixing label parsing would not make APA or VMRK produce facts.
2. All six **do** file net income, diluted EPS, tax and operating cash flow every period (query 5). The Financials note nevertheless says "Not tagged by the filer in these statements: ... net income, diluted eps, ..." (`fa/analytics.py:1192`). That statement is false for these six. It is a material, user-visible correctness defect that should stay open until fixed, whatever happens to the derived-fact count.

## 1. How statement tables are built from facts (code path)

| Step | Where | What it does |
|---|---|---|
| Entry (live app) | `api/services/financials.py:72` `_live_tables`, call at `:83` | Looks up the company, reads `companies.fiscal_year_end`, calls `statements.build_statements(..., HORIZON=8 quarters, 5 years)` (`:26`). |
| Snapshot | `api/services/financials.py:376` `_statement_snapshot` -> `statements.number_cells` (`:399`) -> `analytics.analyze(built)` (`:400`) | Evidence ids F#, then derived facts D#. |
| Corpus loader used by golden and shadow scripts | `scripts/capture_calc_golden.py:1109` `corpus_tables` (as-of 2026-10-14, `:66`; horizon `:72`); `scripts/shadow_corpus.py:161` `run_company` | Same calls as the app, with the look-back measured from a fixed date. |
| Select facts | `fa/statements.py:807` `fetch_rows` | `facts` rows for `taxonomy = 'us-gaap'` only (`:823`), `concept = any(...)`, last 7 years (`_LOOKBACK_DAYS`, `:67`), left-joined to `filings` for the primary document. Concept list = union of every line's `concepts` for the wanted statements plus revenue (`:838`). |
| Map concept to line | `fa/statements.py:120` `LINE_ITEMS` (catalog). Revenue: `:122`, concepts = `facts.METRICS["revenue"]`. | A line owns an ordered tuple of concepts. Matching is exact on concept name and unit (`_rows_for`, `:488`). |
| Revenue concepts | `fa/facts.py:37-42` | `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, `SalesRevenueNet`, `RevenueFromContractWithCustomerIncludingAssessedTax`, `RevenuesNetOfInterestExpense` (last, added for GS). Nothing for utilities, REITs, E&P or banks other than GS-style. |
| Bucket durations | `fa/statements.py:476` `_bucket` (quarter 80-100 d, half 170-195, nine 260-285, annual 350-380) | Other durations are dropped. |
| Pick one row per period | `fa/facts.py:137` `pick_canonical` | Per period end: earliest-declared concept wins, then framed, then latest filed. |
| Quarters and Q4 | `fa/statements.py:521` `derive_ytd_quarters`, `:554` `canonical_series` | Cash-flow YTD differences; Q4 = year - three quarters. |
| Columns (the "spine") | `fa/statements.py:601` `spine_periods`; spine lines are `revenue`, `total_assets`, `operating_cash_flow` (`spine=True`) | Columns come from the spine line only. **A line the filer tags but the spine lacks never appears.** Other lines fill by period end (`fill_line`, `:664`). |
| Period labels | `fa/statements.py:628-630` -> `fa/fiscal_identity.py:129` `label` | A proven identity gives `Q3 2026` / `FY2025`; otherwise `Quarter ended YYYY-MM-DD` / `Year ended ...` (`:143`). |
| Identity proof | `fa/fiscal_identity.py:99` `load_identities`, `:38` `resolve_identities` | Needs a row in `filings` whose `report_date` equals a fact's `end_date` in the same accession; ambiguous, invalid or repeated names are withheld. Decision record: `docs/FISCAL-IDENTITY-2026-09-07.md`. |
| Analytics axis | `fa/analytics.py:308-317` `_Grid.__init__` | `primary = next(tables[s] for s in STATEMENTS if tables.get(s))`. An income table with zero periods is still a truthy dict, so it is chosen. Quarters and years are only labels matching `_LABEL_RE` (`:58`, `parse_label` `:258`). |
| Why nothing is derived | `growth_facts` `:448`, `ttm_facts` `:390`, `_amount_facts` `:541` and the rest iterate `grid.quarters` / `grid.years` | Empty axis, empty output. Rust mirrors this at `rust/fa-core/src/analytics/mod.rs:451-461`. |

Sector is **not stored**: `companies` has `cik, ticker, name, fiscal_year_end, added_at, website_domain`. The industry grouping below is inferred from XBRL concepts.

## 2. Per company

Counts from `facts`/`filings` in the local copy. "Income periods" is the number of columns `build_from_rows` produced for the income table (8 quarters + 5 years maximum).

| | APA | DTE | SYF | TFC | VMRK | XEL |
|---|---|---|---|---|---|---|
| CIK | 1841666 | 936340 | 1601712 | 92230 | 906107 | 72903 |
| Name in DB | APA Corp | DTE ENERGY CO | Synchrony Financial | TRUIST FINANCIAL CORP | VIVMARK RESIDENTIAL | XCEL ENERGY INC |
| Inferred type | E&P | electric/gas utility | consumer bank | bank holding | residential REIT | electric/gas utility |
| Fiscal year end | 1231 | 1231 | 1231 | 1231 | 1231 | 1231 |
| Facts (us-gaap) | 9,050 (8,569) | 33,184 (33,086) | 18,586 (18,513) | 40,122 (39,946) | 31,992 (31,848) | 28,992 (28,868) |
| Filings (10-K/10-Q) | 44 (20) | 60 (20) | 41 (20) | 40 (20) | 40 (20) | 39 (20) |
| Fiscal identities | 20 | 19 | 20 | 20 | 20 | 20 |
| Income periods | 2 | 0 | 0 | 0 | 2 | 0 |
| Income labels | `Quarter ended 2021-03-31`, `...2021-06-30` | none | none | none | `Quarter ended 2020-03-31`, `Year ended 2019-12-31` | none |
| Balance / cash-flow periods | 13 / 13, labelled `Q3 2024` ... `FY2025` | 13 / 13 | 13 / 13 | 13 / 13 | 13 / 13 | 13 / 13 |
| Derived facts | 0 | 0 | 0 | 0 | 0 | 0 |

(The VMRK name is as stored; CIK 906107 is a residential REIT. Treat the name as the DB's, not verified externally.)

### Revenue concepts actually filed (query 1 below)

| Company | Concept the company files | Rows (quarter/annual) | Last period | In `METRICS["revenue"]`? |
|---|---|---|---|---|
| APA | `RevenueFromContractWithCustomerIncludingAssessedTax` | 4 rows, all `val = 0`, accessions of the holding shell | 2021-06-30 | yes, but stale and zero |
| APA | (total revenues) | not present in any stored taxonomy; `CostsAndExpenses` 6,429M + `OperatingIncomeLoss` 3,087M imply about 9,516M for FY2025 but no fact has that value (query 3) | | no fact exists |
| DTE | `RegulatedAndUnregulatedOperatingRevenue` | 80 / 24 | 2026-03-31 | **no** |
| DTE | `Revenues` | 70 / 15 | 2018-03-31 | yes, stale since ASC 606 |
| XEL | `RegulatedAndUnregulatedOperatingRevenue` | 66 / 21 | 2026-06-30 | **no** |
| XEL | `Revenues` | 136 / 30 | 2019-09-30 | yes, stale |
| VMRK | `OperatingLeaseLeaseIncome` (FY2025 = 3,093,959,000) | n/a | 2026-06-30 | **no** |
| VMRK | `OperatingLeasesIncomeStatementLeaseRevenue` (older name) | 74 / 51 | 2021-09-30 | **no** |
| VMRK | `Revenues` | 72 / 39 | 2020-03-31 | yes, stale |
| SYF | none. Has `InterestIncomeOperating` 22.60B, `InterestIncomeExpenseNet` 18.47B, `NoninterestIncome` 0.52B (FY2025) | | 2026-06-30 | no revenue-family concept |
| TFC | none. Has `InterestAndDividendIncomeOperating` 24.54B, `InterestIncomeExpenseNet` 14.42B, `NoninterestIncome` 5.90B (FY2025) | | 2026-06-30 | no revenue-family concept |

### Where each one is dropped

| Company | Drop point | Evidence |
|---|---|---|
| DTE, XEL | `fa/statements.py:488` `_rows_for` finds no revenue row inside the 7-year window (their `Revenues` rows end 2018-2019, outside it), so the spine has no periods and `spine_periods` (`:601`) returns `[]`. All 21 income lines are "not tagged". | Income periods 0; with the one missing concept appended in memory, DTE goes 0 to 450 and XEL 0 to 535 derived facts (section 3). |
| SYF, TFC | Same point, but no concept could be appended: the filer never tags total revenue. | Income periods 0; net income, EPS, tax, NII, non-interest expense are all filed (query 5). |
| VMRK | `Revenues` rows survive only to 2020-03-31 (2 columns), both older than the first stored filing, so the labels are exact dates and `parse_label` returns `None`. Lease revenue sits under an unlisted concept. | Appending `OperatingLeaseLeaseIncome`: 0 to 363 derived facts. |
| APA | Only the two zero-valued 2021 shell quarters survive (`Quarter ended 2021-03-31`, `2021-06-30`; no identity because no stored filing before 2021-09-30). | Appending any concept cannot help: no concept holds the total. |
| All six | `analytics.py:308` chooses the empty/stale income table as axis. | If the income table is left out of the call, the first non-empty statement (balance sheet, 13 periods) supplies the axis: APA 91, DTE 138, SYF 120, TFC 170, VMRK 122, XEL 201 derived facts (what-if, section 3). |

### Queries run (read-only session, `default_transaction_read_only = on`; credentials not shown)

```sql
-- 1  revenue-like concepts per company (run per ticker; shown for one)
select f.concept, f.unit, count(*) n, min(f.end_date), max(f.end_date),
       count(*) filter (where f.end_date - f.start_date between 350 and 380) annual_rows,
       count(*) filter (where f.end_date - f.start_date between 80 and 100) quarter_rows
from facts f join companies c on c.cik = f.cik
where c.ticker = 'DTE' and f.taxonomy = 'us-gaap' and f.unit = 'USD' and f.start_date is not null
  and (f.concept ilike '%revenue%' or f.concept ilike 'InterestAndDividendIncome%' or f.concept ilike 'InterestIncome%')
group by 1, 2 order by max(f.end_date) desc;
-- sample: RegulatedAndUnregulatedOperatingRevenue | USD | 136 | 2016-12-31 | 2026-03-31 | 24 | 80
--         Revenues                                | USD | 105 | 2011-12-31 | 2018-03-31 | 15 | 70

-- 2  largest FY2025 10-K duration concepts (APA, VMRK)   -> APA: no revenue concept in the top 22;
--    VMRK: OperatingLeaseLeaseIncome 3,093,959,000

-- 3  APA: any concept equal to the implied total revenue
select taxonomy, concept, val from facts
where cik = 1841666 and start_date = '2025-01-01' and end_date = '2025-12-31'
  and val between 9400000000 and 9700000000;          -- 0 rows
select taxonomy, count(*), count(distinct concept) from facts where cik = 1841666 group by 1;
--   dei 27/2 | ecd 35/7 | srt 419/28 | us-gaap 8569/360   (no issuer extension taxonomy)

-- 4  filings and identities
select form in ('10-K','10-Q') periodic, count(*), count(*) filter (where status = 'ingested'),
       min(report_date), max(report_date)
from filings where cik = 1841666 group by 1;          -- first report_date 2021-09-30 for all six

-- 5  the six do file the other income lines (counts of rows ending 2024+ in the last columns)
select c.ticker, f.concept, count(*), max(f.end_date)
from facts f join companies c on c.cik = f.cik
where c.ticker in ('APA','DTE','SYF','TFC','VMRK','XEL') and f.taxonomy = 'us-gaap'
  and f.concept in ('NetIncomeLoss','ProfitLoss','EarningsPerShareDiluted','IncomeTaxExpenseBenefit','Assets')
group by 1, 2;     -- e.g. DTE NetIncomeLoss 323 rows to 2026-03-31; SYF EarningsPerShareDiluted 208 to 2026-06-30
```

Other observations worth keeping:

- DTE: 15 of 20 periodic filings and the Q2 2026 10-Q (`0000936340-26-000146`, report 2026-06-30) have `status = 'failed'` (`RateLimitError`, text ingestion). DTE facts stop at filed 2026-06-10, so its last period is 2026-03-31 while most peers reach 2026-06-30. Separate from the zero-fact cause; 182 companies have at least one failed periodic filing.
- Filings begin 2021-09-30 for every one of the six. Anything earlier cannot have a proven fiscal name (`fiscal_identity.py:99`).
- Pre-2021 revenue rows exist in `facts` (companyfacts history) but have no `filings` row, which is why they get exact-date labels.

## 3. Classification and other companies likely affected

### Corpus-wide scan (all 501 companies, same code path as the shadow run, in-memory, read-only)

| Check | Result |
|---|---|
| Total derived facts, review off | 260,630 (equals the benchmark figure), median 548 per company |
| Companies with 0 derived facts | exactly the six |
| Income table with 0 periods | 4: DTE, SYF, TFC, XEL |
| No `Revenues`-family concept in the last two years | 8: the six plus **FITB, RF** |
| Income axis ending more than 400 days before the balance sheet | 8: the six plus **RF** (axis ends 2021-12-31) and **FITB** (ends 2024-09-30) |
| Companies whose income axis has some exact-date (unparseable) labels | 51 (24 of them within 2024+) |
| Companies with fewer than 12 fiscal identities | 18 |

Near misses with the same root cause (they produce a few facts, then stop):

| Company | Derived | What is wrong |
|---|---|---|
| RF (bank) | 6 | Revenue concept `RevenueFromContract...IncludingAssessedTax` ends 2021-12-31; no total revenue tagged since. Same as SYF/TFC. |
| FITB (bank) | 201 (median 548) | Revenue concept ends 2024-09-30. Axis stops at Q3 2024, so every analysis for 2024-Q4 onward is silently missing; no note says so. |
| XOM (golden ticker) | 6 | `Revenues` has only 4 rows (2025-06-30 onward), so 2 income columns; plus only 1 fiscal identity (2 filings stored). Same family as APA. |
| FDXF, HONA | 10, 10 | New spin-offs: 1 fiscal identity, 2-3 filings stored. Comparatives cannot be named, so YoY and TTM (which need consecutive parseable labels) fail. Class (c), data not yet in the corpus. |
| Q, PSKY, FERG, SNDK | 77, 94, 187, 393 | 4-7 identities; same (c) cause, partial. |
| BNY (bank) | 177 | Annual revenue only (5 columns, no quarters). Not diagnosed. |
| PPL, FRT, CRWD, WDAY | 142, 179, 265, 307 | Own-period filing exists but the exact-date label remains. Samples: PPL 10-Q 2024-06-30 carries `fy/fp = 2022/Q3` (looks wrong; PPL files a combined multi-registrant 10-Q, not verified as the cause); FRT 10-K 2024-12-31 and CRWD 10-Q 2025-04-30 have a single clean candidate yet no identity, so the withholding is probably the repeated-name rule (`fiscal_identity.py:86-95`). **Not diagnosed to rule level**; see question 5. |

### Industry populations (XBRL-concept heuristic, since sector is not stored)

| Population (heuristic) | Companies | Lack any standard revenue concept | Income axis stale or empty | Zero derived |
|---|---:|---|---|---|
| Banks: `InterestIncomeExpenseNet` and `NoninterestExpense` filed since 2025 | 24 | 4: FITB, RF, SYF, TFC | 5: BNY, FITB, RF, SYF, TFC | SYF, TFC |
| Utilities: regulated/electric revenue concepts | 10 | 2: DTE, XEL | 2: DTE, XEL | DTE, XEL |
| Lease-revenue concepts (REIT-like, broad) | 59 | 3: DTE, FITB, VMRK | 3 | DTE, VMRK |
| Everything else lacking a standard revenue concept | | APA | | APA |

The other 19 banks and 8 utilities in those populations already use a listed concept (`Revenues` etc.) and are fine, which is why the problem looks small: it is eight companies without a revenue concept, plus the partial-history group.

### What-if results (in-memory; nothing written)

1. Appending `RegulatedAndUnregulatedOperatingRevenue`, `OperatingLeaseLeaseIncome`, `OperatingLeasesIncomeStatementLeaseRevenue` to the end of the revenue concept list changes the tables of 21 companies:
   - intended: DTE 0 to 450, XEL 0 to 535, VMRK 0 to 363 derived facts; FITB 201 to 445 (but see next point);
   - **unsafe side effect (a)**: FITB's revenue cells for Q4 2024, Q1 2025, Q2 2025 ... would be filled with `OperatingLeaseLeaseIncome` values of -368,000,000, 20,000,000, 20,000,000. For a bank that is a lease sub-component, not revenue. A blanket append is therefore **wrong**; the lease concept needs a guard (only when the company has no other revenue concept, or only for the lease-revenue population).
   - **side effect (b)**: AWK's Q4 2024 revenue changes from the derived value to the directly filed 1,201,000,000 of `RegulatedAndUnregulatedOperatingRevenue` (the two utility concepts differ slightly, e.g. 3,475M vs 3,483M year-to-date). Mixing concepts across quarters of one line changes existing numbers for utilities that already work.
   - The other 15 changed tables (AES, AMT, BAX, ..., WFC) change in digest but not in derived-fact counts or revenue cells; this was only inspected for the revenue line, so treat their remaining change as unexplained until the fix is tested.
   - none of the 20 golden tickers' tables changed under this particular append, but XOM's recorded tables encode the broken state (golden `analytics_xom.json`, `statements_xom.json`).
2. Axis fallback (leave the empty or stale income table out so the balance sheet supplies the axis): APA 91, DTE 138, SYF 120, TFC 170, VMRK 122, XEL 201 derived facts. These are balance-sheet and cash-flow facts (free cash flow, leverage, liquidity, capital returned, OCF growth); income-based ones (margins, EPS growth) stay absent until revenue exists.

### Classes

| Class | Companies | Notes |
|---|---|---|
| (a) concept-mapping gap by industry | DTE, XEL (utility), VMRK (REIT), SYF, TFC (bank; no total concept, needs a composite) | Likely sharing: FITB, RF (bank), BNY (not diagnosed). |
| (b) period-label parsing | none of the six | Labels are rejected by design. 51 companies have some exact-date labels, 24 recent; the identity-withholding rules decide, not a parser bug. |
| (c) data not in the corpus | APA (no total-revenue fact in the source taxonomies); XOM (Revenues from 2025 only); FDXF, HONA, Q, PSKY (short stored history); DTE staleness | Needs ingestion or a derived-revenue decision, not a mapping. |
| (d) other | all six | Single-axis coupling (`analytics.py:308`); false "Not tagged by the filer" note (`analytics.py:1192`); silent truncation (FITB). |

## 4. Proposed fixes (nothing implemented)

| # | Fix | Files | Governing decisions |
|---|---|---|---|
| F1 | Utility and REIT revenue concepts, **statements-only** (not `facts.METRICS`, which also drives `fa/tier2.py:831`, `fa/graph.py` direct lookups and `fa/agent_graph.py:66`). Add a second concept tier to the revenue `LineItem` used only when no first-tier concept has a row in the window. Rank utilities so one concept supplies all periods of a company, avoiding the AWK-style mix. Guard `OperatingLeaseLeaseIncome` so it never fills a bank. | `fa/statements.py:122`; `fa/facts.py:37` only if the Q&A path is also wanted | §9: "curated line-item catalog, columns from a spine line"; §1: a figure must carry its taxonomy concept (the concept is kept on every cell). No section governs industry concept choice: **question 1**. |
| F2 | Bank revenue as net revenue = `InterestIncomeExpenseNet` + `NoninterestIncome`, shown as a derived cell with both inputs listed (the efficiency ratio at `fa/analytics.py:966-975` already calls its denominator "net revenues"). Alternative: use net income as a fallback spine. | `fa/statements.py` (new derivation beside `derive_q4`), tests | §1 (every figure is a checked fact with derivation inputs); §9 (descriptive, recomputable `[D#]`); `docs/DECISIONS-v1.2.md` 2026-09-08 "earnings attribution": a derived amount needs complete, compatible inputs. A derived revenue is **not** a filed fact: **question 2**. |
| F3 | Axis fallback: choose the first statement that has periods (or the union) in `_Grid.__init__`, and mirror it in Rust. Fixes all six regardless of F1/F2 and the silent truncation (FITB, RF). | `fa/analytics.py:308`; `rust/fa-core/src/analytics/mod.rs:451-461` | §9; Rust parity is held by the golden files (`docs/rust/GOLDEN-CAPTURE.md`, `docs/rust/PHASE1-SPEC.md`), so both sides change together. Changes numbers for XOM, RF, FITB and anyone with a stale spine: **question 3**. |
| F4 | Honest note: when a line is tagged by the filer but absent from the spine, say "no revenue concept the catalog recognises" instead of "not tagged by the filer", and add a coverage note when the income axis ends before the other statements. | `fa/analytics.py:1169-1196` (`data_notes`), `fa/statement_coverage.py` | §1 (evidence gaps are explicit and query-scoped), §9 (every figure a checked fact). Independent of F1-F3; can ship first. |
| F5 | APA and E&P: do not invent revenue. Record the gap (`evidence_unavailable`-style) unless the user approves deriving revenue as `OperatingIncomeLoss + CostsAndExpenses`. Longer term: read the issuer extension concept from the filing XBRL (companyfacts omits extensions; `fa/ingest.py:448`). | `fa/ingest.py`, coverage record | §1; DECISIONS leaves this open: **question 4**. |
| F6 | Fiscal identity for short-history and withheld ends: add a diagnostic that reports, per company and end date, whether the name was withheld as `invalid`, ambiguous or repeated (`fiscal_identity.py:68-95`); backfill stored filings for XOM, FDXF, HONA, Q, PSKY. | `fa/fiscal_identity.py` (diagnostic only), ingestion | `docs/FISCAL-IDENTITY-2026-09-07.md`: missing identity gives an exact date by design, no inference. **Question 5.** |

Suggested order: F4 (no number changes), then F3 (largest effect, six companies at once, plus FITB/RF), then F1, then F2 once decided; F5 and F6 are data work.

### Questions DECISIONS leaves open

1. Does a revenue concept for a different industry (utility operating revenue, lease income) belong on the same `revenue` line, and is a utility's `RegulatedAndUnregulatedOperatingRevenue` to outrank `RevenueFromContract...` when both exist? (AWK shows the value differs.)
2. May the product show a derived "net revenue" for banks (NII + non-interest income) on the `revenue` line, or only on a separate bank line that the efficiency ratio reads? Today `GROSS_PROFIT_SCOPE_REASON` (`fa/statements.py:101`) already records that financial activity is reported separately from the revenue and cost lines.
3. When the income spine is stale or empty, should balance-sheet and cash-flow facts still be derived, and should the income table be shown with its stale columns? This changes the XOM, RF and FITB golden results.
4. For companies whose total revenue is only in an issuer extension (APA, XOM likely), is a derived total acceptable, or must the product say it is unavailable?
5. Are exact-date labels acceptable for the 51 affected companies, or should an unambiguous SEC `fy/fp` on a clean own-period filing be trusted even when another end repeats the name?

## 5. Test plan

Constraint: `tests/test_calc_golden.py` replays the 52 recorded groups in `tests/golden/calc/*.json` and fails on any calculation change; `scripts/capture_calc_golden.py` is the only writer (`--check`, `--groups`, `--corpus`). Golden tickers: AAPL, AMZN, F, GOLD, GOOGL, GS, HOOD, META, MSFT, MU, NVDA, TSLA, LULU, HPE, LOW, HD, JNJ, JPM, XOM, DHI (`capture_calc_golden.py:62`). None of the six is in it.

1. **No-regression gate (run first, unchanged expectations):** `python scripts/capture_calc_golden.py --check` and `pytest tests/test_calc_golden.py tests/test_statements.py tests/test_analytics.py tests/test_statements_fiscal_identity.py`. F1 (second tier only when no first-tier row) and F4 must leave all 20 golden tickers byte-identical. The GS and JPM groups (`statements_gs.json`, `statements_jpm.json`) pin the `RevenuesNetOfInterestExpense` behaviour and must not move.
2. **F3 will change goldens by design.** XOM's `statements_xom.json` / `analytics_xom.json` change; regenerate deliberately with `--groups analytics_xom,statements_xom --corpus`, review the diff, and record it in `docs/rust/GOLDEN-PARITY-REPORT.md`. Add the Rust side and rerun `pytest -k every_bound_golden`.
3. **New unit tests (fixtures of raw rows, no database), `tests/test_statements.py`:**
   - a utility fixture with only `RegulatedAndUnregulatedOperatingRevenue` yields a revenue spine with 8 quarters, 5 years (DTE/XEL shape);
   - a REIT fixture with `OperatingLeaseLeaseIncome` fills revenue; a bank fixture that also carries `OperatingLeaseLeaseIncome` does **not** (FITB guard);
   - a fixture with both utility concepts uses one concept for every period (AWK guard);
   - a bank fixture with NII and non-interest income yields a derived revenue cell with both inputs, or none if either is missing (F2).
4. **`tests/test_analytics.py`:** empty income table plus populated balance sheet gives non-empty `grid.quarters` and free cash flow facts (F3); a company with a stale income axis gets the coverage note (F4); the "not tagged" note no longer lists net income when `NetIncomeLoss` rows exist.
5. **Corpus checks (read-only, local copy):** rerun the scan used here (`corpus_tables` + `analytics.analyze` for all 501): expect derived `== 0` for nobody except APA if F5 is not approved, total derived 260,630 plus a documented delta, and no change for the 20 golden tickers. Add DTE, XEL, SYF, TFC, VMRK, FITB, RF to `CORPUS_TICKERS` only deliberately, since that adds golden groups.
6. **Parity:** `scripts/shadow_corpus.py` and `scripts/bench_calc.py verify-native` must still report 0 differing analyses after any Python change.

## Not done / open

- Cause of withheld fiscal identities for the 51 companies with exact-date labels is only sampled (PPL, FRT, CRWD, XOM, HONA), not classified per rule.
- BNY's annual-only revenue and the 15 tables that changed under the what-if without a revenue-cell difference were not investigated.
- No external check of company names (e.g. VMRK) or of what the filers' primary statements show; everything is from the local `facts`/`filings` copy.
- Scratch scripts for the scans are in the session scratchpad, not in the repo.
