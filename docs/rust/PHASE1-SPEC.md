# Phase 1 spec: `fa-core` (Rust calculation core)

Written 2026-10-15 by the Session 1 main loop. Workers start here, then read only the ranges of [the inventory](fa-core-inventory.md) their slice names. Session brief: [SESSION-1-BRIEF.md](../handoffs/SESSION-1-BRIEF.md).

**Client outcome.** Fiscal periods, TTM, margins, EV/EBITDA and DSO give identical results in the API, the future desktop app and the browser, computed fast enough to recompute live, without losing the verified Python behaviour.

## Decisions (made by the main loop; do not reopen)

1. **Parity, not improvement.** Rust reproduces current Python behaviour exactly, including the quirks the inventory lists in section 10 Q3 (two day-count conventions, asymmetric ROE validity, fixed 91.25/365.0 DSO day counts, per-site lenient date parsing). Write each quirk into `docs/rust/CANDIDATE-FIXES.md` (one line each: behaviour, location, why it might be wrong). Do not fix them.
2. **Earnings surprise is out of scope.** No Python implementation, data source or estimate table exists (inventory finding 1). It is recorded in `docs/handoffs/PENDING-APPROVALS.md`. Do not invent it.
3. **"EV bridge" = both readings.** (a) The EV/EBITDA arithmetic `(market_cap + total_debt - cash_and_securities) / ttm_ebitda` with its guard order, first extracted in Python into a pure function `fa/valuation.py::ev_to_ebitda(...)` that `api/services/company_metrics.py` calls (a behaviour-preserving refactor with a test). (b) The change bridge `analytics.bridge_facts`.
4. **Statement building stays in Python for phase 1.** `fa/statements.py` period logic (inventory tier 2g) moves in phase 5 with the parser. Rust analytics consumes the statement tables Python builds.
5. **Tier 3 stays in Python** (I/O, DB, NLP, prose, pydantic builders), as listed in inventory section 6.
6. **Float rules.** Python `sum()` over floats is CPython's compensated sum: implement `py_sum` exactly (inventory section 8) and use it wherever Python uses `sum()`, in the same order. Copy evaluation order literally. No FMA, no `mul_add`. Only `cagr` (`powf`) may differ, by at most 1 ulp; that is the single documented tolerance. Everything else is bit-exact.
7. **Decimal lane.** Where Python uses `Decimal` (`derive_q4`, `statements._difference` inputs), Rust uses `rust_decimal`. Fixtures are float, live rows are `Decimal`; golden both lanes.
8. **Ordering.** Use `Vec`/`IndexMap` and stable sorts; never iterate a `HashMap` where order reaches output.

## Golden format (`fa-golden-v1`)

Files: `tests/golden/calc/<group>.json`, written only by `scripts/capture_calc_golden.py`.

```json
{
  "schema": "fa-golden-v1",
  "group": "fiscal",
  "generated_by": "scripts/capture_calc_golden.py",
  "python": "3.14.6",
  "source_commit": "<git sha of the Python code captured>",
  "inputs": "<one line: where the inputs came from>",
  "cases": [
    {"id": "fiscal_label/0001", "fn": "fiscal_label", "args": {"end": "2025-09-27", "year_end_month": 9}, "result": ["FY2025", "Q4"], "error": null}
  ]
}
```

- Dates are ISO `YYYY-MM-DD` strings. `Decimal` is `{"$decimal": "<str(d)>"}`. Floats are plain JSON numbers written by `json.dumps` (shortest round-trip repr). Non-finite floats are encoded `{"$float": "inf" | "-inf" | "nan"}` and never as bare `NaN`. Tuples become arrays. `None` is `null`.
- `error` is the Python exception class name when the call raised, else `null`.
- `DerivedFact` results are their `to_dict()` output, in the order Python returns them.
- Rust reads goldens with `serde_json` (feature `float_roundtrip`) and compares `f64` by bits (`to_bits`), except the `cagr` tolerance.
- Rust tests embed goldens with `include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../tests/golden/calc/<group>.json"))`, so the same tests run natively and under `wasm32-wasip1` (wasmtime) without filesystem access.
- Python regression test: `tests/test_calc_golden.py` recomputes every case with the current Python code and requires exact equality. A Python change that alters a golden must regenerate it deliberately with the script (stated in the failure message).

### Golden inputs

