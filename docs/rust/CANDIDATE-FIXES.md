# Candidate fixes (Python behaviour the Rust core reproduces on purpose)

Phase 1 decision 1 is parity, not improvement: `rust/fa-core` reproduces each behaviour below exactly, and none is fixed here. Each row names the behaviour, where it lives, and why it might be wrong. A fix needs a deliberate Python change, regenerated goldens (`scripts/capture_calc_golden.py`) and the matching Rust change in the same commit.

Status: recorded 2026-10-14 by worker S1.1 (tier 1 + 2a/2b port). Rows marked *(tested)* have a golden or probe case that pins the current behaviour.

## Fiscal calendar and labels

| # | Behaviour reproduced | Location | Why it might be wrong |
|---|---|---|---|
| F1 | `fiscal_year_end_month` tests `\d{4}` on the stripped text but slices month/day from the unstripped text: `" 1015"` returns 12 (month 1, day 15) and `"  0926"` raises `ValueError` from `int("  ")`. *(tested)* | `fa/fiscal.py:32-34` | Leading whitespace silently changes the month or crashes; it should strip once and slice the stripped text. |
| F2 | `fiscal_year_end_month` accepts any Unicode decimal digits (`"٠٩٢٦"` -> 9) and ints via `str(mmdd)`. *(tested)* | `fa/fiscal.py:32` | SEC `MMDD` is ASCII; accepting other scripts hides malformed input. |
| F3 | `fiscal_year_end_month` checks only `1 <= day <= 31`, so `"0231"` is a valid February year end (returns 2). *(tested)* | `fa/fiscal.py:35` | No per-month validity check. |
| F4 | `fiscal_year_bounds` raises `OverflowError` for fiscal year 9999 with a December year end (upper bound + 20 days) and `IllegalMonthError` for a bad month, both uncaught. *(tested)* | `fa/fiscal.py:79-84` | Callers get exceptions rather than a refusal; harmless for real years. |
| F5 | `parse_label` uses `re.match` with `$`, which also matches before one trailing `"\n"`: `"Q3 2026\n"` is a valid label (`"\r\n"` and `"\n\n"` are not). *(tested)* | `fa/analytics.py:57,257` | A label read from text with a newline becomes a column key; `\Z` or `fullmatch` is stricter. |
| F6 | `parse_label` `\d{4}` accepts any Unicode digits (`"FY２０２５"` -> 2025) while `earnings.comparable_headline_periods` requires ASCII `[0-9]{4}`. *(tested)* | `fa/analytics.py:57`; `fa/earnings.py:82` | Two label grammars disagree on the same strings. |
| F7 | `label_is_calendar` uses Python's Unicode `\b`: `"calendaŕ"` (combining accent) matches, `"écalendar"` does not. *(tested)* | `fa/fiscal.py:27,70` | Minor; word boundaries depend on Unicode tables that change between Python versions. |

## Recomputation language (`OPS`, `recompute`)

| # | Behaviour reproduced | Location | Why it might be wrong |
|---|---|---|---|
| O1 | `recompute` lets `IndexError` escape when a fact has fewer inputs than its op reads (`{"op": "ratio"}` with no inputs raises instead of returning `None`). *(tested)* | `fa/analytics.py:246-250` | The docstring promises `None` when the formula cannot be evaluated; `IndexError` is not in the caught tuple. |
| O2 | `recompute` lets `AttributeError` escape when `ccc` receives non-dict params (`p.get` on a list or string). *(tested)* | `fa/analytics.py:161,249` | Same contract gap as O1. |
| O3 | `recompute` converts inputs with `float(...)`, so numeric strings (`"2.5"`, `"1_000.5"`, `" inf "`) and booleans are accepted as values; `constant` returns `float(p["value"])` of a string too. *(tested)* | `fa/analytics.py:247-248` | The verifier can "recompute" from text that is not a number in the evidence. |
| O4 | `fact["inputs"]` given as a string is iterated character by character (`"F1"` reads ids `"F"` and `"1"`); a dict is iterated by keys. *(tested)* | `fa/analytics.py:247` | Malformed facts are evaluated instead of rejected. |
| O5 | Float division by zero becomes `None`, but multiplication/addition overflow returns `inf`/`nan` silently (only `**` overflow raises). *(tested)* | `fa/analytics.py:124-175` | A non-finite recomputed value can be compared against a stored one; callers must check `isfinite`. |

## Periods, TTM and canonical facts

