# fa-core inventory (Python calculation surface to port)

Written 2026-10-15 (read-only scout, branch `build/session-1` @ 43b8238). Status: **inventory only**; nothing is implemented, ported or verified in Rust. All line numbers refer to this worktree. Python in the venv is 3.14.6; production image is 3.12.10 (`Dockerfile:22`); `pyproject.toml:10` pins `>=3.12,<3.15`.

## 0. Findings that change the plan

| # | Finding | Evidence | Consequence |
|---|---------|----------|-------------|
| 1 | **No earnings-surprise code exists anywhere** (no `surprise`, `consensus`, `eps_estimate`, `actual vs estimate` in `fa/`, `api/`, `web/src`, `eval/`, `sql/`, `scripts/`; no estimate table in `sql/`; `git log -S"surprise" -- fa api` is empty). The only provider "estimate" is an earnings-**date** estimate (`api/calendar_schemas.py:55`, `api/services/market_context.py`). The phase-1 handoff (`docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md:32,76`) asks for "surprise" goldens including "near-zero estimates (suppressed surprise)": there is nothing to capture. | grep above | Needs a user decision (formula, data source, suppression threshold). Do not invent it in Rust. `fa/earnings.py` is **earnings attribution** (parent vs consolidated vs common-stockholder net income), not surprise. |
| 2 | **"EV bridge" is not a function.** The only enterprise-value arithmetic is one lambda inside a closure: `(market_cap + total_debt - cash_and_securities) / ttm_ebitda` at `api/services/company_metrics.py:307`, wrapped by ~35 lines of guards (`:313-342`) that depend on a live market observation (`MarketObservation`, `observed_at`). No standalone `enterprise_value` value is ever produced, and nothing adds minority interest, preferred stock or leases. No test asserts the `ev_ebitda` value (no hit for `ev_ebitda` in `tests/`). Separately, `fa/bridge.py` + `analytics.bridge_facts` is a **change bridge** (why a line moved between two periods). The handoff's "EV bridge" may mean either. | `company_metrics.py:290-343`; `fa/bridge.py`; `analytics.py:1257` | Port both pure cores; ask the user which one "EV bridge" means (section 10, Q2). |
| 3 | **DSO lives in `fa/review.py:220-225`**, only emitted when `analytics.analyze(..., review=True)` (`analytics.py:1401`). Value = `receivables / revenue * days`, `days` = **91.25 for any quarter, 365.0 for a fiscal year** (`review.py:43-44,91-92`), period-end receivables (no averaging). Tested at `tests/test_review.py:61-67`. | | Simple once the fact grid exists; constant day-counts must be copied exactly, not derived from dates. |
| 4 | **Margins live in four places**: `analytics.MARGINS` + `_ratio_facts` (`analytics.py:68,497,515`); `fcf_margin` in `_dependent_ratio_facts` (`:766-774`); `FinancialValueBuilder._gross_margin` + `_point` (`api/services/financial_values.py:398,468-473`); `pipeline._margin_series` (`fa/pipeline.py:1812`, feeds overview `gross_margin_pp` at `:1985`). They use different guards (section 7). | | One numeric core (`ratio`, `pp_change`) but four call paths with different gating; golden-capture each path. |
| 5 | **Python `sum()` over floats is Neumaier-compensated since 3.12** (verified: `sum([0.1]*10) == 1.0` but left-to-right addition gives `0.9999999999999999`). Used in `OPS["sum"]`, `residual_sum`, `share_of_sum`, `beneish`, `ttm_facts:405`, `_amount_facts:567,599`, `seasonality_facts:1109`, `bridge_facts:1309`, `derive_q4` (`facts.py:269`, float path). | | A naive Rust `+=` will differ in the last bit. Implement CPython's exact float-sum algorithm (section 8). |
| 6 | **Live data is `Decimal`, fixtures are `float`.** `facts.val` is `numeric` (`sql/001_schema.sql:67`) so psycopg returns `Decimal`; `derive_q4` (`facts.py:269`) and `statements._difference` (`statements.py:501-503`) subtract in `Decimal`, and `statements._cell` then does `float(row["val"])`. Fixtures (`tests/fixtures/apple_facts.json`) hold JSON floats, so the same Q4 is float-arithmetic there. Everything downstream of the cell is `float`. | | Two numeric lanes for Q4 / YTD derivation. Goldens must cover both; `rust_decimal` only needed for the pre-cell stage. |

## 1. Where each named calculation lives

| Calculation | Location (file:line) | In the five-module scope? | Notes |
|---|---|---|---|
| Fiscal calendar geometry | `fa/fiscal.py:30-84` | yes | 7 functions |
| Proven fiscal names | `fa/fiscal_identity.py:38-143` | yes | `load_identities` is DB |
| Period canonicalisation, Q4 derivation | `fa/facts.py:135,247`; adjacent: `fa/statements.py:476-640` (YTD quarters, spine, labels) | facts yes; statements adjacent | statements is the upstream builder of the grid analytics consumes |
| Earnings attribution | `fa/earnings.py` (all) | yes | not surprise |
| TTM / trailing window | `analytics.py:343-437` (`trailing_labels`, `trailing_window`, `ttm_facts`); `api/services/financial_values.py:19,176-213` (`trailing_year_start`, `window`, `flow`) | yes / api | repaired in 61a0e39; two implementations that must agree |
| Growth, CAGR | `analytics.py:442-494`, `OPS` `growth`/`cagr` | yes | |
| Margins | see finding 4 | yes / api / pipeline | |
| EV / EV-EBITDA | `api/services/company_metrics.py:290-343` | **no (api)** | entangled with market observation |
| DSO, DIO, DPO, CCC | `fa/review.py:210-248` | **no** (called by analytics) | |
| Change bridge | `fa/bridge.py`, `analytics.py:1257-1315` | partly | `bridge.py` regex/NLP parts are not calculation |
| Earnings surprise | **does not exist** | n/a | finding 1 |

## 2. Inventory, module by module

Legend. **Pure** = deterministic, no I/O, clock, env, randomness or logging. Numeric: `f64` = Python `float`; `Dec` = `decimal.Decimal`; `int`. Callers count non-test call sites in `fa/ api/ eval/ scripts/`.

### 2.1 `fa/fiscal.py` (84 lines): all pure, no clock, no float

Constant `MONTH_END_SLACK_DAYS = 20` (`:25`). Module regex `\bcalendar\b` IGNORECASE (`:27`).

| Fn | file:line | Signature | Purpose | Numeric / rules | Callers | Tests |
|---|---|---|---|---|---|---|
| `fiscal_year_end_month` | `fiscal.py:30` | `(mmdd: str\|None) -> int\|None` | SEC `MMDD` to nominal year-end month | int. `fullmatch(\d{4})` on `str(mmdd).strip()`, month 1-12, day 1-31 (no per-month day check, `0231` is valid); day <= 20 shifts to previous month (Jan -> 12). Quirk: slices the **unstripped** string, so `" 0926"` returns None but `"0926 "` returns 9; `\d` accepts Unicode digits | `graph.py:676`, `pipeline.py:1655`, `api/services/financials.py:82` | `tests/test_fiscal.py:20,25` (7 + 6 param cases incl. `0903`, `0102`, `0131`) |
| `nominal_year_month` | `:42` | `(date) -> (int,int)` | month a period end nominally closes | day <= 20 -> previous month (Jan 1-20 -> (y-1, 12)) | `statements.py:597`; internal | none direct (via `fiscal_label`) |
| `fiscal_label` | `:51` | `(date, year_end_month:int) -> (int,int)` | year-ending convention `(fiscal_year, quarter)` | `fy = year if month <= ye else year+1`; `q = ((month-ye-1) % 12)//3+1` (Python modulo is non-negative: use `rem_euclid`) | `tables.py:151`, `statements.py:466,616`, `graph.py:6105,7334,7430` | `test_fiscal.py:41` (10 param cases incl. 53-week Jan 3 2026) |
| `in_fiscal_quarter` | `:59` | `(date, ye, fiscal_year, quarter) -> bool` | membership | coerces `int(fiscal_year)`, `int(quarter)` | `graph.py:1957` | `test_fiscal.py:45` |
| `in_fiscal_year` | `:64` | `(date, ye, fiscal_year) -> bool` | membership | same | `graph.py:2027,6150` | `test_fiscal.py:45` |
| `label_is_calendar` | `:68` | `(question:str) -> bool` | user said "calendar" | regex `\bcalendar\b` i; `question or ""` | `graph.py` x9 | `test_fiscal.py:52` |
| `fiscal_year_bounds` | `:73` | `(ye:int, fiscal_year:int) -> (date,date)` | inclusive window of period ends | month-end via `calendar.monthrange` (leap years); lower = prev year-end + 1 day - 20 days, upper = year-end + 20 days; raises `ValueError` for years that make `date()` invalid (year < 1 or > 9999) | `graph.py:2216` | **none** |

Total call sites of `fa.fiscal`: 26 (graph.py 20, tables 1, pipeline 1, statements 3, financials 1).

### 2.2 `fa/fiscal_identity.py` (143 lines)

Constants: `MAX_IDENTITY_ROWS = 2_000` (`:14`), `BASIS = "sec_own_period_focus"`, `_FORMS` (10-K, 10-K/A -> annual; 10-Q, 10-Q/A -> quarter).