1. `tests/fixtures/apple_facts.json` (real Apple 52/53-week rows, float lane).
2. `fa/demo_financials.py` books (Decimal lane).
3. Edge-case builders already in the tests (inventory section 9), including the boundary day counts 79/80/99/100/101 and 349/350/380/381, 52/53-week quarter mixes, gaps/overlaps, YTD, restatements, mixed attribution, zero denominators, negative bases, non-ASCII digits and trailing newlines in labels.
4. **Real issuers from the local corpus copy** (read-only): Docker container `filings-analyst-db` on `127.0.0.1:5433`, database `postgres`, 501 companies and 12.7M facts. Connection string is `DATABASE_URL` in the main checkout's `.env`; read it with python-dotenv, never print it. Use the 20 benchmark issuers (AAPL AMZN F GOLD GOOGL GS HOOD META MSFT MU NVDA TSLA LULU HPE LOW HD JNJ JPM XOM DHI). Commit statement **tables** (the `build_from_rows` output) and analytics outputs for them, plus a bounded raw-row sample per issuer for `pick_canonical`/`derive_q4` (keep the committed golden set under ~15 MB total). This is a local copy: no production access.

## Crate layout (`rust/` workspace)

- `rust/fa-core`: pure library, no I/O, no FFI. Builds for native, `wasm32-wasip1` and `wasm32-unknown-unknown`. Modules: `pysum`, `fiscal`, `labels`, `ops` (the 28 `OPS` plus `recompute` with Python's error triggers mapped to `Option`/`Result`), `fiscal_identity`, `earnings`, `periods` (`trailing_window`, `trailing_year_start`, `pick_canonical`, `derive_q4`), `valuation` (EV/EBITDA), `analytics` (`Grid`, `DerivedFact`, every fact family, gating, `analyze`), `review` (working capital: DSO/DIO/DPO/CCC and the rest of `review.*` that `analyze(review=True)` emits), `bridge` (`bridge_facts`). Text in formulas and labels is ported verbatim, including `÷ − ×`, `f"{v:,.0f}"` (round-half-even on the exact binary value) and `%g`.
- `rust/fa-core-py`: PyO3 + maturin extension module `fa_core_native` (abi3, Python ≥ 3.12). Excluded from `default-members`, so `cargo test` at `rust/` does not need Python.
- Shared dependencies: `serde`, `serde_json` (`float_roundtrip`), `indexmap`, `rust_decimal`. Ask the main loop before adding others.

## The `FA_CORE` switch

- `fa/core_backend.py`: reads `FA_CORE` once (`python` default, `rust`, `shadow`; any other value falls back to `python` with one warning). `rust`/`shadow` without an importable `fa_core_native` falls back to `python` with one warning, and `active_mode()` reports the real mode.
- Dispatch is per public function, by a decorator on the Python implementation, so `python` mode costs one cached branch. Dispatched in phase 1: the seven `fiscal` functions, the label helpers, `recompute`, `trailing_window`, `trailing_year_start`, `pick_canonical`, `derive_q4`, `ev_to_ebitda`, and `analyze`.
- `shadow` runs both, returns the Python result, and on any difference logs one structured warning (`fa_core_shadow_mismatch`, function name, a short digest of the arguments, first differing path) and increments a per-function mismatch counter readable in-process. Exceptions must match by class.

## Commands

- Rust: `cd rust && PATH="$HOME/.cargo/bin:$PATH" cargo test -p fa-core` and `... cargo test -p fa-core --target wasm32-wasip1`; `cargo build -p fa-core --target wasm32-unknown-unknown`.
- Python suite in each mode, from the worktree root: `FA_CORE=<mode> ../../../.venv/bin/python -m pytest tests --ignore=tests/integration -q -p no:cacheprovider > <log> 2>&1`. Baseline: 5,499 passed, 1 skipped in python mode.
- Logs go to `docs/rust/logs/` when they are acceptance evidence, otherwise to the session scratchpad.

## Exit evidence (all required)

1. Golden parity report `docs/rust/GOLDEN-PARITY-REPORT.md`: cases per group, passes, the one tolerance and why.
2. Python suite logs in all three modes, with the same pass count as the baseline.
3. Shadow benchmark: every one of the 501 local-corpus companies through `analyze` (and the dispatched functions it reaches) in shadow mode, zero mismatches, log committed.
4. `cargo test` logs native and `wasm32-wasip1`; `wasm32-unknown-unknown` build log.
5. TTM speed benchmark over all 501 companies: Python vs Rust native vs Rust through the binding, with machine, commit and method stated.
6. Surprise listed as not ported, with the reason, in the report and `PENDING-APPROVALS.md`.
