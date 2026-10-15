# Golden capture for `fa-core` (format `fa-golden-v1`)

Written 2026-10-14 by worker S1.0. Spec: [PHASE1-SPEC.md](PHASE1-SPEC.md) ("Golden format", "Golden inputs").

**Client outcome.** Every verified Python calculation in the phase 1 scope has a committed, exact reference output. Neither a Python change nor the Rust port can then silently change a number.

**Status.** The goldens are implemented and verified locally (Python 3.14.6 and 3.12.13). Nothing is committed or deployed yet. `source_commit` reads `<sha>+dirty` until the main loop commits the new files and regenerates.

## Files and commands

| Path | Role |
|---|---|
| `scripts/capture_calc_golden.py` | The only writer of `tests/golden/calc/*.json`. It also defines the codec, the function registry and the `$ref` resolver that the Python test reuses. |
| `tests/golden/calc/<group>.json` | 62 group files: the 52 below, plus `statements_dte`, `analytics_dte`, `statements_syf`, `analytics_syf`, `statements_xel`, `analytics_xel`, `statements_stx`, `analytics_stx`, `statements_ni` and `analytics_ni` (added 2026-10-15, see the end of this file). |
| `tests/test_calc_golden.py` | Replays every case offline and requires exact equality. A failure names the case and the first differing path, and gives the regenerate command. |
| `fa/valuation.py`, `tests/test_valuation.py` | `ev_to_ebitda` was extracted from `api/services/company_metrics.py` (spec decision 3a). |

```sh
python scripts/capture_calc_golden.py                    # rewrite all groups (no database)
python scripts/capture_calc_golden.py --check            # exit 1 and name each group that differs
python scripts/capture_calc_golden.py --groups 'fiscal,analytics_*'
python scripts/capture_calc_golden.py --corpus           # re-read corpus inputs from the local copy (read-only)
python scripts/capture_calc_golden.py --out DIR          # write elsewhere (used for the version comparison)
```

- **Without `--corpus` no database is touched.** The corpus statement tables (`statements_<ticker>`) and the corpus raw-row samples (`periods_corpus` args) are recorded inputs. `periods_corpus` and every `analytics_*` result are recomputed from them.
- **`--corpus`** reads `DATABASE_URL` from the main checkout's `.env` (located through `git rev-parse --git-common-dir`) with python-dotenv. It never prints the URL and refuses any non-local host. It connects with `default_transaction_read_only=on`.
- **`--check`** compares everything except the provenance lines `"python"` and `"source_commit"`, so a new commit alone is not a difference.
- **`source_commit`** is the last commit touching the captured modules (`fa/fiscal.py fiscal_identity.py earnings.py facts.py statements.py analytics.py review.py bridge.py valuation.py demo_financials.py demo_data.py`, `api/services/financial_values.py`, the script, the Apple fixture), plus `+dirty` while any of them has uncommitted changes.

## Format notes for consumers (the Rust worker)

The spec's rules apply as written: ISO date strings, `{"$decimal": str(d)}`, `{"$float": "inf"|"-inf"|"nan"}`, tuples as arrays, `error` as the exception class name. A few specifics follow.

- **Layout.** Each file is a JSON object with keys in the order `schema, group, generated_by, python, source_commit, inputs, cases`. Each case has keys `id, fn, args, result, error`, written on one line. Ids are `<fn>/<seq>[-<tag>]`, and the tag names the edge case (for example `trailing_window/0005-quarter-79-days`).
- **Encoding.** The writer uses `ensure_ascii=False` (so `÷ − ×` appear as UTF-8) and `allow_nan=False`. Python ints stay ints and floats stay floats (`1` and `1.0` are different cases). Signed zero is preserved (`-0.0`).
- **Decimals.** No `$decimal` uses exponent notation. All 5,163 of them are in `periods` and `periods_corpus`.
- **`fn` and `args`.** `fn` is the Python function name, and `args` keys are its parameter names. Call `fn(**args)` after decoding. Only these arguments become `date` objects; every other date stays a string, because the function receives strings in production:
  - `fiscal.*`: `period_end`.
  - `pick_canonical` rows and `derive_q4` `annual`/`quarters`: the top-level row keys `start_date`, `end_date`, `filed`. Nested `derivation_sources` keep strings.