| Fn | file:line | Signature | Purpose | Pure? / numeric | Callers | Tests |
|---|---|---|---|---|---|---|
| `_date` | `:20` | `(object) -> date\|None` | strict ISO date | pure. Accepts exact `date` type or a `str` that **round-trips** (`parsed.isoformat() == value`), so `20250331`, `2025-W13-1` and datetimes are rejected | internal | via `test_fiscal_identity.py:51` |
| `_cik` | `:32` | `(object) -> int\|None` | | pure; `type(v) is int` (bool excluded), `0 < v < 10_000_000_000` | internal | via 51 |
| `resolve_identities` | `:38` | `(Iterable[Mapping]) -> dict[str, dict]` | per exact period end, the proven `{fiscal_year, fiscal_quarter, period_kind, accessions(sorted), basis}`; ambiguous endpoints withheld | **pure**. Input row keys: `cik, filing_cik, accession, filing_accession, end_date, report_date, form, filing_form, fy, fp`. Only rows with `end==report`, same cik/accession, filing form in `_FORMS`; `fp` in `{FY:4,Q1:1,Q2:2,Q3:3}`, `fy` int 1900-2200, annual iff `fp=="FY"`, row form kind == filing form kind, else the endpoint is **poisoned** (`invalid`). >2000 rows returns `{}` (index >= 2000, `:52`). Distinct choices per end must be exactly 1. Duplicate `(fy, fq, kind)` at different ends removes **all** of them (`:86-95`). Output sorted by end ISO string | `load_identities` only | `test_fiscal_identity.py` (14 tests) |
| `load_identities` | `:99` | `(conn, cik, *, end_before=None) -> dict` | DB read then `resolve_identities` | **DB I/O** (psycopg cursor, SQL join on `facts` x `filings`, `limit 2001`) | `graph.py:711,2074`, `pipeline.py:1885,2004`, `statements.py:842`, `api/services/calendar_context.py:186` | `test_fiscal_identity.py:125,130` (mock conn) |
| `label` | `:129` | `(kind:'quarter'\|'annual', end:date\|str, identities) -> str` | `Q{n} {fy}` / `FY{fy}` if proven else `Quarter ended YYYY-MM-DD` / `Year ended ...` | **pure**; raises `ValueError` on bad kind or unparseable end. Annual identity may name a quarter (Q4); quarter identity never names an annual | `graph.py:1944,2142`, `tables.py:199-207`, `pipeline.py:1649`, `statements.py:629` | `test_fiscal_identity.py:27,31,37,82,87` |

### 2.3 `fa/earnings.py` (89 lines): all pure, strings and dict trees, no float arithmetic

Tables: `SCOPES` (`:6`) `NetIncomeLoss->parent`, `ProfitLoss->consolidated`, `NetIncomeLossAvailableToCommonStockholdersBasic->common_stockholders`; `LABELS` (`:8`); `KNOWN` (`:11`).

| Fn | file:line | Signature | Purpose | Notes | Callers | Tests |
|---|---|---|---|---|---|---|
| `concept` | `:14` | `(row) -> str\|None` | strip `us-gaap:` prefix | | many | indirect |
| `is_earnings` | `:19` | `(row) -> bool` | row is an earnings row | `concept in SCOPES or metric=="net_income" or earnings_scope is not None` | analytics, facts, statements, peer_earnings | `test_earnings_semantics.py` |
| `source_earnings_scope` | `:24` | `(row, *, _seen, _depth, _budget) -> 'parent'\|'consolidated'\|'common_stockholders'\|'unknown'\|'mixed'` | attribution from the **original** inputs of a (possibly derived) row | recursion on `derivation_sources` (2..256 children, depth <= 16, 1024-visit shared budget, cycle check by Python `id()`); merge rules `:39-43`: any `mixed` or >1 distinct known -> `mixed`; one scope -> it; otherwise `unknown` | analytics 1351, facts 208, peer_earnings, statements | `test_earnings_meaning_acceptance.py:136` |
| `compatible_earnings` | `:46` | `(rows) -> bool` | all rows share one known scope | | analytics 374,401,1349; facts 256; statements | `test_earnings_semantics.py` |
| `earnings_metadata` | `:51` | `(row) -> {earnings_scope, earnings_scope_basis}\|{}` | basis in `{mixed_inputs, unknown, same_scope_inputs, us_gaap_concept}` | | facts 208, statements `_cell`, pipeline | `test_earnings_meaning_acceptance.py:128` |
| `ratio_context` | `:60` | `(scope, role, *, cash_conversion=False) -> dict` | `{scope, role, label, note}` text | **presentation prose** (fixed strings) | analytics 1362, financial_values 149 | indirect |
| `equity_scope` | `:71` | `(row) -> scope` | `StockholdersEquity` etc. | | analytics 1354, financial_values 153 | none direct |
| `comparable_headline_periods` | `:77` | `(current, prior) -> bool` | year-ago quarter proof | labels fullmatch `Q([1-4]) ([0-9]{4})`, same quarter, year+1; each period 80 <= `(end-start).days+1` <= 100; `350 <= (end0-end1).days <= 380`. Uses `date.fromisoformat` **without** round-trip guard (accepts `20250331`). Returns False on KeyError/TypeError/ValueError | `pipeline.py` overview | `test_earnings_semantics.py:62` |

Call sites: `earnings` imported by 14 non-test modules.

### 2.4 `fa/facts.py` (462 lines)

Constants: `METRICS` (`:36`, 15 metric -> ordered concept aliases), `INSTANT_METRICS` (`:59`), `_DURATION_DAYS = {quarter:(80,100), annual:(350,380)}` (`:61`, tested as `(end-start).days`, **no +1**).

| Fn | file:line | Signature | Purpose | Pure? | Numeric | Callers | Tests |
|---|---|---|---|---|---|---|---|
| `normalize_ticker` | `:64` | `(str) -> str` | `strip().upper()` | pure | | ingest, sp500, facts, pipeline, financials, metric_snapshots | indirect |
| `default_unit` | `:91` | `(metric) -> str` | `eps*`->`USD/shares`, `shares_diluted`->`shares`, else `USD` | pure | | tier2, pipeline, facts | indirect |
| `pick_canonical` | `:135` | `(rows:list[dict], concepts:list[str]\|None) -> list[dict]` | one row per `end_date`: sort key `(end_date, concept_rank, frame is not None, filed or date.min, accession or "")` **descending**, first per end kept | pure. `concept_rank = len(concepts)-index` (first alias highest, unknown concept 0). Python `sorted(reverse=True)` is stable and keeps input order among exact ties | `statements.py` x9 (`:562-583`, inside `canonical_series`), `api/services/ownership.py:64,81`, `get_metric` | `test_facts_logic.py:42,50,57`, `test_fact_identity.py:19,31` |
| `source_snapshot` | `:162` | `(row, unit=None, *, _path,_budget,_depth) -> dict` | bounded, JSON-ready source tree; re-verifies derived rows | pure. Raises `ValueError` on: cycle (by `id()`), depth > 16, budget 256, bool/non-finite value, unit mismatch, derived row with < 2 inputs, `derived_from` not in `{annual, year_to_date}`, filed row with children, derived earnings with unknown/mixed scope. **Decimal check**: `Decimal(str(child.value))`, `values[0] - sum(values[1:])`, fail if `abs(expected-actual) > max(Decimal("0.000001"), abs(actual)*Decimal("0.000000001"))` (default context prec 28) | `Dec` + `f64` + `int` inputs | `graph.py:8755`, `pipeline.py:1734`, `financials.py:140`, `derive_q4` | `test_source_provenance.py` (14 tests) |
| `source_fingerprint` | `:215` | `(snapshot) -> str` | sha256 hex identity of a validated snapshot tree | pure. `Decimal(str(value))` -> `format(...,"f")` -> strip trailing zeros/`.`; canonical `json.dumps(identity, sort_keys=True, separators=(",",":"))` (ensure_ascii default **True**) over keys `concept,unit,start,end,form,filed,accession,primary_doc,derived,derived_from,value(str),inputs` | exact string | `graph.py:8762`, `pipeline.py:1718`, `financials.py:109` | indirect (`test_source_provenance.py:47,193`) |
| `validate_filed_source_identity` | `:227` | `(snapshot) -> None` (raises) | date/field sanity of a filed graph | pure. `date.fromisoformat` **without** round-trip guard; filed >= end; start <= end | | `graph.py:8756`, `pipeline.py:1735`, `financials.py:142` | none direct |
| `derive_q4` | `:247` | `(annual:dict, quarters:list[dict]) -> dict\|None` | FY - (Q1+Q2+Q3) with full structural proof | pure (calls `source_snapshot`). Needs `annual.start_date`; exactly 3 quarters with `annual.start <= q.start` and `q.end < annual.end`; earnings compat; sorted by end; first quarter starts at annual start; each quarter `80 <= (end-start).days <= 100` and starts the day after the previous end; remainder `(annual.end - next_start).days` in 80..100; `value = annual.val - sum(q.val)`; returns None on any `ValueError` from `source_snapshot`. Result `{concept, val, start_date, end_date, frame:None, form, filed, accession, primary_doc, derivation_sources, derived:True}` | `Dec`-exact when rows are `Decimal` (live); compensated float sum when `float` (fixtures) | `statements.py` (canonical_series x1), `get_metric` | `test_facts_logic.py:64,79,88`, `test_source_provenance.py:105,112,120` |
| `lookup_company` | `:69` | `(conn, ticker)` | SQL | **DB** | | | `test_*` (mocked) |
| `load_companyfacts` | `:101` | `(conn, client, cik) -> int` | EDGAR companyfacts to `facts` rows | **network + DB write + commit** | | `ingest.py` | integration |
| `_fetch` | `:289` | `(conn, cik, concepts, unit, period, end_before) -> list[dict]` | SQL select | **DB**; duration filter `between low and high` on `end_date - start_date` | | | monkeypatched in `test_facts_logic.py:12` |
| `get_metric` | `:319` | `(conn, cik, metric, period='quarter', n=1, end_before=None, *, earnings_scope=None) -> list[dict]` | up to n canonical values newest first, adds derived Q4 for additive USD metrics | **DB via `_fetch`** around a pure core: `pick_canonical`, `derive_q4` over each annual (skip if Q4 end already known), stable sort by end desc, `setdefault("derived", False)`, set `metric`, `unit`; EPS and shares never Q4-derived (`:337`); mutates the row dicts | | `eval/build_numeric_golden.py:98`, `eval/run_experiments.py:135`, `financial_metric_tool` | `test_facts_logic.py:12` |
| `get_metric_for_frame` | `:354` | `(conn, metric, frame, ciks) -> dict[int, dict]` | one metric per cik on an SEC frame | **DB**; `float(val)` | | `graph.py:1420` | `test_graph_*` (mocked) |
| `latest_common_frame` | `:384` | `(conn, metric, ciks, period, *, end_on, fiscal_year) -> str\|None` | newest frame all ciks share | **DB** | | `graph.py:1412` | `test_graph_*` (mocked) |
| `financial_metric_tool` | `:429` | `(conn, ticker, metric, period, n) -> dict` | agent-facing result + provenance | **DB**, presentation; `clean()` returns `int` when `float(v).is_integer()` else float | | `agent_graph.py:154,165`, `graph.py:1458` | `test_graph_evidence.py` |

