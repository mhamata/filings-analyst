# Golden parity report: `fa-core` (Rust) against the Python calculation core

Phase 1 exit evidence 1, with links to evidence 2, 3, 4 and 6 ([PHASE1-SPEC.md](PHASE1-SPEC.md), "Exit evidence"). Written 2026-10-15 (UTC) by worker S1.4 in worktree `build-session-1`.

**Status: verified locally. Nothing is deployed.** The Rust test runs below were made at HEAD `492af9e`. The corpus shadow run was made at `9d0c952`. Between those two commits only CI files and gateway tests changed, so `fa/`, `api/`, `rust/fa-core` and `rust/fa-core-py` are identical.

**Client outcome.** For every calculation in the phase-1 scope, the Rust core gives the same result as the verified Python code. This holds on the recorded reference cases, natively and in WebAssembly, and on every company in the local corpus. A difference anywhere would be detected and counted, not passed through.

## Summary

| Evidence | Result | Log |
|---|---|---|
| Golden cases replayed by Rust, native (`cargo test -p fa-core`) | 3,443 of 3,443 cases pass across 30 golden files; 28,587 derived facts compared; 115 tests passed, 0 failed | [s1.4-cargo-native.log](logs/s1.4-cargo-native.log) |
| The same, under `wasm32-wasip1` (wasmtime 49.0.3) | 3,443 of 3,443; 115 passed, 0 failed (12 `.wasm` test binaries run) | [s1.4-cargo-wasip1.log](logs/s1.4-cargo-wasip1.log) |
| `cargo build -p fa-core --target wasm32-unknown-unknown` | builds, exit 0 | [s1.4-cargo-wasm32.log](logs/s1.4-cargo-wasm32.log) |
| The one tolerance (`cagr`, ≤ 1 ulp) | used **0** times (10 `cagr` ops cases and 552 `cagr` analytics facts are all bit-exact, on both targets) | both cargo logs |
| Python suite in three `FA_CORE` modes (evidence 2) | 5,843 passed, 18 skipped in each of python, rust and shadow; shadow compared 842,173 calls, 0 mismatches | [python](logs/s1.3-pytest-python.log), [rust](logs/s1.3-pytest-rust.log), [shadow](logs/s1.3-pytest-shadow.log) |
| Corpus shadow run (evidence 3): all 501 companies through the app path in `FA_CORE=shadow` | 501 of 501 companies; 1,833,292 calls compared; **0 mismatches, 0 Rust failures, 0 fallbacks** | [s1.4-shadow-corpus.log](logs/s1.4-shadow-corpus.log) |
| Rust native, from the golden JSON encoding, against Python, on the same 501 companies | 1,002 analyses (review off and on) compared field by field, 0 differ | [s1.4-bench.log](logs/s1.4-bench.log) ("verify native") |
| Production interpreter: CPython 3.12.10 with the abi3 wheel | 275 passed, 17 skipped in each of the three modes; shadow compared 105,547 calls, 0 mismatches; rust mode served 34,381 calls, 0 fallbacks | [python](logs/s1.4-py312-python.log), [rust](logs/s1.4-py312-rust.log), [shadow](logs/s1.4-py312-shadow.log), [build](logs/s1.4-py312-build.log) |
| Earnings surprise (evidence 6) | **not ported**: there is no Python implementation and no estimates data | [PENDING-APPROVALS.md](../handoffs/PENDING-APPROVALS.md) Q1 |

## Golden groups

The goldens were captured with Python 3.14.6 by `scripts/capture_calc_golden.py`; the format is described in [GOLDEN-CAPTURE.md](GOLDEN-CAPTURE.md). Every result is compared exactly:
- floats by bit pattern;
- dict keys in order;
- errors by exception class;
- `cagr` alone allowed 1 ulp.