| # | Behaviour reproduced | Location | Why it might be wrong |
|---|---|---|---|
| P1 | Two day-count conventions: the TTM proofs count both ends (`(end - start).days + 1` in 80..=100 per quarter, 350..=380 per year) while `derive_q4` uses `(end - start).days` in 80..=100 (`_DURATION_DAYS`). *(tested at 79/80/99/100/101 and 349/350/380/381)* | `fa/analytics.py:370-372`; `api/services/financial_values.py:29`; `fa/facts.py:61,263,267` | The same quarter can pass one gate and fail the other at the boundaries. |
| P2 | Per-site date parsing: `trailing_window` and `fiscal_identity._date` require a strict `YYYY-MM-DD` round trip; `trailing_year_start` and `comparable_headline_periods` use plain `date.fromisoformat`, which accepts `"20250401"`, ISO week dates (`"2025-W13-1"`) and even trailing bytes after a compact date (`"20250331ab"`). *(tested)* | `api/services/financial_values.py:24`; `fa/earnings.py:85-86` | The two TTM proofs accept different inputs for the same window. |
| P3 | `trailing_year_start` returns the start string as given (a compact `"20250401"` stays compact) and checks only order, contiguity and span, not each quarter's 80..=100-day length. *(tested)* | `api/services/financial_values.py:21-31` | Disagrees with `trailing_window` on quarter shape and on the returned format. |
| P4 | `trailing_year_start` catches only `ValueError`: a non-string date raises `TypeError` and a range that is not a pair raises an unpacking `ValueError` outside the `try`. *(tested: int start)* | `api/services/financial_values.py:21-26` | Malformed ranges crash the caller instead of returning `None`. |
| P5 | Both TTM proofs add one day to a non-final quarter end; a quarter ending 9999-12-31 raises `OverflowError`. | `fa/analytics.py:371`; `api/services/financial_values.py:28` | Unreachable with real data; listed for completeness. |
| P6 | `pick_canonical` keeps input order for exact key ties (`sorted(reverse=True)` is stable), so two rows with the same end, concept, frame presence, filed date and accession are decided by database row order. *(tested)* | `fa/facts.py:145-151` | The docstring says the accession makes order deterministic; it does not when accessions also tie. |
| P7 | `derive_q4` with a `Decimal` annual and float quarters raises `TypeError` (uncaught) instead of returning `None`. *(tested)* | `fa/facts.py:269` | A mixed-lane input crashes Q4 derivation. |
| P8 | `derive_q4`'s `annual.val - sum(...)` depends on the interpreter when ints follow floats: CPython 3.12 adds such ints without compensation, 3.13+ compensates (`sum([1e16, 1, 1])` is `1e16` on 3.12.10 and `1.0000000000000002e16` on 3.14.6). Production runs 3.12.10; goldens are 3.14.6. *(tested: 32 of 323 probe sums differ)* | `fa/facts.py:269` (and any `sum()` over mixed int/float) | The same rows can derive a different Q4 in production and in tests. Rust exposes both via `SumSemantics`. |
| P9 | The Decimal lane rounds silently at 28 significant digits (default context) in `derive_q4` and in `source_snapshot`'s recomputation check. | `fa/facts.py:201-205,269` | Values above 28 digits (the test suite uses 32-digit values) lose precision without notice. |
| P10 | `source_snapshot` re-parses float values through `Decimal(str(value))` and tolerates `max(1e-6, |actual| x 1e-9)`; an absolute 1e-6 floor applies to every magnitude below 1000. | `fa/facts.py:201-205` | The tolerance is unit-free (USD and shares alike). |
| P11 | `source_earnings_scope` shares one 1024-visit budget across siblings and returns `unknown` past depth 16, so a large but valid derivation tree reads as unknown attribution. *(tested: depth 17)* | `fa/earnings.py:25-27` | Silent downgrade of attribution for big trees. |

## Working capital and valuation

| # | Behaviour reproduced | Location | Why it might be wrong |
|---|---|---|---|
| W1 | DSO/DIO/DPO use fixed day counts, 91.25 for any quarter and 365.0 for a fiscal year, on period-end balances (no averaging). | `fa/review.py:43-44,91-92,220-238` | 52/53-week quarters run 84-98 days and 53-week years 371 days; averaging balances is the common definition. |
| W2 | Without inventory the cash conversion cycle is computed as `dso + 0.0 - dpo`, while the `ccc` recompute op evaluates `dso - dpo`; for a `-0.0` DSO the stored value is `+0.0` and the recomputation `-0.0`. | `fa/review.py:242` vs `fa/analytics.py:161` | Harmless (`-0.0 == 0.0`), but the stored and recomputed values are not bit-identical. |
| W3 | The DSO/DIO/DPO guards test truthiness, so a NaN revenue or cost passes and yields NaN days. | `fa/review.py:220,226,233` | Should require a finite non-zero denominator. |
| V1 | `ev_to_ebitda` compares period ends and filing dates with the observation date as strings: an unpadded `"2026-9-1"` sorts after `"2026-09-04"`. *(tested)* | `fa/valuation.py:59-60` (from `api/services/company_metrics.py:330`) | Lexical, not chronological, comparison. |
| V2 | NaN passes the `<= 0` guards: a NaN price still produces a multiple; a NaN market cap reaches the finiteness check. *(tested)* | `fa/valuation.py:48-52` | NaN inputs should be refused as invalid. |
| V3 | An infinite TTM EBITDA yields a finite multiple of 0.0. *(tested)* | `fa/valuation.py:67-69` | Only the result is checked for finiteness, not the inputs. |
| V4 | Enterprise value is market cap + total debt - cash and securities only; no minority interest, preferred stock or leases. | `fa/valuation.py:67` | A narrower EV than most providers report (inventory finding 2). |