### 2.5 `fa/analytics.py` (1416 lines): module is documented "No model, no database"; no clock, env, random or logging anywhere in the file. All functions pure unless noted.

Constants (`:55-188`): `GROWTH_LINES` (17), `QOQ_LINES` (5), `MARGINS` (3), `EXPENSE_RATIOS` (4), `GROWTH_GAPS` (4), `HEADLINE_ROWS` (10), `SERIES_LINES` (4 charts), `TTM_LINES` (11), `_TTM_ALIASES` (13), `MULTIPLE_KEYS` (11). The alias tuples are part of every `DerivedFact` output, so goldens compare them verbatim.

**Dependencies on `fa.statements`:** `STATEMENTS = ("income","balance","cash_flow")` and the `LINE_ITEMS` catalogue (`line_item(key)` provides `.label .unit .aliases .optional .concepts`; 77 `_item(` definitions, `statements.py:107-440`). Rust needs this catalogue as data (export once from Python).

| Fn | file:line | Signature | Purpose | Numeric | Callers (non-test) | Tests |
|---|---|---|---|---|---|---|
| `OPS` (28 ops) | `:124-175` | `dict[str, (list[float], dict) -> float]` | the recomputation language; every derived fact stores an `op` + input ids so the verifier can recompute | `f64`. Ops: `ratio diff sum growth cagr pp_change sum_ratio share_of_sum count first residual signed_diff residual_sum product rollforward days ratio_of_ratios aqi depi lvgi beneish diff_over ccc constant ratio_to_avg roic product3 ratio_sums`. `growth=(v0-v1)/abs(v1)`; `cagr=(v0/v1)**(1.0/years)-1`; `pp_change=(v0-v1)*100`; `days=v0/v1*days`; `ratio_to_avg=v0/((v1+v2)/2)`; `roic=v0*(1-v1)/(v2+v3)`; `ccc` with/without inventory; `beneish=intercept+sum(w*x)` | `pipeline.py:1924,1985`, via `recompute` | `test_analytics.py:67,76`, `test_returns_credit.py`, `test_review.py:44` |
| `recompute` | `:240` | `(fact:dict, values:dict[str,float]) -> float\|None` | evaluate `fact.op` over `values[input_id]` | `float(values[id])` then `float(op(...))`; **returns None** on `KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError`. Python semantics to replicate: float division by zero raises (not inf); `x ** y` with negative base and fractional exponent returns a complex so `float()` raises `TypeError`; `**` overflow raises; but `*` overflow silently gives inf (callers then check `isfinite`) | `graph.py:4587`, `peer_earnings.py:50`, `api/services/grid.py:78`, `financial_values.py:156,417` | `test_analytics.py:67,76` |
| `parse_label` | `:255` | `(str) -> (year, quarter\|None)\|None` | `Q3 2026` / `FY2025`; regex `^(?:Q([1-4]) (\d{4})\|FY(\d{4}))$` via `.match` | pure; Python `$` also matches before a trailing `\n`; `\d` accepts Unicode digits | `graph.py` x5, `bridge.py` x2, `_Grid` | `test_analytics.py:255` |
| `year_ago_label` / `prior_quarter_label` | `:265` / `:273` | `(str) -> str\|None` | `FY{y-1}` / `Q{q} {y-1}`; `Q{q-1} {y}`, Q1 wraps to `Q4 {y-1}` (FY labels have no prior quarter) | pure | `demo_data`, `bridge`, `company_metrics:213`, `financial_values:179,462` | `test_analytics.py:97,255` |
| `DerivedFact` (dataclass) | `:192` | see section 3 | | | | |
| `Analysis` (dataclass) | `:232` | `{derived: list[dict], notes: list[str], movers: list[str], headline: list[dict], series: dict[str, dict]}` | | | | |
| `_Grid` | `:281` | `__init__(tables, start=1)`, `cell`, `value`, `period`, `next_id` | cell index by `(line_key, period_label)`; `periods` keyed by label (**first statement wins**, income first); `quarters` / `years` sorted by `(year, quarter)` / year, only labels that `parse_label` accepts; cells without an `evidence_id` are skipped. `next_id()` allocates `D{counter}` and increments (**mutable**; id order = creation order = part of the output contract) | `int` counter | `graph.py:1595,1686`, `bridge.py` | `test_analytics.py:54` |
| `_fact` | `:328` | factory for `DerivedFact` | `display="multiple"` iff `key in MULTIPLE_KEYS`; `start` defaults to the period's start | | internal | |
| `trailing_labels` | `:343` | `(grid, label, count=4) -> list[str]\|None` | quarter + 3 priors, newest first, only if every label is a column | | internal | `test_ttm_periods.py` |
| `trailing_window` | `:355` | `(cells:list[dict]) -> (start,end)\|None` | **TTM start/end proof.** Exactly 4 cells, each `{unit=='USD', value finite non-bool int/float, start, end}` ISO strings that **round-trip**; each quarter `80 <= (end-start).days+1 <= 100`; consecutive (`end+1 day == next start`); total `350 <= (last.end-first.start).days+1 <= 380`; earnings cells must be `compatible_earnings`. Returns chronological first start and last end | date math, no float math | `graph.py:8863`, `ttm_facts` | `test_ttm_periods.py:24,30,134`, `test_ttm_period_acceptance.py` |
| `_matching_windows` | `:379` | `(*facts) -> bool` | all facts valid and share `(start,end)` | | internal | `test_ttm_periods.py:81` |
| `ttm_facts` | `:384` | `(grid) -> (list[DerivedFact], index)` | trailing-four-quarter sums for 11 lines + `free_cash_flow_ttm` (`ocf-capex`) + `capital_returned_ttm` (`buybacks+dividends`) | `sum(float(...) for cell in reversed(cells))` **newest-first order** with Neumaier (`:405`); formula/ids chronological; `valid_period` flag from `trailing_window` and window end == label end and net-income compat | `analyze` | `test_analytics_solvency.py:55`, `test_ttm_periods.py`, `test_ttm_period_acceptance.py` |
| `growth_facts` | `:442` | `(grid) -> list` | YoY (quarters + years), QoQ (5 lines), CAGR (first to last year) | `(now-then)/abs(then)`, skip when `then == 0` (exact); CAGR needs `years>0` and both values `> 0`; `(end/start)**(1.0/years)-1` | `analyze` | `test_analytics.py:85,97,104` |
| `_ratio_facts` | `:497` | `(grid, key, label, kind, numerator, denominator, aliases, unit='ratio', formula_words=None)` | generic `top/bottom` per period | skip if bottom missing, `== 0`, or (`key=='cash_conversion'` and bottom `<= 0`) (`:505`) | margin / expense / tax / conversion | `test_analytics.py:114` |
| `margin_facts` | `:515` | `(grid)` | gross / operating / net margin = line / revenue | via `_ratio_facts` | `analyze` | `test_analytics.py:114,141` |
| `expense_ratio_facts` | `:522` | `(grid)` | R&D, SG&A, opex, capex over revenue | | `analyze` | indirect |
| `tax_rate_facts` | `:529` | `(grid)` | `income_tax / pretax_income` | | `analyze` | **no test mentions it** |
| `_amount_facts` | `:535` | `(grid) -> (list, index)` | `free_cash_flow`, `capital_returned`, `cash_and_securities` (`sum`), `working_capital`, `total_debt` (`sum`, needs long_term_debt + at least one more part), `net_cash` / `net_debt` (positive magnitude; `net_cash` when `liquid >= debt`) | compensated `sum` on `:567,599` | `analyze` | `test_analytics.py:123,275`, `test_analytics_solvency.py:64,129` |
| `_value_by_id` | `:636` | `(grid, index, evidence_id) -> float` | resolve F/D id | linear scan; raises `KeyError` | internal | |
| `_dependent_ratio_facts` | `:647` | `(grid, index)` | cash/OCF coverage of debt, capital returned vs FCF/OCF, equity roll-forward (`residual`), YoY of total debt and cash pile, `fcf_margin`, `debt_to_equity`, `debt_to_assets` | quarter columns use TTM facts, year columns use the fiscal-year cell; guards: `debt.value` truthy, `fcf_year.value > 0`, equity / assets truthy | `analyze` | `test_analytics_solvency.py` (9) |
| `_roe_window` | `:807` | `(income:DerivedFact, current:dict, prior:dict) -> bool` | quarterly ROE gate: both equity cells finite, ISO round-trip dates, USD, **no start** (instants), `current.end == income.end`, `prior.end + 1 day == income.start`, `current+prior > 0` | | `returns_and_credit_facts:851` | indirect (`test_ttm_periods.py:88,115`) |
| `returns_and_credit_facts` | `:824` | `(grid, index)` | ROE, ROA, asset turnover, equity multiplier, net margin (period), DuPont, ROIC, EBITDA, debt/EBITDA, net debt/EBITDA, interest coverage, reinvestment rate, capex/OCF, dividend coverage, efficiency ratio, provision/revenue | `flow()` picks `*_ttm` for quarters, the year cell for years. ROE emitted if `eq_now+eq_then != 0`; for quarters `valid_period` needs `_roe_window`; **for years no positivity check** (negative average equity gives a negative ROE). ROIC needs `invested>0` and `0 <= tax < 1`. `equity_multiplier.op` is overwritten to `ratio_sums` with 4 inputs (`:882-883`) | `analyze` | `test_returns_credit.py` (5), `test_ttm_periods.py:88,95,115` |
| `conversion_and_liquidity_facts` | `:980` | `(grid)` | `cash_conversion` (OCF / net income, NI `> 0`), `current_ratio` | | `analyze` | `test_review.py`, `test_earnings_semantics.py:126` |
| `_by_key` | `:998` | `(facts) -> dict[(key,label)] -> fact` | last wins on duplicates | | internal | |
| `change_facts` | `:1002` | `(grid, facts)` | pp change of 7 margin/expense ratios YoY; 4 growth gaps; 4 growth accelerations | `(now-then)*100` | `analyze` | `test_analytics.py:141`, `test_analytics_solvency.py:110` |
| `streak_and_inflection_facts` | `:1055` | `(grid, facts)` | consecutive YoY rises/declines, quarter where growth changed sign | sign test `value >= 0` (zero counts as growth); `float(len(streak))` | `analyze` | `test_analytics.py:153,243` |
| `seasonality_facts` | `:1099` | `(grid)` | each quarter's share of the latest year with all four quarters | `cell/total`, `total` compensated sum, skip when total `== 0` | `analyze` | `test_analytics.py:162` |
| `largest_movers` | `:1125` | `(grid, facts, limit=4) -> list[str]` | top YoY moves of the latest quarter by `abs(value)`; excludes `shares_diluted` | stable sort descending | `analyze` | `test_analytics.py:170` |
| `data_notes` | `:1139` | `(tables) -> list[str]` | prose notes (derived Q4/YTD, untagged lines, restatements, unit changes) | **presentation**: `f"{v['value']:,.0f}"` (`:1172`), threshold `0.7 * len(tagged_lines)` (`:1157`), insertion order, `sorted(set(...))` | `analyze` | `test_analytics.py:204,266` |
| `_cell_summary` / `headline` / `series` | `:1193` / `:1200` / `:1233` | report-card rows and chart series | `headline` change: `ratio` unit -> `(now-then)*100` pp, else `(now-then)/abs(then)` if `then != 0`; prior period falls back to the previous quarter when the year-ago column is missing (`:1206-1207`) | | `analyze` | `test_analytics.py:180,193` |
| `bridge_facts` | `:1257` | `(grid, index, line, earlier, later)` | change in `line` + signed contribution of each component + residual (`residual_sum`) | `sign*(a-b)`, residual `change - sum(components)` (compensated sum) | `analyze(change=...)` | `test_change_bridge.py:64` |
| `period_safe_facts` | `:1318` | `(grid, candidates) -> (accepted, dropped_count)` | drop facts with `valid_period=False` or any input id not already known | ids allocated **before** this gate, so survivors keep their ids | `analyze` | indirect (`test_ttm_periods.py:102`, `test_ttm_period_acceptance.py:165`) |
| `attribution_safe_facts` | `:1333` | `(grid, candidates) -> (accepted, dropped_count)` | walks the dependency graph to root cells; withholds invalid earnings combos; rewrites label/formula/note/`earnings_*` on survivors (**mutates** facts, regex `(?i)\bnet income\b` replacement) | iterates a Python `set` of ids (`roots`), harmless because compat gate makes the choice order-independent | `analyze` | indirect (`test_earnings_semantics.py`, `test_peer_earnings_acceptance.py`) |
| `analyze` | `:1372` | `(tables, start=1, change=None, review=False) -> Analysis` | orchestrator. **Creation order (= id order):** growth, margins, expense ratios, tax rate, `_amount_facts`, `ttm_facts`, `_dependent_ratio_facts`, `returns_and_credit_facts`, `conversion_and_liquidity_facts`, `change_facts`, `streak_and_inflection_facts`, `seasonality_facts`, [`bridge_facts`], [`review_facts`], then `period_safe_facts`, `attribution_safe_facts`, notes, movers, headline, series | | `demo_data.py:378,413`, `graph.py:1670,1788`, `api/services/financials.py:400`, `eval/analysis_grader.py:97` | `test_analytics.py` (21), `test_review.py`, `test_change_bridge.py` (15), ... |