- **Private helpers.** `fiscal_identity` also captures `_date` and `_cik`, the strict ISO-date and CIK guards.
- **`statement_tables` is the input builder, not a ported function.** It is the script's composition: `build_from_rows` for the three statements, then `number_cells(start=1)`, as `api/services/financials.py` does. Its result is the numbered tables that `analyze` consumes. Statement building stays in Python for phase 1 (decision 4).
- **One extension, `$ref`.** It is used only in `analytics_*` files:
  - `{"$ref": "<group>#<case id>"}` stands for that case's `result`. `args.tables` of every `analyze` case points at `statements_<source>#statement_tables/0001-...`.
  - `{"$ref": "<group>#<case id>", "field": "derived", "take": N}` stands for `result["derived"][:N]`. The review-off `analyze` result stores its `derived` list this way: it equals the first N facts of the review-on result, because ids are allocated in the same order before the review facts. The capture writes the reference only after checking that exact prefix property, and writes the full list otherwise.
  - `capture_calc_golden.resolve_refs` is the reference implementation.
- **Fidelity.** Every case is computed from the decoded JSON arguments. It is also computed from the original Python objects, and the capture aborts if the two disagree. A stored result is therefore exactly what replaying the JSON produces.

## Groups

| Group | Cases | Bytes | Functions (cases) | Recorded errors |
|---|---:|---:|---|---|
| `fiscal` | 2369 | 335,059 | `fiscal_year_end_month` 46, `nominal_year_month` 677, `fiscal_label` 1298, `in_fiscal_quarter` 147, `in_fiscal_year` 100, `label_is_calendar` 46, `fiscal_year_bounds` 55 | ValueError 3, TypeError 4, OverflowError 1, IllegalMonthError 2 |
| `labels` | 114 | 13,035 | `parse_label` 38, `year_ago_label` 38, `prior_quarter_label` 38 | TypeError 3 |
| `ops` | 112 | 22,622 | `recompute` 112 (all 28 `OPS`) | IndexError 2 |
| `fiscal_identity` | 67 | 41,041 | `_date` 15, `_cik` 11, `resolve_identities` 24, `label` 17 | ValueError 5 |
| `earnings` | 158 | 352,044 | `concept` 22, `is_earnings` 22, `source_earnings_scope` 28, `earnings_metadata` 28, `equity_scope` 8, `compatible_earnings` 8, `ratio_context` 24, `comparable_headline_periods` 18 | none |
| `periods` | 363 | 929,147 | `trailing_window` 37, `trailing_year_start` 18, `pick_canonical` 84, `derive_q4` 224 | TypeError 2 |
| `valuation` | 50 | 25,899 | `ev_to_ebitda` 50 | none |
| `periods_corpus` | 165 | 598,244 | `pick_canonical` 80, `derive_q4` 85 | none |
| `statements_*` (22 files) | 22 | 7,289,622 | `statement_tables` 1 each | none |
| `analytics_*` (22 files) | 45 | 11,099,203 | `analyze` 2 each (3 for `apple_fixture`) | none |
| **Total (52 files)** | **3465** | **20,705,916** | | |

Tier 2 sources: `apple_fixture`, `demo_aapl` and the 20 benchmark issuers.