| Group (file) | Cases | Functions (cases) | Rust native | Rust wasm32-wasip1 | Tolerance used |
|---|---:|---|---:|---:|---:|
| `fiscal` | 2,369 | `fiscal_label` 1,298, `nominal_year_month` 677, `in_fiscal_quarter` 147, `in_fiscal_year` 100, `fiscal_year_bounds` 55, `fiscal_year_end_month` 46, `label_is_calendar` 46 | 2,369 | 2,369 | 0 |
| `labels` | 114 | `parse_label`, `year_ago_label`, `prior_quarter_label` (38 each) | 114 | 114 | 0 |
| `ops` | 112 | `recompute` 112, covering all 28 `OPS`, including 10 `cagr` | 112 | 112 | 0 |
| `fiscal_identity` | 67 | `resolve_identities` 24, `label` 17, `_date` 15, `_cik` 11 | 67 | 67 | 0 |
| `earnings` | 158 | `source_earnings_scope` 28, `earnings_metadata` 28, `ratio_context` 24, `concept` 22, `is_earnings` 22, `comparable_headline_periods` 18, `compatible_earnings` 8, `equity_scope` 8 | 158 | 158 | 0 |
| `periods` | 363 | `derive_q4` 224, `pick_canonical` 84, `trailing_window` 37, `trailing_year_start` 18 | 363 | 363 | 0 |
| `periods_corpus` (20 benchmark issuers, Decimal lane) | 165 | `derive_q4` 85, `pick_canonical` 80 | 165 | 165 | 0 |
| `valuation` | 50 | `ev_to_ebitda` 50 | 50 | 50 | 0 |
| `analytics_*` (22 files) | 45 | `analyze`, review off and on for 22 sources, plus the Apple change bridge; 28,587 derived facts in all, 552 of them `cagr` | 45 | 45 | 0 |
| **Replayed by Rust** | **3,443** | | **3,443** | **3,443** | **0** |
| `statements_*` (22 files) | 22 | `statement_tables`, the input builder (statement building is not ported; see below) | not replayed | not replayed | n/a |
| **All golden files (52)** | **3,465** | | | | |

### Per-source `analytics_*` facts (from the cargo logs)

| Source | Cases | Facts | Source | Cases | Facts | Source | Cases | Facts |
|---|---:|---:|---|---:|---:|---|---:|---:|
| aapl | 2 | 1,742 | gs | 2 | 933 | low | 2 | 1,395 |
| amzn | 2 | 1,267 | hd | 2 | 1,492 | lulu | 2 | 1,095 |
| apple_fixture | 3 | 2,268 | hood | 2 | 795 | meta | 2 | 1,298 |
| demo_aapl | 2 | 1,766 | hpe | 2 | 1,492 | msft | 2 | 1,599 |
| dhi | 2 | 955 | jnj | 2 | 1,342 | mu | 2 | 1,575 |
| f | 2 | 1,279 | jpm | 2 | 713 | nvda | 2 | 1,700 |
| gold | 2 | 883 | | | | tsla | 2 | 1,523 |
| googl | 2 | 1,462 | | | | xom | 2 | 13 |

### Other Rust tests in the same runs

The 115 tests break down as follows:
- 66 unit tests;
- 9 analytics behaviour tests;
- 22 analytics golden tests;
- 8 tier-1 golden tests;
- 8 Python probe tests over 8,354 CPython-derived vectors (float `repr`, `sum()` on 3.12 and 3.14, Decimal context arithmetic and others);
- 2 sort-probe tests (1,500 cases each against CPython 3.12.10 and 3.14.6, 0 differ).

### Through the binding

`tests/test_core_backend.py::test_every_bound_golden_case_matches_python_through_the_binding` replays every golden case of a dispatched function through `fa_core_native`. It covers 3,218 cases and compares types exactly. It passed in the S1.3 run and again in each 3.12.10 smoke run.

`fiscal_identity` and `earnings` are ported and golden-verified. Rust `analyze` uses them internally, but they are not individually dispatched by `FA_CORE`, so the app's direct calls to them stay in Python.