Analytics-related test files and test counts: `test_analytics.py` 21, `test_analytics_solvency.py` 9, `test_ttm_periods.py` 9, `test_ttm_period_acceptance.py` 11, `test_returns_credit.py` 5, `test_review.py` 10, `test_change_bridge.py` 15, plus `tests/api/test_financials_api.py` 30, `tests/api/test_gross_profit_resolution.py` 24.

### 2.6 DSO and the working-capital cycle: `fa/review.py` (422 lines; called from `analytics.py:1401-1405`)

| Fn | file:line | Purpose | Numeric | Tests |
|---|---|---|---|---|
| `_days_in` | `:91` | `91.25` if label in `grid.quarters` else `365.0` | constants `_QUARTER_DAYS`, `_YEAR_DAYS` (`:43-44`) | `test_review.py:61` (asserts `"91.25 days"` in the formula) |
| `_lookup` | `:95` | derived fact first, then grid cell | | |
| **`working_capital_facts`** | `:210` | per quarter/year: **DSO** `rec/rev*days` if receivables id and `rev` truthy (`:220-225`); DIO `inv/cogs*days` and DPO `pay/cogs*days` if `cogs` truthy; CCC `dso + (dio or 0.0) - dpo` only when both DSO and DPO exist (`:240-247`) | `f64`; formula text via `f"{days:g}"` (`91.25`, `365`) | `test_review.py:61,98`, `test_demo_blueprints.py:64` |
| `articulation_facts` | `:105` | balance-sheet gap, EPS x shares implied income and gap, retained-earnings roll-forward, cash-flow gap | `TIE_TOLERANCE=0.005` and `EPS_TOLERANCE=0.03` are only used in `findings.py:866,875` (not here) | `test_review.py:53,121` |
| `cash_quality_facts` | `:180` | accruals ratio `(ni-ocf)/assets`, SBC/revenue | | `test_review.py:71` |
| `fluctuation_facts` | `:251` | receivables / inventory / deferred-revenue YoY and gap vs revenue growth | `(now-then)/abs(then)` (skips `then==0`) | `test_review.py:91` |
| `beneish_facts` | `:283` | 8 indices + M-score; intercept `-4.84`, weights `(0.920,0.528,0.404,0.892,0.115,-0.172,4.679,-0.327)`, threshold `-1.78`; whole year skipped if any required zero denominator | `score = intercept + sum(w*f.value)` (compensated sum of products) | `test_review.py:80,98` |
| `review_facts` | `:358` | orchestrator; indexes each fact before fluctuation/Beneish | | `test_review.py:44` |
| `REVIEW_RE`, `PLAYBOOK`, `SEARCH_QUERIES`, `CAM_DESCRIPTION_RE`, `is_review_question`, `screen_note` | `:50-422` | question routing and prose; **not calculation** | | leave in Python |

### 2.7 EV / valuation: `api/services/company_metrics.py`