| Source | statements bytes | analytics bytes | derived facts (review off / on) |
|---|---:|---:|---|
| aapl | 407,910 | 654,287 | 763 / 979 |
| amzn | 329,073 | 481,061 | 554 / 713 |
| apple_fixture | 244,263 | 1,050,148 | 702 / 859 (+ bridge case) |
| demo_aapl | 229,053 | 653,943 | 781 / 985 |
| dhi | 281,203 | 373,894 | 438 / 517 |
| f | 349,621 | 491,195 | 566 / 713 |
| gold | 322,021 | 351,555 | 380 / 503 |
| googl | 393,098 | 558,590 | 654 / 808 |
| gs | 290,770 | 366,171 | 427 / 506 |
| hd | 383,973 | 565,436 | 649 / 843 |
| hood | 400,081 | 323,010 | 354 / 441 |
| hpe | 376,472 | 559,188 | 676 / 816 |
| jnj | 401,556 | 521,987 | 575 / 767 |
| jpm | 289,556 | 295,954 | 317 / 396 |
| low | 354,030 | 526,675 | 629 / 766 |
| lulu | 355,645 | 417,204 | 491 / 604 |
| meta | 385,256 | 503,512 | 589 / 709 |
| msft | 335,763 | 599,706 | 710 / 889 |
| mu | 365,127 | 580,078 | 717 / 858 |
| nvda | 412,928 | 642,566 | 742 / 958 |
| tsla | 352,654 | 573,132 | 676 / 847 |
| xom | 29,569 | 9,911 | 6 / 7 |

## Inputs

| Group | Inputs |
|---|---|
| `fiscal` | **Real year-ends and grids.** The 20 real MMDD year-ends in `docs/research-benchmark/ISSUER-COVERAGE-2026-09-08.json`. Dense period-end grids (month end −3 to +24 days, 2023–2026) for each real year-end month (1, 6, 8, 9, 10, 12). Every month × day 1/20/21/last × all 12 year-end months for 2025.<br>**Real 52/53-week period ends.** AAPL, MU (August year end spilling into September), LULU, LOW, HD, NVDA, JNJ (spilling into January) and HPE.<br>**Malformed and unusual MMDD values.** Leading or trailing space or newline, `0231`, month 13, day 0/20/21/32, Arabic-Indic and fullwidth digits, ints.<br>**Other inputs.** `fiscal_year_bounds` over 12 months × {2000, 2024, 2025, 2100}, plus year 1/2/9999, month 0/13, str and float months. `label_is_calendar` over the 30 questions in `eval/analysis_fixtures.jsonl` plus synthetic wording. |
| `labels` | Valid quarters and years, the Q1 wrap, years 0000 and 9999, lowercase, `"Q3 2025\n"` (accepted by `$`), `\r`, spaces, Arabic-Indic and fullwidth digits, fallback labels, None, and a non-string. |
| `ops` | All 28 `OPS` through `recompute`:<br>**Values.** Realistic magnitudes and compensated-sum cancellation (`[1e16, 1, -1e16]`).<br>**Error triggers.** Every zero-division trigger, a negative fractional power (complex result, None), `**` overflow (None), and silent `*`/`+` overflow (inf).<br>**Special values.** inf and NaN, signed zeros.<br>**Bad inputs.** Missing ids and params, numeric strings (`"1_000"`, `" 2.5\n"`, Arabic-Indic digits), and non-numeric values.<br>**Missing `inputs` key** (IndexError, which `recompute` does not catch). |
| `fiscal_identity` | Synthetic identity rows modelled on `tests/test_fiscal_identity.py` anchors. They cover amendments, comparatives, poisoned endpoints, duplicate names, a calendar transition, and the 2000-row cap (2000 rows keep the identity, 2001 rows return `{}`), plus proven and fallback labels. |
| `earnings` | **Rows.** Each attribution scope and derived merges.<br>**Tree limits.** Child counts 1/2/256/257, depth 16/17, and the shared 1024-visit budget (1 + 256 + 256 × 4 nodes).<br>**Every `ratio_context`.**<br>**`comparable_headline_periods`** at 79/80/100/101 inclusive days and 349/350/380/381 days between ends, plus compact dates (accepted) and Arabic-Indic years (rejected). |
| `periods` | **Trailing windows.** `trailing_window` and `trailing_year_start` at the 79/80/99/100/101 and 349/350/380/381 boundaries, 52/53-week mixes, gaps, overlaps and every invalid-cell mutation from `tests/test_ttm_periods.py`.<br>**`pick_canonical` priority and tie rules** (exact ties keep input order).<br>**`derive_q4`** in both the float and the Decimal lane:<br>- boundaries 79/80/100/101 for each quarter and the remainder;<br>- 53-week first quarter, gap, overlap, negative Q4;<br>- earnings attribution, YTD-derived inputs, a tampered derived input, unit mismatch, bool value;<br>- mixed lanes (TypeError) and 28-digit Decimals.<br>**Real rows.** Every metric of `tests/fixtures/apple_facts.json` (float lane, filtered as `facts._fetch` would, fixture order), and revenue plus net income of all 11 `fa/demo_financials.py` books (Decimal lane). `derive_q4` gets the canonical quarters within 120 days of each annual. |
| `valuation` | `ev_to_ebitda` with realistic and fractional inputs, every guard, each adjacent pair of guards in order, string date comparison and non-finite inputs. |
| `periods_corpus` | Local corpus copy. `facts._fetch` rows (live Decimal values, SQL order) for revenue and net income of the 20 issuers: quarters ending on or after 2023-06-01 and annuals on or after 2024-06-01. Cases are `pick_canonical` per metric and period, and `derive_q4` per canonical annual. |
| `statements_apple_fixture` | Apple fixture rows, `Horizon(8, 5)`, legacy labels (no cik, year end inferred), as `tests/test_analytics.py` builds them. |
| `statements_demo_aapl` | `demo_financials.built_statements("AAPL", Horizon(8, 5))`. |
| `statements_<ticker>` (20) | **Loader.** The app's loader: `statements.fetch_rows` + `fiscal_identity.load_identities` + `build_from_rows(Horizon(8, 5), cik, year_end_month = fiscal_year_end_month(companies.fiscal_year_end))` + `number_cells`.<br>**Look-back.** The window is measured from a pinned as-of date (2026-10-14, giving rows since 2019-10-09) instead of `date.today()`, so a recapture reads the same rows.<br>**Recorded identity.** The args record cik, `fiscal_year_end`, row count, max filed date and identity count. |
| `analytics_<source>` (22) | `analyze(tables, start=1, change=None, review=False)` and `review=True` for every source. `apple_fixture` adds `change=("operating_cash_flow", "Q3 2025", "Q3 2026")`, the bridge `tests/test_change_bridge.py` exercises. |