## The one tolerance

Only `cagr` may differ, and only by at most 1 ulp. It is computed with `powf`, and a platform `pow` is not guaranteed to round the same way as CPython's `**` (spec "Float rules"). Every other value must be bit-exact.

The tolerance was **never used**. All 10 `cagr` ops cases and all 552 `cagr` analytics facts matched bit for bit, natively and under `wasm32-wasip1`, in S1.1, in S1.2 and again in this run. The test logs print this per group ("0 within the documented tolerance", "0 cagr within 1 ulp").

The harness is sensitive enough to catch last-bit drift. Two mutation checks made goldens fail:
- removing the compensation step in `py_sum` (S1.1);
- reordering the DSO formula (S1.2).

Each produced 1–2 ulp differences.

## Corpus shadow run (evidence 3)

`FA_CORE=shadow python scripts/shadow_corpus.py`. The full log is [s1.4-shadow-corpus.log](logs/s1.4-shadow-corpus.log), with per-company JSON in [s1.4-shadow-corpus.json](logs/s1.4-shadow-corpus.json).

**Corpus.** Local copy (read-only, 127.0.0.1:5433). It holds 501 companies and 12,725,113 facts, with max `filed` 2026-09-08. The statement look-back is pinned to 2026-10-14 and the horizon is 8 quarters and 5 years. That gives 1,517,760 statement rows.

**Run.** Commit `9d0c952`, CPython 3.14.6, the extension rebuilt from HEAD before the run (`.so` sha256 prefix `36a9837201f892db`; [s1.4-maturin-develop.log](logs/s1.4-maturin-develop.log)). Wall time 82.0 s on an Apple M4.

**Path per company.** Each company goes through the app's own path:
1. Statement building with the golden loader (`corpus_tables`).
2. The Financials view: `_statement_snapshot` (`analyze`, review off) and `_with_trailing_statements`. Only the database read and the runtime probe are replaced.
3. `analyze(review=True)`, as the answer path calls it.
4. The verifier's `recompute` for every derived fact.

Results: 501 of 501 companies completed, with no app-path exceptions. Outputs:
- 260,630 derived facts with review off and 321,958 with review on;
- 321,958 verifier recomputations;
- 5,057 trailing-view calculations.

| Function | Calls compared | Mismatches | Fallbacks | Rust failures |
|---|---:|---:|---:|---:|
| `analytics.analyze` | 1,002 | 0 | 0 | 0 |
| `analytics.parse_label` | 661,757 | 0 | 0 | 0 |
| `analytics.year_ago_label` | 353,971 | 0 | 0 | 0 |
| `analytics.recompute` | 345,525 | 0 | 0 | 0 |
| `analytics.prior_quarter_label` | 196,090 | 0 | 0 | 0 |
| `facts.pick_canonical` | 113,743 | 0 | 0 | 0 |
| `facts.derive_q4` | 94,828 | 0 | 0 | 0 |
| `analytics.trailing_window` | 43,438 | 0 | 0 | 0 |
| `financial_values.trailing_year_start` | 22,437 | 0 | 0 | 0 |
| `fiscal.fiscal_year_end_month` | 501 | 0 | 0 | 0 |
| **Total** | **1,833,292** | **0** | **0** | **0** |

Not every dispatched function is reached on this path:
- `fiscal_label`, `nominal_year_month`, `in_fiscal_quarter`, `in_fiscal_year`, `fiscal_year_bounds` and `label_is_calendar` were not called. Fiscal identities supply the labels here, so the statement builder never calls them. The others belong to the answer graph, which this run does not drive.
- `ev_to_ebitda` belongs to company metrics, also outside this path.

All of these are covered by their goldens and by the shadow-mode suite (842,173 comparisons, all 17 functions).