| Fn | file:line | Pure? | Notes | Tests |
|---|---|---|---|---|
| `_valuation_figures(builder, observation)` | `:290-343` | **not pure**: needs a `FinancialValueBuilder` over pydantic `FinancialsOut` and a `MarketObservation` | Six figures: `pe` price/EPS, `ps` cap/TTM revenue, **`ev_ebitda` `(cap+debt-cash)/ebitda`** (`:307`), `fcf_yield`, `earnings_yield`, `dividend_yield`. Guard order `:318-341`: any missing input; price `<= 0`; market input `<= 0`; currency != `"USD"`; no `observed_at`; no source closure; market observed before a required `period_end` or `filed_date` (ISO **string** comparison with the observation date); last input `<= 0` (EPS for P/E, revenue for P/S, TTM EBITDA for EV/EBITDA, market cap for the yields) or `earnings_yield` EPS `<= 0`; EV also requires `cash.period_end == debt.period_end == ebitda.period_end` (`:334`); result must be finite | `tests/api/test_company_metrics_api.py:164,172,177,182` (P/S, refusals, bundle, zero cap). **No test asserts an `ev_ebitda` value** |
| `_observation` | `:271` | **clock** (`datetime.now`) for synthetic mode | demo market inputs | `:226` |
| `_bounded_stats`, thread pool | `:240-268` | **network + threads** (yfinance) | | `:248` |
| `_performance_rows`, `_months_before` | `:346-377` | pure over bars; calendar-month arithmetic with day clamp (`calendar.monthrange`) | `close[end]/close[start]-1`; relative pp `(a-b)*100`; start must be within 7 days before the target | `:191-209` |
| `_peer_median`, `_peer_reading` | `:112-183` | pure + `statistics.median`; 45-day period alignment (`:128`) | | `:152` |

### 2.8 Shared value builder: `api/services/financial_values.py` (485 lines)

Mostly pydantic/citation plumbing (tier 3), but it contains the second TTM implementation and all metric formulas.

| Fn | file:line | Purpose / rules | Impure bits |
|---|---|---|---|
| `trailing_year_start` | `:19` | four `(start,end)` ISO strings, each `end >= start`, contiguous (`start[i] == end[i-1]+1d`), span `350 <= days+1 <= 380`; returns first start. Uses plain `date.fromisoformat` (accepts compact dates, unlike `analytics.trailing_window`) | pure |
| `FinancialValueBuilder.window` / `trailing_start` / `annual_value` / `flow` | `:176,185,189,201` | build the 4-quarter window through `prior_quarter_label`; TTM flow = `derive(... op="sum")`; annual EPS only if a filed annual matches the window end and start | pure over built data |
| `derive` | `:132` | the only place a metric value is computed: `analytics.recompute({"op","inputs"}, ...)`, `positive_denominator` guard (`points[-1].value <= 0`), earnings-scope checks, writes a `Citation` with id `DM-{key}-{mode}-{label}` | mutates `self.citations`; sha not used here |
| `field`, `existing`, `point`, `_point`, `change` | `:110,412,431,439,475` | metric catalogue arithmetic: margins / FCF / cash conversion / ROE / net cash / debt-to-EBITDA / YoY change (`pp_change`, `diff`, `growth`; growth rejects prior `== 0`) | |
| `_gross_margin`, `gross_profit` | `:398,367` | filed subtotal preferred, else `revenue - cost` only if no financial-activity lines; TTM = sum of four verified quarters, margin = sum / sum | |
| `_currency_source_graph` | `:243` | validates a source tree (concept / unit / dates / accession regex `\d{10}-\d{2}-\d{6}` / SEC URL prefix) | **clock**: `datetime.now(timezone.utc).date()` at `:301` (filing date must not be in the future) |
| `bundle`, `sources`, `earnings_attribution` | `:98,73,52` | evidence graph + `sha256(json.dumps(..., sort_keys=True))[:16]` | hash over pydantic dumps |

Callers: `api/services/company_metrics.py`, `api/services/financials.py:353`, `api/services/grid.py:108`. Tests: `tests/api/test_company_metrics_api.py` (31), `test_gross_profit_resolution.py` (24), `test_metric_peer_population.py` (16), `test_statement_coverage.py` (6), `test_financials_api.py` (30).

### 2.9 Change bridge: `fa/bridge.py` (147 lines)

| Item | file:line | Notes |
|---|---|---|
| `BRIDGES` (6 lines: operating cash flow, net income, operating income, gross profit, free cash flow, stockholders equity), `_RECONCILIATION` | `:22-46` | data tables of `(component, sign)`; built from the statement catalogue `bridge` roles |
| `bridgeable_line`, `component_label`, `swing_words` | `:65,139,144` | pure lookups (tier 1, tiny) |
| `amounts_in`, `is_change_question`, `change_periods` | `:74,82,92` | **NLP / regex over the question text** (scales `1e12..1e3`, 2 percent matching tolerance `:114`); pure but not a calculation, leave in Python |
| Arithmetic | `analytics.bridge_facts` (`:1257`) | see 2.5 |

### 2.10 Adjacent upstream (not in the five modules, but analytics cannot run without it)

| Fn | file:line | Why it matters to parity |
|---|---|---|
| `statements.build_from_rows` / `canonical_series` / `derive_ytd_quarters` / `_difference` / `spine_periods` / `fill_line` / `restatements` / `quality_flags` / `infer_year_end_month` | `fa/statements.py:753,554,521,501,601,664,685,728,595` | builds the grid analytics reads. `_bucket` duration windows: quarter 80-100, half 170-195, nine-month 260-285, annual 350-380 (`:61-64`, `(end-start).days`, no +1). Net-income gets an extra Q4 fallback `annual - nine-month` (`:578-584`). `infer_year_end_month` uses `Counter.most_common(1)` (first-inserted wins ties). Strongly recommended as tier 2e so goldens can start from raw fact rows |
| `statements.number_cells` | `:783` | mutates tables adding `evidence_id` (`F{n}`) in stable statement/line/period order; required before `analyze` |
| `pipeline._margin_series`, `_year_ago_row`, `_aligned_row`, overview growth | `fa/pipeline.py:1812,1866,1859,1921-1924` | gross margin = `gross/revenue` or `(revenue-cost)/revenue`, revenue `> 0`, equal `start_date`; year-ago row chosen by **fiscal identity** (`fiscal_year-1`, same quarter) |

## 3. Types and shapes

### 3.1 Fact row (DB / fixture), input to `pick_canonical`, `derive_q4`, `statements.*`

```text
{concept: str, unit: str, val: Decimal (live) | float (JSON fixtures),
 start_date: date|None, end_date: date, frame: str|None, form: str|None,
 filed: date|None, accession: str|None, primary_doc: str|None,
 # only on derived rows:
 derived: bool, derived_from: "annual"|"year_to_date", derivation_sources: list[dict]}
```
`derivation_sources[i]` = `{concept, value: Dec|f64, start: str(ISO or ""), end: str, form, filed: str, accession, primary_doc, unit?, derived?, derived_from?, derivation_sources?, earnings_scope?, earnings_scope_basis?}` (recursive).

### 3.2 Statement table (`statements.build_from_rows` output) and cell

```text
table = {statement: "income"|"balance"|"cash_flow", label: str, cik: int|None, year_end_month: int,
         fiscal_identities: dict|None,
         periods: [{key: "Q:YYYY-MM-DD"|"FY:YYYY-MM-DD", kind: "quarter"|"annual", end: str, start: str|None,
                    label: str, fiscal_identity?: identity}],
         lines: [{key, label, unit, kind: "duration"|"instant", flow, tagged: bool,
                  cells: {period_key: cell|None}, missing_reasons?: {period_key: str}}],   # missing_reasons only on net_income
         flags: {not_tagged: [key], missing_quarters: [{line, periods}], restatements: [{line, period, values:[{value, filed, accession}]}],
                 unit_changes: [{line, units}], derived_quarters: [{line, period, from}]}}
cell  = {earnings_scope?, earnings_scope_basis?, value: float, unit: str, concept: str, start: str("" if none), end: str,
         frame: str|None, form, filed: str, accession, primary_doc, derived: bool, derived_from: str|None,
         derivation_sources: [dict], evidence_id: "F{n}" (added by number_cells)}
```

### 3.3 `_Grid` (analytics.py:281)

| Field | Type | Meaning |
|---|---|---|
| `tables` | `dict[str, table]` | input |
| `counter` | `int` | next `D{n}` id (starts at `start`) |
| `cells` | `dict[(line_key, period_label), cell]` | only cells with an `evidence_id` |
| `periods` | `dict[label, period]` | first statement's period wins (income, balance, cash_flow order) |
| `quarters` | `list[str]` | labels with a quarter, ascending `(year, quarter)`, taken from the income table (else first built table) |
| `years` | `list[str]` | `FY` labels ascending |

### 3.4 `DerivedFact` (analytics.py:192) and its serialised form (`to_dict`, `:217`, key order matters only for byte-level output)

| Field | Type | Default / note |
|---|---|---|
| `key` | `str` | e.g. `revenue_yoy`, `gross_margin`, `dso` |
| `label` | `str` | |
| `kind` | `str` | growth, margin, expense_ratio, rate, amount, coverage, conversion, leverage, returns, credit, allocation, change, streak, inflection, seasonality, bridge, tie, quality, days, screen, liquidity |
| `value` | `float` | |
| `unit` | `str` | `ratio`, `USD`, `pp`, `periods`, `days`, `index`, `score` |
| `formula` | `str` | prose with `÷`, `−`, `×` (non-ASCII) |
| `op` | `str` | key of `OPS` |
| `inputs` | `list[str]` | evidence ids (F or D) |
| `period_key`, `end`, `period_label` | `str` | |
| `start` | `str\|None` | window start (TTM start for TTM facts) |
| `line` | `str\|None` | |
| `note` | `str\|None` | |
| `aliases` | `tuple[str,...]` | serialised as list |
| `params` | `dict` | `{years, from}`, `{days}`, `{with_inventory}`, `{sign, from}`, `{intercept, weights}`, `{value}` |
| `evidence_id` | `str` | `D{n}` |
| `display` | `str` | `"percent"` or `"multiple"` |
| `earnings_scope`, `earnings_scope_basis`, `earnings_context` | `str\|None`, `str\|None`, `dict\|None` | serialised only if set |
| `valid_period` | `bool` | **internal**, never serialised |
| (always added) | `"derived": True` | |