### Corpus snapshot identity

The local copy is Docker `filings-analyst-db` at 127.0.0.1:5433, database `postgres`, read only. It holds 501 companies and 12,725,113 facts, with max `facts.filed` 2026-09-08. Read on 2026-10-14.

Statement rows per issuer since 2019-10-09:

| Issuer | Rows | Issuer | Rows | Issuer | Rows | Issuer | Rows |
|---|---:|---|---:|---|---:|---|---:|
| AAPL | 3,670 | AMZN | 4,863 | F | 3,032 | GOLD | 3,071 |
| GOOGL | 3,412 | GS | 2,299 | HOOD | 2,873 | META | 3,330 |
| MSFT | 4,356 | MU | 3,254 | NVDA | 3,860 | TSLA | 3,465 |
| LULU | 3,136 | HPE | 3,364 | LOW | 3,494 | HD | 3,472 |
| JNJ | 3,322 | JPM | 2,349 | XOM | 108 | DHI | 2,361 |

Each issuer's `inputs` line and case args also record its identity count and max filed date.

**XOM coverage in the local copy is thin.** It has only 108 statement rows and 1 fiscal identity, so `analytics_xom` holds 6 and 7 facts. This is the corpus as it stands, not a capture defect.

A fresh `--corpus --check` reproduced all 52 groups exactly.

## Determinism and Python versions