**Second, independent check: native Rust from JSON.** `scripts/bench_calc.py verify-native` compared the Rust example's output with Python's `analyze` on the same 501 companies. Rust read the tables in the golden JSON encoding, the path a WebAssembly caller uses. It compared 1,002 analyses field by field and found 0 differences.

## Python 3.12.10 smoke (the production interpreter)

1. A scratch venv was created with uv's CPython 3.12.10 and `requirements.lock`.
2. The abi3 wheel was built with `maturin build --release -m rust/fa-core-py/Cargo.toml -i <3.12.10>` and installed.
3. `tests/test_calc_golden.py tests/test_core_backend.py tests/test_valuation.py` ran under each mode.

| Mode | Result | Counters |
|---|---|---|
| `FA_CORE=python` | 275 passed, 17 skipped | (Python only) |
| `FA_CORE=rust` | 275 passed, 17 skipped | 34,381 calls served by Rust, 0 fallbacks, 0 Rust failures |
| `FA_CORE=shadow` | 275 passed, 17 skipped | 105,547 compared, **0 mismatches**, 0 fallbacks, 0 Rust failures |

The 17 skips are mode-specific checks in `tests/test_core_backend.py`, the same number in each mode (S1.3 report). The extension reads `sys.version_info` at import and selects the 3.12 `sum()` semantics, and the shadow comparison runs against real 3.12.10 Python results. This closes the S1.3 caveat that the wheel had only been loaded under 3.14.6. The scratch venv was deleted afterwards.

## Deviations (where Rust declines or differs, and what happens)

1. **Decimal range becomes `Unsupported`, and Python answers.** fa-core rounds Decimal arithmetic to 28 significant digits exactly as CPython's default context does. It declines what `rust_decimal` cannot hold as Python would: more than 28 fractional digits, a positive exponent, or a coefficient above 96 bits. For example, a 32-digit value is declined. In rust and shadow mode a declined input is served by Python and counted as a fallback. Fallbacks seen: 0 in the corpus run, 0 in the 3.12 smoke and 0 in the S1.3 suite. Real XBRL values (about 16 digits or fewer) do not reach this limit. (S1.1 deviations 1, 2 and 4.)
2. **Other declined shapes** (S1.2 deviation 1 and the S1.3 boundary rules) also fall back to Python:
   - non-string labels or keys, or non-dict tables or cells;
   - ints beyond i64 or i128;
   - subclasses of the accepted types, and tuples where Python distinguishes them from lists;
   - `Decimal` EV inputs.

   None occurred in the corpus run.
3. **Unicode table version.** fa-core's character tables come from Python 3.14.6 (Unicode 16.0); production 3.12.10 uses Unicode 15.0. The difference covers the 8 digit blocks added in Unicode 16 and some `\w` ranges. A Unicode-16-only digit in an MMDD value or a period label would therefore be classified differently by Rust than by Python 3.12. No golden case, corpus value or 3.12 smoke case contains one. Shadow mode would flag it as a mismatch, and CANDIDATE-FIXES F2/F6/F7 propose rejecting non-ASCII digits outright. (S1.1 deviation 3.)
4. **`sum()` semantics follow the interpreter.** CPython 3.12 adds an int that follows floats without compensation; 3.13 and later compensate (CANDIDATE-FIXES P8). The binding passes the running interpreter's semantics; the goldens and the native runs use 3.14 semantics.
5. **Exception messages** differ from Python's. Only the exception class is guaranteed and compared (S1.3 deviation 2).
6. **Iteration order of attribution roots** follows grid order rather than Python's set-hash order. Results are identical, because the gate requires a single known scope (S1.2 deviation 4).

## Python quirks reproduced on purpose

Phase 1 is parity, not improvement, so the Rust core reproduces 39 Python behaviours that may be wrong. They are listed with locations and reasons in [CANDIDATE-FIXES.md](CANDIDATE-FIXES.md):
- fiscal calendar and labels F1–F7;
- recomputation O1–O5;
- periods, TTM and canonical facts P1–P11;
- working capital W1–W3;
- valuation V1–V4;
- analytics and review A1–A9.