`to_dict` key order: `evidence_id, key, label, kind, value, unit, formula, op, inputs, period_key, end, start, period_label, line, note, aliases, params, derived, display, [earnings_scope, earnings_scope_basis], [earnings_context]`.

### 3.5 Other shapes

| Name | Shape |
|---|---|
| Fiscal identity (`fiscal_identity.py:82`) | `{fiscal_year:int, fiscal_quarter:int(1-4), period_kind:"annual"\|"quarter", accessions:[str] sorted, basis:"sec_own_period_focus"}` keyed by ISO end date; whole map is `dict[str, identity]` ordered by key |
| Identity input row | 10 keys listed in 2.2 |
| `source_snapshot` | `{concept, value: Dec\|f64\|int, start:str, end:str, form, filed:str, accession, primary_doc, unit, derived:bool, [derived_from, derivation_sources:[snapshot]], [earnings_scope, earnings_scope_basis]}` |
| Headline row (`analytics.headline`) | `{key, label, latest:{value, unit, period_label, evidence_id}, prior:{...}\|None, change:{value, unit:"pp"\|"ratio"}\|None}` |
| Series (`analytics.series`) | `{chart: {periods:[label], lines:[{key,label,unit,values:[f64\|None]}]}}` |
| `MetricPoint` / `MetricChange` / `ValuationFigure` | pydantic models in `api/metrics_schemas.py`; **do not port** |

## 4. Numeric rules summary

| Topic | Rule (with location) |
|---|---|
| Types | `float` everywhere in analytics/review/bridge/financial_values. `Decimal` only before the cell: `derive_q4`, `_difference`, `source_snapshot` tolerance, `source_fingerprint`; demo books (`fa/demo_financials.py`) are built in `Decimal` and quantised to whole dollars (`:18-19`). `int` for dates, days, counters |
| Explicit rounding | **None** in `fiscal*`, `facts`, `earnings`, `analytics`, `review`, `bridge`, `financial_values`, `company_metrics`: no `round()`, no `quantize`. Display only: `f"{v:,.0f}"` (`analytics.py:1172`), `f"{days:g}"` (`review.py:221-238`), `facts.py:444` `int` if integral. Demo: `abs(value) < 0.5` zeroing at `fa/demo_data.py:423` |
| Division | Python `/` on floats raises `ZeroDivisionError`; the code either guards (`not float(then["value"])`, `rev` truthy) or relies on `recompute` returning None. Rust must mirror: never return inf/NaN from a guarded path |
| Exponent | only `cagr`: `(end/start) ** (1.0/years) - 1` (libm `pow`) |
| Summation | CPython 3.12+ compensated float `sum()`: see section 8 |
| Equality | `math.isclose(..., rel_tol=1e-9, abs_tol=1e-6)` in `financial_values.py:121,290,422`; `1e-9` in `peer_earnings.py` |
| Thresholds (constants to port verbatim) | `MONTH_END_SLACK_DAYS 20`; quarter 80-100 and annual 350-380 days (two conventions: `(end-start).days` in `facts/statements`, `days+1` in `trailing_window`, `trailing_year_start`, `comparable_headline_periods`); half 170-195, nine-month 260-285; `MAX_IDENTITY_ROWS 2000`; fy 1900-2200; depth 16; snapshot budget 256; earnings budget 1024 and 2-256 children; restatement tolerance `0.005*max(abs,1)` (`statements.py:709`); question-amount match `0.02*max(abs,1)` (`bridge.py:114`); `QUARTER_DAYS 91.25`, `YEAR_DAYS 365.0`; Beneish constants; peer period window 45 days (`company_metrics.py:128`); performance start tolerance 7 days (`:367`) |

## 5. Dependency graph

```text
fiscal.py            (leaf)                       <- statements.period_label/spine_periods/infer_year_end_month, tables, graph, pipeline, financials
fiscal_identity.py   (leaf; load_* = DB)          <- statements.spine_periods, tables, pipeline, graph, calendar_context
earnings.py          (leaf)                       <- facts.source_snapshot/derive_q4, statements._difference/_cell, analytics.trailing_window/ttm_facts/attribution_safe_facts, peer_earnings, financial_values, pipeline

facts.pick_canonical (leaf)                       <- facts.get_metric, statements.canonical_series, ownership
facts.source_snapshot -> earnings.earnings_metadata
facts.derive_q4       -> earnings.{is_earnings,compatible_earnings}, facts.source_snapshot
facts.source_fingerprint, validate_filed_source_identity (leaves)
facts.get_metric      -> _fetch (DB), pick_canonical, derive_q4

statements.canonical_series -> pick_canonical, derive_q4, derive_ytd_quarters -> _difference -> earnings
statements.spine_periods    -> fiscal.fiscal_label, fiscal_identity.label
statements.build_from_rows  -> canonical_series, spine_periods, fill_line, quality_flags -> restatements
statements.number_cells     (adds F ids)  ==> grid input

analytics leaf helpers: parse_label, year_ago_label, prior_quarter_label, OPS, recompute
analytics._Grid -> parse_label, statements.STATEMENTS
analytics.trailing_labels -> prior_quarter_label
analytics.trailing_window -> earnings.{is_earnings,compatible_earnings}
analytics.ttm_facts       -> trailing_labels, trailing_window, _matching_windows, _fact, line_item
analytics.growth_facts / _ratio_facts / margin_facts / expense_ratio_facts / tax_rate_facts / _amount_facts -> _fact, year_ago_label, prior_quarter_label
analytics._dependent_ratio_facts -> _value_by_id, OPS["residual"], _fact           (needs _amount_facts + ttm_facts indexes)
analytics.returns_and_credit_facts -> _roe_window, _fact                           (needs ttm index, effective_tax_rate from tax_rate_facts via index)
analytics.change_facts, streak_and_inflection_facts -> _by_key, _fact              (need growth + margin facts)
analytics.bridge_facts    -> fa.bridge.BRIDGES, component_label, _fact
review.* (DSO etc.)       -> analytics._fact/_Grid/year_ago_label, statements.line_item
analytics.period_safe_facts, attribution_safe_facts -> earnings.*                    (gate everything, run last)
analytics.analyze         -> all of the above in the fixed order listed in 2.5
analytics.headline/series/largest_movers/data_notes -> _by_key, line_item

financial_values.* -> analytics.recompute, prior_quarter_label, year_ago_label, earnings.*, statements.line_item
company_metrics._valuation_figures -> financial_values.FinancialValueBuilder, MarketObservation (I/O elsewhere)
pipeline.overview / _margin_series -> statements.canonical_series, analytics.OPS, earnings, fiscal_identity (DB around it)
```

## 6. Proposed port order

| Tier | Port | Items (in suggested order) | Input shape | Why |
|---|---|---|---|---|
| **1** pure scalar / period math | 1a | `fa/fiscal.py` all 7 functions + constant | `date`, ints, strings | smallest, 26 call sites, hand-checkable, most-quoted edge cases (52/53-week) |
| | 1b | `parse_label`, `year_ago_label`, `prior_quarter_label` | strings | used by every period lookup |
| | 1c | `OPS` (28 ops) + `recompute` with exact Python error semantics + CPython float `sum` helper | `Vec<f64>` + small params | the verifier's recomputation language; unlocks shadow-mode checks on every derived fact |
| | 1d | `fiscal_identity._date/_cik/resolve_identities/label` | row structs | pure, string/date logic, 14 tests |
| | 1e | `earnings` constant maps, `concept`, `is_earnings`, `equity_scope`, `ratio_context`, `comparable_headline_periods` | small structs | prerequisites of 1f |
| | 1f | `trailing_window`, `financial_values.trailing_year_start`, `facts.pick_canonical`, `default_unit`, `normalize_ticker`, `METRICS`/`_DURATION_DAYS` data, DSO/DIO/DPO/CCC scalar formulas (`rec/rev*days`), margin / growth / pp scalar formulas, EV scalar `(cap+debt-cash)/ebitda` with its guard order | cells / rows | the exit-evidence set: fiscal calendar, periods/TTM, margins, DSO, EV, all as scalar functions |
| **2** structured grids and facts | 2a | `source_earnings_scope`, `compatible_earnings`, `earnings_metadata` (recursive trees, budget, depth) | JSON trees | needed by derive_q4 and TTM |
| | 2b | `derive_q4` (Dec lane via `rust_decimal`, float lane via Neumaier), `source_snapshot` | fact rows | edge-case heavy; golden-able from `apple_facts.json` |
| | 2c | `_Grid`, `_fact`/`DerivedFact` + id allocator, `ttm_facts`, `growth_facts`, `_ratio_facts` (margins, expense, tax), `_amount_facts` | statement tables (3.2) | smallest vertical slice that yields user-visible TTM / growth / margin facts |
| | 2d | `_dependent_ratio_facts`, `returns_and_credit_facts`, `conversion_and_liquidity_facts`, `change_facts`, `streak_and_inflection_facts`, `seasonality_facts`, `largest_movers` | | |
| | 2e | `period_safe_facts`, `attribution_safe_facts`, `analyze` (fixed creation order), `headline`, `series` | | gating must exist before output can equal Python's |
| | 2f | `review.working_capital_facts` (DSO/DIO/DPO/CCC), other `review.*`, `bridge_facts` + `BRIDGES` data | | |
| | 2g | `statements` period logic (`canonical_series`, `derive_ytd_quarters`, `_bucket`, `spine_periods`, `restatements`, `infer_year_end_month`, `build_from_rows`, `number_cells`) | raw fact rows | lets goldens start at raw rows; large; do after 2e if the shadow switch must also cover statement building |
| | 2h (optional, low value) | `source_fingerprint`, `validate_filed_source_identity` | | pure, but needs `str(float)`-exact Decimal text and ASCII-escaped canonical JSON; only port if the Rust gateway must mint evidence ids |
| **3** leave in Python | | `facts.lookup_company/load_companyfacts/_fetch/get_metric/get_metric_for_frame/latest_common_frame/financial_metric_tool`, `fiscal_identity.load_identities` (all DB / network); `data_notes`, `PLAYBOOK`, `REVIEW_RE`, `SEARCH_QUERIES`, `ratio_context` prose, alias tuples (ship as data, not logic); `bridge.amounts_in/is_change_question/change_periods` (NLP); `FinancialValueBuilder` (pydantic Citation graph, hashing, `datetime.now` at `:301`); `company_metrics._valuation_figures` guards that touch `MarketObservation` (extract only the arithmetic, 1f); `_performance_rows`, `_peer_median`, thread pool / yfinance; `peer_earnings.comparison_scope/sentence_problems` (regex over prose) | | I/O, presentation or schema-bound |