| Check | Result |
|---|---|
| Two offline runs, `PYTHONHASHSEED=1` and `987` | 32 regenerated files byte-identical to each other and to the `--corpus` run |
| `--check` (offline) and `--check --corpus` | 0 of 52 groups differ |
| Python 3.12.13 (`uv venv --python 3.12`, only the captured modules' dependencies, pinned to `requirements.lock`) vs venv 3.14.6 | All 52 files byte-identical apart from the `"python"` line (offline run and `--corpus` run) |

Production runs 3.12.10. uv had 3.12.13 installed, and no 3.12.10 build was downloaded. The comparison covers the 3.12 line, not that exact patch release.

## Size against the ~15 MB guidance

The committed set is **20.7 MB**, over the ~15 MB guidance, with all requested cases kept.

**What was dropped or shared to get here.** No raw statement rows are stored for the corpus (decision 4: the tables are the inputs). Tables are referenced, not repeated. The review-off `derived` list is a prefix reference, which saved about 9 MB.

The remaining size is the exact `analyze` output (11.1 MB; about a quarter of each fact is its verbatim `aliases` list) and the exact statement tables (7.3 MB). Options for the main loop:

| Option | Saving | Cost |
|---|---:|---|
| Drop `derivation_sources` from non-earnings cells of the corpus tables (analyze does not read them there; verify outputs unchanged) | about 1.9 MB | Tables stop being the exact `build_from_rows` output |
| Store the Apple bridge case as the review-off prefix plus its extra facts (a second `$ref` form) | about 0.5 MB | Another format extension |
| Fewer corpus issuers, or review-on only for the corpus | 0.3 to 0.6 MB per issuer | Drops requested cases |

## Not captured (deliberately)

- **Earnings surprise.** No Python implementation, data source or estimate table exists (inventory finding 1; spec decision 2). Nothing to capture.
- **Cyclic derivation graphs.** These are the `id()` cycle checks in `source_earnings_scope` and `source_snapshot`. JSON cannot represent a cycle, so only acyclic trees, shared siblings and the depth and budget bounds are captured.
- **Decimal NaN, sNaN and Infinity.** `rust_decimal` cannot represent them, and live rows never contain them. Float non-finite values are captured.
- **Python-only argument types.** `datetime` objects and the `type(value) is date` path of `fiscal_identity._date`. Strings that round-trip exercise the same result.
- **Python-only stages.** The 20 corpus statement builds are recorded inputs, not rebuilt offline (statement building stays in Python for phase 1). Apple-fixture and demo statements are fully replayed.
- **Functions captured only through `analyze`.** The individual `review.*` functions (reached through `analyze(review=True)`), `bridge_facts` (through `analyze(change=...)`), and `source_snapshot` / `source_fingerprint` (through `derive_q4` results). They have no standalone cases.
- **Other `company_metrics` figures** (P/E, P/S, yields) and `FinancialValueBuilder` methods. They are outside the phase 1 port. `ev_to_ebitda` is captured.
- **Limited demo analytics.** Analytics for only one demo book (`AAPL`); the 11 books share one generator. All 11 feed the Decimal-lane `periods` cases.
- **Corpus bridges.** No change bridge was captured for the corpus issuers; the tests exercise the bridge only on the Apple fixture.

## Behaviour the goldens pin (candidate-fix material, not fixed)

These are recorded exactly as Python behaves today (spec decision 1). They belong in `docs/rust/CANDIDATE-FIXES.md`, which is not this worker's file.

**`fa/valuation.py`, `ev_to_ebitda`:**
- A NaN price passes the price guard (`NaN <= 0` is false).
- An infinite EBITDA yields `0.0`.
- An unpadded period end such as `"2026-9-30"` compares greater than `"2026-09-04"`.

**`api/services/financial_values.py`, `trailing_year_start`:**
- Accepts compact `20250401` and returns that compact string.
- Raises `TypeError` for an int start.

**`fa/analytics.py`, `recompute`:**
- Accepts numeric strings (`"1_000"`, `" 2.5\n"`, Arabic-Indic digits).
- Raises `IndexError` (not None) when the fact has no `inputs` key.

**`fa/analytics.py`, `parse_label`:**
- Accepts `"Q3 2025\n"` and non-ASCII digits.
- `year_ago_label("FY0000")` is `"FY-1"`.

**`fa/fiscal.py`:**
- `fiscal_year_end_month`: `" 0926"` gives None but `"0926 "` and `"0926\n"` give 9; Arabic-Indic and fullwidth digits are accepted.
- `in_fiscal_quarter` truncates `2025.9` to 2025.
- `fiscal_year_bounds(0, y)` raises `IllegalMonthError`.

**`fa/facts.py`, `derive_q4`:** a Decimal annual with float quarters raises `TypeError` (uncaught).

## Changes after the first capture

- **2026-10-15, Session 2 slice S4.1** ([report](../coverage/S4.1-REPORT.md)). The analysis axis falls back to the next statement when the income statement has no fiscal-period column, and a line the filer reports for periods past the statement's columns is no longer called "not tagged". The 52 original groups replay unchanged. Four groups were added on purpose to pin the new behaviour: DTE (a utility with no recognised revenue concept) and SYF (a bank).
- **2026-10-15, XOM regenerated on purpose.** A `--corpus` recapture of `statements_xom` and `analytics_xom` changes only the notes. Twelve cash-flow lines that XOM files as six-month amounts (operating cash flow, capital expenditures, dividends and others) moved out of the false "Not tagged by the filer" list into a note saying they are filed for periods after the cash-flow statement's latest column. A `filed_after_columns` flag records them. No value, period or derived figure changed. Python, the PyO3 binding (`FA_CORE=rust`, 0 shadow mismatches) and native `fa-core` all pass the regenerated groups.
- **2026-10-15, Session 2 slice S4.2** ([report](../coverage/S4.2-REPORT.md)). The revenue line reads a utility's `RegulatedAndUnregulatedOperatingRevenue` as a fallback tier, only for a company whose rows hold no standard revenue concept, and then for every period. The fallback concept is read in a second query, so every other company reads the same rows as before. The 52 original groups and both SYF groups replay unchanged, offline and with `--corpus`. `statements_dte` and `analytics_dte` were regenerated on purpose: the income statement gains 13 columns, every revenue cell citing the utility concept, and derived facts go from 138 to 450 (review off) and from 164 to 545 (review on). All 164 earlier facts keep their values; 149 of them gain their quarter's `start`, because the income statement now supplies the axis. `statements_xel` and `analytics_xel` were added (535 and 659 facts); their `source_commit` reads `3ee6928+dirty` because the script change that adds XEL is in the same commit. Statement building is not ported to Rust, and the generated Rust catalogue carries no concepts, so no Rust code changed; `golden_analytics.rs` lists the XEL source.
- **2026-10-15, Session 2 slice S4.7** ([report](../coverage/S4.7-REPORT.md)). Two correctness fixes, each mirrored in `fa-core`.
  - **Fiscal names out of the filer's own sequence are withheld.** `resolve_identities` now withholds a proven name that contradicts the sequence a strict majority of the issuer's other proven names share (rule `out_of_sequence`), and withholds every name of an issuer with no majority. Nine `resolve_identities` cases were appended to `fiscal_identity` (ids 0025 to 0033, real issuers' shapes: Seagate, Kroger, Ferguson, CrowdStrike, PPL, a two-name change, an even split, mixed issuers, reversed row order). Every original case and id is unchanged, and so is every corpus statement group: none of the 23 pinned issuers has an out-of-sequence name.
  - **Fiscal-year TTMs that do not reconcile to the filed year are withheld.** A TTM whose window closes at a fiscal year end, and whose four quarters do not equal the line's filed annual amount over the same dates exactly, is withheld with every dependent and explained in a note. `analytics_meta` was regenerated on purpose (offline; `statements_meta` is unchanged). META's FY2025 dividends TTM (5,314,000,000 against a filed 5,324,000,000) and five dependents leave the review-on result: `capital_returned_ttm`, `capital_returned_to_fcf`, `dividend_coverage`, `equity_other_movements` and `retained_earnings_other`, all at Q4 2025. As a result review-on goes 709 → 703 and the review-off `take` goes 589 → 584. No kept fact changes any field, so ids are stable. Two notes are added: the reconciliation note, and the count note, which now ends with "or a fiscal-year trailing sum does not reconcile to the filed year". The other 22 original analytics groups and DTE, SYF and XEL replay unchanged.
  - **Two new pins.** `statements_stx`/`analytics_stx` (Seagate: its year ended 2025-06-27 shows `Year ended 2025-06-27` and `Quarter ended 2025-06-27` instead of FY2027 and Q4 2027) and `statements_ni`/`analytics_ni` (NiSource: the Q4 2025 revenue TTM, 11,159,000,000 against a filed 6,522,800,000, is withheld with its note) were added through `COVERAGE_TICKERS`. Their `source_commit` reads `bd88db7+dirty`, because the script line that adds them lands in the same commit as the files.
  - **Checks.** `--check` and `--check --corpus` report 0 differences. The Python replay passes, and so do the PyO3 binding (`FA_CORE=rust`, 175 passed) and native `fa-core` (138 tests, plus wasm32-wasip1: 138).
- **2026-10-15, Session 2 slice S4.8** ([report](../coverage/S4.8-REPORT.md)).
  - **Facts are read from periodic reports only.** Every facts query that feeds a statement cell, a metric series or answer evidence now keeps only rows filed in a 10-K, 10-Q, 10-KT, 10-QT, 20-F or 40-F, or an amendment of one (`fa.facts.PERIODIC_FORMS`, `periodic_form_sql`). Proxy statements (pay-versus-performance `NetIncomeLoss`) and 8-Ks no longer reach a cell. The rule is in the SQL layer, so `pick_canonical` and `derive_q4` are unchanged in Python and in `fa-core`, and the offline replay of every group is unchanged. Fourteen groups were regenerated on purpose with `--corpus`:
    - `statements_{amzn,googl,hood,meta,nvda,low,xel}`: the five fiscal-year net income cells and the two derived Q4 cells change only their source identity (accession, filed, form, frame, primary document) from the proxy to the 10-K; the values are equal. `args.row_count` drops by the proxy's 5 rows.
    - `statements_hd` and `statements_jpm`: the same seven cells, and their values move from the proxy's rounded amounts to the 10-K's (JPM FY2025 57,000,000,000 to 57,048,000,000; HD FY2025 14,160,000,000 to 14,156,000,000), and so do the derived Q4s. `analytics_hd` and `analytics_jpm` follow: 107 and 103 derived values change (net income growth, margins, ROE and the TTMs built on those cells); no fact is added or removed.
    - `statements_lulu`: identity only (a DEFC14A, PREC14A and PRER14A proxy contest's rows). `statements_msft`: identity only (an 8-K recast of FY2023 with equal values; 166 fewer rows read).
    - `periods_corpus`: the recorded `facts._fetch` samples lose their proxy and 8-K rows. 29 of 165 cases change (ids unchanged): 11 `pick_canonical` annual cases, and 18 `derive_q4` cases whose annual input is now the 10-K (equal values except HD and JPM, where the derived Q4 moves with the year).
  - **Later TTMs that include an unreconciled fiscal fourth quarter are withheld.** S4.7 withheld a fiscal-year TTM whose quarters do not equal the filed year. Its last quarter is now treated as shown to be incompatible: every later window of the same line that includes it (Q1 to Q3 of the next year) is withheld with every dependent and a note naming the quarter and both amounts. Mirrored in `fa-core` (`ttm_facts`, `unreconciled_quarter_note`) and in `FinancialValueBuilder.flow`. `analytics_meta` and `analytics_ni` were regenerated on purpose with `--corpus` (inputs unchanged): META's Q1 and Q2 2026 dividends TTMs leave with five dependents each (review-on 703 → 691, review-off `take` 584 → 574), and NI's Q1 and Q2 2026 revenue TTMs leave with four each (532 → 522, `take` 429 → 419). No kept fact changes any field. Each gains two notes, and the count note's number changes; its wording does not. The other 60 groups replay unchanged, offline and with `--corpus`.
  - **Checks.** `--check` (37 groups) and `--check --corpus` (62 groups) report 0 differences. Native `fa-core`: 141 passed (3 new behaviour tests; S4.7's Apple test now withholds 16 facts instead of 4, a deliberate change). `FA_CORE=rust pytest -k "golden and not ingest"`: 175 passed, 0 shadow mismatches.
- **2026-10-15, Session 2 slice S4.9** ([report](../coverage/S4.9-REPORT.md)).
  - **The issuer's own 8-K restatements are read again.** An 8-K or 8-K/A fact row enters a statement, metric, Q&A or Tier 2 query only when `facts.admitted_restatements` admits it. The row must restate a period the issuer's periodic reports cover: same concept and unit, same duration bucket, and an end in the same nominal month. Its filing must also report no fiscal year that none of the issuer's periodic reports ends. Proxy statements stay excluded. The rule runs in the query layer, so `pick_canonical` is unchanged in Python and `fa-core`. Two groups were regenerated on purpose with `--corpus`:
    - `statements_msft`: identity only. 56 cells take the 8-K recast `0000950170-24-132722` (filed 2024-12-03) as their source again, with equal values. `args.row_count` goes 4,190 → 4,356, reversing S4.8's −166.
    - `periods_corpus`: two MSFT annual `pick_canonical` samples regain the 8-K row (6 → 7 rows). Their results are unchanged.
  - **A derived fourth quarter is withheld when the year was restated after its quarters.** `derive_q4(annual, quarters, original=None)` returns None when the annual row was filed after at least one quarter row and its value differs from `original`, the year's earliest periodic-report row. The statement builder keeps the column, leaves the cell empty, explains it in `missing_reasons` and in a `withheld_quarters` flag (present only when non-empty), and does not recover it from the nine-month amount. `analyze` reports the flag's note and no longer counts the quarter as "not tagged". This is mirrored in `fa-core` (`derive_q4_with`, `restated_after_quarters`, the analytics report) and in the PyO3 binding (`original=None`).
    - `periods`: 16 `derive_q4` cases are appended (ids 0225 to 0240, float and Decimal lanes). They cover a restated year with earlier quarters (withheld), a year equal to its original, quarters in the restating filing, a single earlier quarter (withheld), no original, an annual or quarters without a filing date, and a structurally invalid window. Every earlier case and id is unchanged (363 → 379 cases).
    - `statements_{hpe,jnj,meta,tsla,xel}` and their `analytics_*`, regenerated with `--corpus`. Each withholds one Q4 cell:
      - HPE other non-cash items, Q4 2024 (year −136,000,000 against −149,000,000 first filed);
      - JNJ acquisitions, Q4 2025 (17,500,000,000 against 17,541,000,000);
      - META other non-cash items, Q4 2024 (−140,000,000 against −87,000,000);
      - TSLA capital expenditures, Q4 2024 (11,342,000,000 against 11,339,000,000);
      - XEL income taxes paid, Q4 2024 (588,000,000 against −588,000,000, a sign change).
      
      In each statement the cell becomes null, a `missing_reasons` entry and a `withheld_quarters` flag are added, one `derived_quarters` entry leaves, and the evidence ids after the cell shift by one. In analytics, HPE, JNJ, META and XEL keep every fact and gain one note. TSLA loses 10 capex-dependent facts (free cash flow and FCF margin at Q4 2024, capex TTMs and FCF TTMs at Q2 and Q3 2025, and capex ratios and changes; review off `take` 676 → 666, review on 847 → 837). Its headline and movers keep their values, with renumbered derived ids, and its capex series loses the Q4 2024 point.
  - **Checks.** `--check` (37 groups) and `--check --corpus` (62 groups) report 0 differences. Native `fa-core` passes 145 tests (4 new unit tests, plus the new golden cases and notes). With the rebuilt PyO3 binding, `FA_CORE=rust pytest -k "golden and not ingest"` passes 175 tests with 0 shadow mismatches.