Rows marked *(tested)* there have a golden or probe case that pins the current behaviour. Fixing one needs a deliberate Python change, regenerated goldens and the matching Rust change in the same commit.

## What is not ported

| Item | Why | Where recorded |
|---|---|---|
| **Earnings surprise** | No surprise calculation exists in the Python code: no formula, no estimates or consensus data, no estimate table. The only "estimate" in the code is an earnings-date estimate. It is not invented here. | [PENDING-APPROVALS.md](../handoffs/PENDING-APPROVALS.md) Q1; [fa-core-inventory.md](fa-core-inventory.md) finding 1; PHASE1-SPEC decision 2 |
| **Statement building** (`statements.fetch_rows`, `fiscal_identity.load_identities`, `statements.build_from_rows`, `number_cells`) | It stays in Python for phase 1 (decision 4) and is planned for phase 5. The `statements_*` goldens are its recorded output and serve as `analyze`'s inputs. The per-row helpers it calls (`pick_canonical`, `derive_q4`) are ported and dispatched. | PHASE1-SPEC decision 4; [GOLDEN-CAPTURE.md](GOLDEN-CAPTURE.md) |
| **Database reads, presentation and the answer graph** | They are outside the calculation core. | — |

## Reproduce

```sh
# Rust (from rust/)
cargo test -p fa-core -- --nocapture --test-threads=1
cargo test -p fa-core --target wasm32-wasip1 -- --nocapture --test-threads=1   # runner: wasmtime
cargo build -p fa-core --target wasm32-unknown-unknown
# Corpus shadow run (from the repository root; local corpus copy running)
FA_CORE=shadow python scripts/shadow_corpus.py --json /tmp/shadow.json
# Native-from-JSON check (see CALC-BENCHMARK-2026-10-15.md for the export step)
FA_CORE=python python scripts/bench_calc.py verify-native DIR DIR/native-results.jsonl
```

Speed is reported separately in [CALC-BENCHMARK-2026-10-15.md](CALC-BENCHMARK-2026-10-15.md).

## Addendum 2026-10-15: S4.1 axis fallback and coverage notes

Worker S4.1, worktree `build-session-2`, commits `7b6d5ae`, `8818b27`, `4d083fb` (local, not pushed, not deployed). Details: [S4.1-REPORT.md](../coverage/S4.1-REPORT.md).

| Evidence | Result | Log |
|---|---|---|
| Golden files | 56 (52 + `statements_dte`, `analytics_dte`, `statements_syf`, `analytics_syf`); the 52 earlier files are byte-identical | `/tmp/s41-golden-check-with-dte-syf.log` |
| Rust native, `cargo test -p fa-core` | 128 passed, 0 failed (115 + 11 behaviour tests + 2 golden sources); DTE 302 and SYF 253 derived facts bit-exact | `/tmp/s41-cargo-native-final.log` |
| Rust `wasm32-wasip1` (wasmtime) | 128 passed, 0 failed, 13 binaries; DTE and SYF bit-exact | `/tmp/s41-cargo-wasip1.log` |
| Corpus shadow run, commit `4d083fb` | 501 of 501; 1,847,936 calls compared; 0 mismatches, 0 Rust failures, 0 fallbacks; derived facts 261,472 review off (was 260,630), 322,930 review on (was 321,958) | `/tmp/s41-shadow-after.log`, `/tmp/s41-shadow-after.json` |
| Native from JSON (`bench_calc.py verify-native`) | 1,002 analyses compared, 0 differ | `/tmp/s41-verify-native.log` |

A `--corpus --check` recapture would change `statements_xom` and `analytics_xom` (a new `filed_after_columns` flag and note); they were not regenerated (see the S4.1 report).