## 7. Edge cases already handled (or not)

| Edge case | Status | Where | Test |
|---|---|---|---|
| 52/53-week fiscal year-end (early-month spill) | handled | `fiscal.py:25,30-39,42-48`; `statements.py:597`; `fiscal_year_bounds` slack `:73-84` | `test_fiscal.py:20` (`0903` Micron, `0102`, `0926`), `:41` (Jan 3 2026 -> `(2025, 4)`) |
| 52/53-week quarter lengths in TTM (91/98/92/90-day quarters) | handled | `analytics.py:361-376` (80-100 days inclusive each, 350-380 span) | `test_ttm_periods.py:24` params `(91,91,91,91) (98,91,91,91) (91,92,92,90)` |
| Shifted real calendars (Apple 2022-09-24 .. 2026-06-27) | handled via actual dates | `apple_facts.json` replays | `test_analytics.py`, `test_ttm_periods.py:55` |
| Fiscal-year change / transition period | partial | duplicate `(fy,fq,kind)` at different ends are **both withheld** (`fiscal_identity.py:86-95`); instants promoted to annual only on proven annual ends (`statements.py:605-611`); durations outside the bucket windows are dropped (`statements.py:476-485`); remainder not a quarter -> no Q4 (`facts.py:267`). Stub periods are not modelled | `test_fiscal_identity.py:71,76`, `test_statements_fiscal_identity.py:73,89`, `test_source_provenance.py:112` |
| Fiscal name unproven | handled | `label()` returns `Quarter ended <ISO>`; `parse_label` -> None so the period leaves `grid.quarters/years`: no growth, TTM or ROE for it | `test_statements_fiscal_identity.py:38`, `test_fiscal_identity.py:37` |
| Missing quarters in a TTM window | handled | `trailing_labels` None when a prior label is not a column (`analytics.py:343-352`); `ttm_facts` skips on a `None` cell (`:397`); `trailing_window` rejects gaps/overlaps; `financial_values.flow` (`:205-213`) | `test_ttm_periods.py:30` (12 mutations), `test_company_metrics_api.py:99,106` |
| Missing quarter for Q4 derivation | handled | `derive_q4` needs exactly 3 inside, contiguous (`facts.py:254-268`) | `test_facts_logic.py:79,88`, `test_source_provenance.py:105` |
| Non-additive metrics (EPS, share counts) | handled | never Q4/YTD-derived (`facts.py:337`, `statements.py:571-575`); TTM EPS only from a matching filed annual (`financial_values.py:189-199`) | `test_facts_logic.py:12`, `test_statements.py:96,104`, `test_company_metrics_api.py:86,91` |
| Restatements | partial | latest filed value wins after frame preference (`facts.py:145-151`); flagged when values differ > 0.5% across distinct filing dates for the same concept and bucket (`statements.py:685-720`); noted in `data_notes` (`analytics.py:1169-1174`). **Not handled:** no check that a derived Q4 mixes values from one filing vintage | `test_statements.py:190,203,241` |
| Near-zero / zero denominators | partial, exact-zero only | growth skips `then == 0` (`analytics.py:449,461,472`; `financial_values.py:479`; `pipeline.py:1921,1943`); ratios skip `bottom == 0` (`:505`); `cash_conversion` needs denominator `> 0`; ROIC needs invested `> 0`; debt/EBITDA needs EBITDA `> 0` (`:917`); interest coverage needs interest `> 0` (`:930`); dividend coverage needs dividends `> 0`; `derive(..., positive_denominator=True)` (`financial_values.py:136`). **No epsilon-style near-zero threshold exists anywhere** | `test_company_metrics_api.py:113` |
| Negative / zero base growth | handled | uses `abs(base)` so an improving loss is positive (`analytics.py:128`; `pipeline.py:1921-1922`); CAGR requires both ends `> 0` (`:484-485`) | `test_earnings_semantics.py:48` |
| Near-zero **estimate** / earnings surprise suppression | **not handled; feature does not exist** | finding 1 | none |
| Mixed earnings attribution | handled | `earnings.py:24-48`; withheld facts counted in `analyze` notes (`analytics.py:1412`) | `test_earnings_semantics.py`, `test_peer_earnings_acceptance.py` (19) |
| Dependent facts must not renumber | handled | ids allocated before gating (`analytics.py:1318-1330`) | `test_ttm_periods.py:102`, `test_ttm_period_acceptance.py:165` |
| Asymmetric ROE validity (quarter needs positive equity sum and exact bracketing; year does not) | present behaviour, preserve | `analytics.py:847-851` vs `:807-821` | `test_ttm_periods.py:88,95,115` |

## 8. What makes exact Rust parity hard

| Hazard | Where | Mitigation |
|---|---|---|
| **Compensated `sum()`** (Neumaier / Kahan-Babuska, CPython 3.12+; int items before the first float are summed exactly then promoted; compensation is added at the end only if finite) | `OPS` `sum/residual_sum/share_of_sum/beneish`; `ttm_facts:405`; `_amount_facts:567,599`; `seasonality:1109`; `bridge_facts:1309`; `derive_q4` float lane | write one `py_sum(&[f64])` mirroring `Python/bltinmodule.c` (`t=f+x; c += if |f|>=|x| {(f-t)+x} else {(x-t)+f}; f=t`; finish `if c != 0 && c.is_finite() { f += c }`). Note summation **order** is fixed per call site (TTM sums newest-first) |
| **Decimal vs float lanes** for Q4/YTD | `facts.py:269`, `statements.py:501-503` then `float()` | model rows as an enum `{Dec, F64}`; golden both lanes (fixtures are float, live is Decimal). Python Decimal context prec is 28; `rust_decimal` has a 96-bit mantissa (~28 digits), fine for XBRL magnitudes but check overflow of `numeric` values with more than 28 digits |
| `str(float)` / `Decimal(str(x))` / `format(Decimal, "f")` | `source_snapshot:201-203`, `source_fingerprint:217-219` | shortest round-trip repr then exponent expansion; `ryu`-style digits; Python `repr` uses exponent form from 1e16 and below 1e-4, Rust never does |
| Canonical JSON hash | `source_fingerprint:224` | `ensure_ascii=True` (escapes non-ASCII as `\uXXXX`, surrogate pairs for astral chars), `sort_keys`, compact separators; serde_json differs by default |
| `**` (`powf`) | `cagr` only | libm `pow` may differ in the last ulp across glibc / Apple libm / wasm `libm`; allow a documented 1 ulp tolerance for `*_cagr` and for any `recompute` of it, exact elsewhere |
| Basic IEEE ops | everything else | bit-exact if evaluation order is copied literally (e.g. `v0/v1*days` is `(v0/v1)*days`; `v0*(1-v1)/(v2+v3)` left to right); Rust does not fuse multiply-add by default, keep it that way (no `-C target-feature=+fma` contraction, no `mul_add`) |
| Python exceptions as control flow | `recompute` catches 5 exception types; `derive_q4` catches `ValueError`; `peer_earnings` etc. | map to `Option`/`Result` with the same triggers: float `/0`, complex result of negative `**` fractional, `**` overflow, missing id, non-numeric input |
| Inf/NaN | Python `*` and `+` overflow to inf silently; `float('nan')` possible from input; `json.dumps` emits `NaN`/`Infinity` (invalid JSON) | callers guard with `math.isfinite` in some paths only (`trailing_window`, `financial_values.derive`); copy each guard, and make the golden loader reject non-finite |
| Date parsing | `date.fromisoformat` (3.11+ accepts compact `20250331` and ISO-week `2025-W13-1`; rejects `2025-03-31T00:00`; verified) | some sites guard with a round-trip check (`fiscal_identity._date`, `trailing_window`, `_roe_window`); others do **not** (`trailing_year_start`, `validate_filed_source_identity`, `comparable_headline_periods`, `peer_earnings`). Reproduce per site: strict `YYYY-MM-DD` parser plus a flag for the lenient sites |
| Day-count conventions | `(end-start).days` (facts, statements) vs `days+1` (trailing, headline) | two helpers, boundary goldens at 79/80/99/100/101 and 349/350/380/381 |
| Python modulo and floor division | `fiscal_label` (`% 12`, `// 3`), `_months_before` (`divmod`) | `rem_euclid`, `div_euclid` |
| Regex semantics | `parse_label` `^..$` with `.match` (`$` matches before a trailing `\n`; `\d` is Unicode); `fiscal_year_end_month` `\d{4}` Unicode digits; `\bcalendar\b` | use ASCII-only classes in Rust and add goldens for `"Q3 2026\n"` and non-ASCII digits to document the (intended or accidental) difference |
| Stable-sort and tie semantics | `pick_canonical` (`sorted(reverse=True)` keeps input order on exact ties), `get_metric` sort, `largest_movers`, `Counter.most_common(1)` (first inserted wins) | use stable sorts; for descending use a reversed comparator, not `reverse()` after sort; preserve insertion order with `Vec`/`IndexMap`, never `HashMap` iteration |
| Insertion-ordered dicts | `Grid.cells`, `index`, `periods` (first label wins), `_by_key` (last duplicate wins), `to_dict` key order | `IndexMap`; document first-wins vs last-wins per use |
| Object identity | `source_snapshot` / `source_earnings_scope` cycle detection by `id(row)`; `attribution_safe_facts` iterates a `set` | use node indices or pointer identity; set order is irrelevant there only because of the compatibility gate |
| Mutable shared state | `_Grid.counter`, shared budget list `[256]`/`[1024]`, `attribution_safe_facts` mutating `DerivedFact` text, `get_metric` mutating rows, `statements.number_cells` mutating tables | pass explicit `&mut` context; copy before gating if goldens need pre-gate values |
| Text produced by calculations | formulas use `÷ − ×` (non-ASCII), `f"{days:g}"`, `f"{v:,.0f}"` (round-half-even on the exact binary value; `1234567.5 -> 1,234,568`, `2.5 -> 2`, `3.5 -> 4`), regex replacement of `net income` in labels | port the strings verbatim; implement `%g` and thousands/half-even formatting explicitly or compare numerics only and keep prose in Python |
| Python 3.12 vs 3.14 | prod 3.12.10, venv 3.14.6 | generate goldens under both; they should be identical, diff them |
| Unicode `str.upper()` | `normalize_ticker` | Rust `to_uppercase` follows the same special-casing for most inputs; add goldens for `ß`, dotted/dotless i |
| `round()` | not used in any in-scope module | no banker's-rounding risk in calculations; only the display formats above |