## Analytics, review and change bridge

Recorded 2026-10-14 by worker S1.2 (tiers 2c-2f). Line numbers are those of the working tree, which carries S1.3's `@dispatch` decorators (6 lines above `analyze` in `fa/analytics.py`).

| # | Behaviour reproduced | Location | Why it might be wrong |
|---|---|---|---|
| A1 | Return on assets, asset turnover and the equity multiplier divide without a zero guard. Average total assets of zero (or an equity sum of zero for the multiplier) raises `ZeroDivisionError` out of `analyze`, so one bad balance fails the whole analysis. *(tested: Rust unit test; Python 3.14.6 raises the same class)* | `fa/analytics.py:864-881` (`returns_and_credit_facts`) | ROE guards its denominator; its siblings should skip the one fact instead. |
| A2 | The Beneish AQI, DEPI and LVGI denominators are unguarded: the prior year's `1 − (CA + PP&E) ÷ TA`, the `dep + PP&E` sums and `(LTD + CL) ÷ TA`. A zero raises `ZeroDivisionError` from `analyze(review=True)`. | `fa/review.py:318-341` (`beneish_facts`) | The truthiness pre-check covers only the simple denominators, so a zero composite fails the whole review instead of skipping the year. |
| A3 | Quarterly ROE requires a positive equity sum and equity instants that bracket the TTM window (`_roe_window`). Annual ROE requires only a non-zero sum, so negative average equity gives a negative ROE for a year and none for a quarter. *(tested)* | `fa/analytics.py:853-863`; `_roe_window` `:813-827` | The validity rules are asymmetric (inventory section 10 Q3); one rule should apply to both. |
| A4 | Every returns and credit formula takes its `basis` words from net income's flow. When a column has no net income, the asset turnover, ROIC, EBITDA, coverage and allocation formulas read "revenue () ÷ …", with empty parentheses. | `fa/analytics.py:848` | Each formula should take the basis of its own inputs. |
| A5 | When the year-ago quarter is missing, the headline's prior column falls back to the previous quarter. The change is still reported (as growth or pp) with no flag that it is sequential. | `fa/analytics.py:1211-1213` (`headline`) | A reader takes the change as year over year. |
| A6 | `largest_movers` sorts by `abs(value)` with `reverse=True`. A NaN growth value (from a non-finite input) is placed by timsort's comparison sequence, and that sequence differs between CPython 3.12 and 3.13+ (`count_run`). Rust reproduces both (`pysort`, `analyze_with`). *(tested: 3,000 interpreter probes + one analyze case)* | `fa/analytics.py:1139` | The ranking depends on the interpreter; NaN values should be excluded before sorting. |
| A7 | `attribution_safe_facts` takes the scope of `earning_rows[0]`, and those rows come from iterating a Python `set` of root ids (hash order). The result is order-independent only because `compatible_earnings` already requires one known scope. Rust iterates roots in grid order. | `fa/analytics.py:1351-1357` | Relying on the gate to hide set order breaks if the gate changes. |
| A8 | `_ratio_facts` skips only zero denominators (cash conversion also skips negative ones). A negative revenue gives margins and expense ratios with flipped signs. A negative pretax income gives an effective tax rate that ROIC then silently rejects (`0 <= tax < 1`). | `fa/analytics.py:511` | Ratios over negative denominators are unreadable and should be withheld or flagged. |
| A9 | TTM sums run newest quarter first (`reversed(cells)`), while the formula and inputs are chronological. With whole-dollar values the compensated sum is exact in any order, so no filed-value TTM changes. | `fa/analytics.py:411` (`ttm_facts`) | Harmless today, but the stated order should match the computed order. |

## Ingest (pinned by the phase-5 ingest goldens)

Recorded 2026-10-15 by Session 2 slice S5.0 ([report](S5.0-REPORT.md), [drift](INGEST-DRIFT-2026-10-15.md)). The goldens pin current Python; a Rust port reproduces these until each fix lands in Python first, with the goldens regenerated on purpose.

| # | Behaviour pinned | Location | Why it is wrong, and its effect |
|---|---|---|---|
| I1 | 10-K section split stops at the Item 16 signature boundary, so the financial statements that follow fall outside every section. Ford's 10-K sections cover only 63% of its text. | `fa/parse.py` `split_items` | Retrieval and citations cannot reach statement notes and tables placed after Item 16. A coverage defect (goal item 3); measure across the corpus before fixing. |
| I2 | Only 2 of 47 tier-M 10-Ks get a fiscal-year label in chunk headers. | `fa/ingest.py` `fiscal_label_for` (~209-240) | Chunk headers lose the fiscal year, which weakens period-scoped retrieval for annual reports. |
| I3 | 23 stored `acceptance_datetime` values differ from the SEC submissions value by exactly the US Eastern offset. | `filings.acceptance_datetime`, written by the ingest | DECISIONS §4 measures freshness from SEC acceptance, so freshness and "as of" times for those filings are off by 4–5 hours. Find which ingest path wrote them before fixing. |