## 9. Real inputs a golden-capture script can replay (no DB, no network)

| Path | Contents | Drives |
|---|---|---|
| `tests/fixtures/apple_facts.json` (358 KB) | 1369 raw SEC fact rows (`concept, unit, val(float), start_date, end_date, frame, form, filed, accession, primary_doc`): 37 concepts, units USD 1193 / USD/shares 88 / shares 88, period ends 2022-09-24 to 2026-06-27, 10-Q 1061 / 10-K 308, 900 rows with a start date. Real Apple 52/53-week September calendar. Used by 17 test files (`test_analytics*.py`, `test_ttm_periods.py`, `test_review.py`, `test_returns_credit.py`, `test_change_bridge.py`, `tests/api/test_company_metrics_api.py`, ...) | `statements.build_from_rows(rows, stmt, Horizon(8,5))` for the three statements, `statements.number_cells`, `analytics.analyze(tables, review=True/False, change=...)`, `facts.pick_canonical`, `derive_q4`, `get_metric` core (with `_fetch` patched), `fiscal_label` on every period end. Load dates with `date.fromisoformat` as in `tests/test_analytics.py:17-35`. Fiscal identities: pass `None` (legacy convention) as the tests do |
| `fa/demo_financials.py` `raw_rows(ticker)` / `built_statements(ticker)` | pure offline synthetic books, **Decimal** values quantised to whole dollars, calendar quarters 2021Q1 to 2026Q2 for every demo ticker (`demo_data.COMPANIES`) | Decimal-lane goldens for `build_from_rows` and `analyze`, bank-pack lines |
| Inline synthetic builders in tests | `tests/test_ttm_periods.py:11-21` (`quarters(lengths, start)`), `tests/test_facts_logic.py`, `tests/test_source_provenance.py` (`ytd_rows()`, `normalized_q4()`), `tests/test_fiscal_identity.py:anchor()`, `tests/test_statements.py` (restatement, unit change, missing quarter rows), `tests/test_earnings_semantics.py`, `tests/test_review.py` (synthetic review rows) | import the helper modules from the golden script to enumerate the edge cases (52/53-week, YTD, restatement, missing quarter, mixed attribution) without copying them |
| `docs/research-benchmark/ISSUER-COVERAGE-2026-09-08.json` (2.2 MB) | 20 real issuers with `fiscal_year_end_metadata` MMDD: AAPL 0926, AMZN 1231, F 1231, GOLD 0630, GOOGL 1231, GS 1231, HOOD 1231, META 1231, MSFT 0630, **MU 0903**, NVDA 0131, TSLA 1231, **LULU 0202**, HPE 1031, LOW 0131, HD 0131, **JNJ 0103**, JPM 1231, XOM 1231, DHI 0930; also per-issuer filing/fact counts | `fiscal_year_end_month` goldens on real MMDD strings (LULU/JNJ/MU are the 52/53-week spill cases). The rest of the research-benchmark JSON (`GOLD/HPE-SOURCE-PACK`, `BASELINE-INVENTORY`, `GOLD-RESEARCH-EVIDENCE`, `HPE-RECOVERY-PREPARED`, `FORD-STRUCTURED-SOURCE`) is source-pack / inventory metadata with no fact rows, not usable as numeric inputs |
| `docs/research-benchmark/TTM-DEPENDENT-PERIOD-INVENTORY-2026-09-08.json` | listed as untracked in the main checkout's git status; **not present in this worktree**. May hold the real TTM-defect cases (`PEER-TTM-PERIOD-DEFECT-2026-09-08.md` describes the repaired defect) | ask the main loop to commit or copy it if wanted as a golden input |
| `tests/fixtures/overview_headline_provenance_2026-09-10.json` (9.7 KB) | real headline provenance for IBKR Q2 2026 revenue (filed) and MSFT Q4 2026 revenue (derived Q4 with 4 accessions and nested `SD-/SF-` ids) | `source_snapshot`/`source_fingerprint` shape, `comparable_headline_periods`, derived-Q4 structure |
| `eval/analysis_fixtures.jsonl` (30 rows) | planner outputs incl. `fiscal_year_end_months`, `calendar_frame`, `question` | `label_is_calendar` over 30 real questions (none contain "calendar" in the question text, so it is mostly a negative set; add synthetic positives) |
| `eval/golden_numeric.jsonl` (68 rows, 6 tickers, 9 `derived`) | **expected outputs** only: `metric, expected_value, unit, period_end, expected_accession, derived` captured from the live DB by `eval/build_numeric_golden.py` | cross-check target for `get_metric` period selection and Q4 `derived` flags **if** run against DB (not replayable offline: inputs absent) |
| `eval/golden_analysis.jsonl`, `golden_conversations.jsonl`, `golden_narrative.jsonl`, `golden_unanswerable.jsonl`, `calibration_set.jsonl` | questions and judge outputs, no numeric inputs | not useful for `fa-core` goldens |
| Earnings **surprise** | no fixture exists | n/a |
| EV | no offline fixture; `tests/api/test_company_metrics_api.py` builds `_market()` + `filed_data` in code from `apple_facts.json` | reuse those builders to emit EV goldens (`ev_ebitda` is currently untested, capture it) |

Golden-file guidance: store floats as exact `repr` strings and `float.hex()` (or a u64 bit pattern) beside the number, because JSON round-tripping through a Rust parser is the first place bit-exactness can silently be lost; record the Python version that produced them.

## 10. Open questions (suggested for `docs/handoffs/PENDING-APPROVALS.md`; not written here)

1. **Surprise.** No implementation, data source or spec exists. Needs: formula (`(actual-estimate)/abs(estimate)`? absolute vs percent?), where estimates come from (none are stored; `sql/` has no estimate table), and the near-zero suppression rule (epsilon value, absolute vs relative, behaviour when estimate is zero or sign flips). Until answered, `fa-core` cannot port "surprise"; a Rust function would be new behaviour, not parity.
2. **"EV bridge".** Does it mean (a) enterprise value = market cap + debt - cash (today only implemented as the `ev_ebitda` ratio, no minority interest / preferred / leases, mixed market + filing inputs), or (b) the change bridge (`analytics.bridge_facts`)? Port (b) as-is regardless; (a) needs a decision on whether Rust should expose a standalone EV and which balance components it includes (`docs/DECISIONS-v1.2.md` was not consulted for this scout; check before coding).
3. **Preserve-as-is behaviours to confirm:** annual ROE with negative average equity is emitted (quarterly is withheld); `derive_q4` and `trailing_window` use different day-count conventions; DSO uses fixed 91.25 / 365.0 day counts and period-end receivables; several date parsers accept compact ISO forms. Default stance for the port: reproduce, then list as candidate fixes.
4. **Golden Python version:** generate under 3.12.10 (production) and 3.14.6 (venv) and confirm identical bytes before freezing.
