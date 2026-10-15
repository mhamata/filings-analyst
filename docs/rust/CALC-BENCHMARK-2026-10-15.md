# Calculation speed benchmark: Python vs Rust native vs Rust through the binding (2026-10-15)

Phase 1 exit evidence 5 ([PHASE1-SPEC.md](PHASE1-SPEC.md), "Exit evidence"). Measured 2026-10-15 03:40–03:57 UTC by worker S1.4 on the local corpus copy. All runs are on one machine; nothing was deployed.

**Client outcome.** Before anyone switches production to `FA_CORE=rust` for speed, this shows how fast each path is on all 501 companies, on the same inputs.

## Answer first

Results below are for CPython 3.14.6. Totals are the sum over all 501 companies, as the median of 7 repetitions.

| Work | Python | Rust native | Rust through the binding (`FA_CORE=rust`) |
|---|---:|---:|---:|
| TTM (`ttm_facts`, grid prebuilt) | 0.203 s | **0.064 s (3.1× faster)** | 0.433 s (2.1× slower; per-row helpers) |
| `analyze`, review off | 1.563 s | 1.846 s (1.18× slower) | 4.870 s (3.1× slower) |
| `analyze`, review on | 1.855 s | 1.991 s (1.07× slower) | 5.622 s (3.0× slower) |
| Statement building (Python code; per-row helpers bound) | 10.736 s | not ported | 18.222 s (1.7× slower) |

1. **TTM is about 3× faster in native Rust.** Per company the median is 0.135 ms against Python's 0.421 ms, and Rust is faster for every company with a TTM window. TTM is a small part of `analyze`, though: 0.2 s of Python's 1.56 s.
2. **Native Rust `analyze` is not faster than Python. It is 7–18% slower.** Per company the median is 3.79 ms against Python's 3.15 ms (review off), and Rust is slower for 480 of 501 companies. A CPU sample (below) shows the time going to memory allocation and copying, not to arithmetic.
3. **Through the binding, every measured path is slower than Python:**
   - `analyze` costs about 3× Python, because converting the tables into Rust and the result back adds about 6.3 ms per company;
   - per-row helpers called from Python code (TTM's `trailing_window`/`prior_quarter_label`, statement building's `pick_canonical`/`derive_q4`) cost 1.7–2.1× Python.

   This matches the S1.3 per-call overhead measurements.
4. **The production interpreter, CPython 3.12.10, gives the same picture:** binding `analyze` 0.3×, native TTM 2.8×, native `analyze` 0.9× (table below).
5. **The outputs agree.** Every runner produced the same number of TTM facts (24,899) and derived facts per company (260,630 with review off, 321,958 with review on). Native Rust results, compared field by field with Python for all 1,002 analyses, differ in 0. The binding run used Rust for every call: 0 fallbacks and 0 Rust failures.

**What this means.** Today `FA_CORE=rust` would make the statement and analysis path slower, not faster. The value of phase 1 is parity: proven identical numbers, a WebAssembly-capable core and a shadow switch. Speed would need two separate pieces of work:
- an allocation pass on fa-core's `analyze`;
- cheaper conversion at the boundary, or moving whole-statement work (phase 5) into Rust so that tables do not cross the boundary.

No speed advantage of Rust in the app path is claimed here.

## Method

| Item | Value |
|---|---|
| Machine | `hw.model` Mac16,10 (Mac mini), Apple M4, 10 cores, 16 GB, macOS 15.6 (arm64) |
| Background load | Other sessions were running. Load average 3.0–3.5 during the 3.14 runs and 2.6–3.9 during the 3.12 runs. Every workload is single-threaded. |
| Code | Commit `b62d623`. `fa/`, `api/`, `rust/fa-core` and `rust/fa-core-py` are identical to `9d0c952` and `492af9e`. The bench scripts and example are new and uncommitted. |
| Python | CPython 3.14.6 (main venv) and CPython 3.12.10 (uv build, scratch venv, `requirements.lock`) |
| Rust | rustc 1.99.0, `--release` (thin LTO, `codegen-units = 1`), `fa-core` 0.1.0. The extension is the abi3 wheel built from HEAD (`maturin develop --release` for 3.14 and `maturin build --release` for 3.12). |
| Corpus | Local copy (read-only, 127.0.0.1:5433): 501 companies, 12,725,113 facts, max `filed` 2026-09-08. Statement look-back pinned to 2026-10-14; horizon 8 quarters and 5 years; 1,517,760 statement rows. |
| Inputs | `scripts/bench_calc.py export` built each company's numbered tables once, with the golden capture's loader (`corpus_tables`; no new SQL), in python mode. The tables were written to the scratchpad as pickles (Python objects, as the app builds them) and as golden-encoded JSON lines for Rust (176 MB, outside the repo). The export also recorded the exact `build_from_rows` calls, and a replay of each company's calls was checked to give identical tables. |
| Excluded from TTM and `analyze` timings | Database reads, statement building, unpickling (Python) and JSON decoding (Rust). Each timed call gets freshly loaded tables. |
| Repetitions | One untimed warm-up pass, then 7 timed passes over all 501 companies (3 for the 3.12.10 supplement). Each measure loops over all companies before the next measure starts. Reported: the median of the per-pass totals, with min and max; and per company, the median over passes, then p50/p90/max across companies. |
| Timers | Python `time.perf_counter`; Rust `std::time::Instant`. On this machine Instant ticks at about 42 ns, so a TTM call on a grid with no quarters can read 0. Such companies are left out of the per-company ratios. |
| Measures | `grid`: `_Grid(tables, 1)` / `Grid::new`. `ttm`: `ttm_facts(grid)` on that prebuilt grid, the way `analyze` calls it. `analyze_off` / `analyze_on`: `analyze(tables, review=…)`. `build`: replaying the recorded `build_from_rows` calls plus `number_cells`. `to_json_off` (native only): encoding the Rust result into the golden JSON. |
| What each runner returns | Python returns `Analysis` with `to_dict()` dicts. Through the binding, Rust converts the Python tables in and returns the same Python objects. Native returns Rust structs; encoding them is reported separately as `to_json`. |
| Binding of TTM | `ttm_facts` is not dispatched, so there is no whole-TTM call through the binding. Under `FA_CORE=rust` the Python `ttm_facts` runs with its per-row helpers (`parse_label`, `prior_quarter_label`, `trailing_window`) served by Rust; that is what the binding TTM row measures. |

## Results, CPython 3.14.6 (7 repetitions)

### Whole corpus (seconds for all 501 companies: median of the 7 pass totals, [min–max])

| Measure | Python | Rust via binding | Rust native | Python ÷ binding | Python ÷ native |
|---|---:|---:|---:|---:|---:|
| grid set-up | 0.096 [0.095–0.097] | 0.099 [0.098–0.102] | 0.071 [0.069–0.085] | 1.0× | 1.4× |
| TTM (`ttm_facts`, grid prebuilt) | 0.203 [0.202–0.203] | 0.433 [0.426–0.440] | 0.064 [0.061–0.068] | 0.5× | 3.1× |
| `analyze`, review off | 1.563 [1.551–1.580] | 4.870 [4.851–4.949] | 1.846 [1.814–1.911] | 0.3× | 0.8× |
| `analyze`, review on | 1.855 [1.852–1.868] | 5.622 [5.577–5.769] | 1.991 [1.967–2.563] | 0.3× | 0.9× |
| statement building (`build_from_rows` + `number_cells`) | 10.736 [10.710–10.765] | 18.222 [18.079–18.763] | — | 0.6× | — |
| native output encoding (`to_json`, review off) | — | — | 0.429 [0.427–0.440] | — | — |
| native input decoding (JSON → tables, measured once) | — | — | 1.479 | — | — |

Spread between passes ((max − min) ÷ median) is at most 2% for Python and at most 4% for the binding. Native passes vary more: 5% for review-off `analyze`, 11% for TTM and 23% for grid set-up. The last two total only tens of milliseconds. Native review-on `analyze` had one slow pass, 2.56 s against a median of 1.99 s; the median is used.

### Per company (ms; each company's median over the passes, then across the companies)

| Measure | Runner | p50 | p90 | max |
|---|---|---:|---:|---:|
| TTM | Python | 0.421 | 0.489 | 0.553 |
| TTM | Rust via binding | 0.913 | 1.072 | 1.185 |
| TTM | Rust native | 0.135 | 0.158 | 0.172 |
| `analyze`, review off | Python | 3.145 | 3.670 | 10.5 |
| `analyze`, review off | Rust via binding | 10.1 | 11.7 | 19.0 |
| `analyze`, review off | Rust native | 3.789 | 4.326 | 4.960 |
| `analyze`, review on | Python | 3.735 | 4.445 | 11.7 |
| `analyze`, review on | Rust via binding | 11.7 | 13.6 | 19.4 |
| `analyze`, review on | Rust native | 4.096 | 4.694 | 5.406 |
| statement building | Python | 22.3 | 26.3 | 33.7 |
| statement building | Rust via binding | 37.8 | 44.4 | 64.6 |
| grid set-up | Python / binding / native | 0.189 / 0.195 / 0.139 | 0.206 / 0.212 / 0.171 | 0.393 / 0.400 / 0.220 |
| output encoding (`to_json`) | Rust native | 0.885 | 1.080 | 1.302 |

### Per-company speed-up (Python median ÷ runner median; above 1 means faster than Python)

| Measure | Runner | min | p10 | p50 | max | Companies where the runner is slower |
|---|---|---:|---:|---:|---:|---:|
| TTM | Rust native | 1.7× | 3.0× | 3.2× | 259× (a company with no TTM window; timer floor) | 0 |
| TTM | Rust via binding | 0.4× | 0.4× | 0.5× | 1.2× | 481 |
| `analyze`, review off | Rust native | 0.1× | 0.7× | 0.8× | 2.9× | 480 |
| `analyze`, review off | Rust via binding | 0.1× | 0.3× | 0.3× | 1.2× | 498 |
| `analyze`, review on | Rust native | 0.1× | 0.8× | 0.9× | 3.0× | 424 |
| `analyze`, review on | Rust via binding | 0.1× | 0.3× | 0.3× | 1.2× | 499 |
| statement building | Rust via binding | 0.5× | 0.6× | 0.6× | 0.8× | 501 |
| grid set-up | Rust native | 0.7× | 1.1× | 1.4× | 8.4× | 20 |
| grid set-up | Rust via binding | 0.8× | 0.9× | 1.0× | 1.1× | 449 |

The 0.1× minimum for native `analyze` comes from the 6 companies whose tables produce no derived facts (APA, DTE, SYF, TFC, VMRK, XEL). For those, Python finishes in about 0.25 ms and Rust in 1.4–2.0 ms. They total 0.01 s, so they do not explain the overall result: the 495 companies with facts give 0.85× (review off) and 0.93× (review on) by themselves.

The 2.6–3.0× maxima are companies where Python had slow outliers (NOW, SJM, GOLD and CB at 9–10.5 ms in Python against 3–4 ms in Rust).

### Output cross-check and binding counters

- Per-company counts are identical for all three runners:
  - TTM facts: 24,899 in total;
  - derived facts, review off: 260,630;
  - derived facts, review on: 321,958.
- Native results compared field by field with Python (`bench_calc.py verify-native`): 1,002 analyses, 0 differ.
- Binding counters during the warm-up pass (`FA_CORE=rust`):
  - TTM: `parse_label` 35,378, `trailing_window` 21,719, `prior_quarter_label` 10,142;
  - `analyze`: 501 calls for each review setting;
  - statement building: `pick_canonical` 113,743, `derive_q4` 94,828;
  - 0 fallbacks and 0 Rust failures, so every timed call was really served by Rust.
- Neither Python `analyze` nor the binding changed its input tables (pickle comparison after each warm-up call).

## Supplement: CPython 3.12.10, the production interpreter (3 repetitions)

Same tables and method; the Rust native column is the 3.14 run above (it does not depend on the interpreter). [Log](logs/s1.4-bench-py312.log).

| Measure (whole corpus, s) | Python 3.12.10 | Rust via binding on 3.12.10 | Rust native | Python ÷ binding | Python ÷ native |
|---|---:|---:|---:|---:|---:|
| TTM | 0.181 [0.180–0.182] | 0.420 [0.420–0.420] | 0.064 | 0.4× | 2.8× |
| `analyze`, review off | 1.600 [1.598–1.604] | 4.782 [4.779–4.947] | 1.846 | 0.3× | 0.9× |
| `analyze`, review on | 1.924 [1.914–1.927] | 5.471 [5.450–5.542] | 1.991 | 0.4× | 1.0× |
| statement building | 9.441 [9.437–9.455] | 17.069 [17.021–17.140] | — | 0.6× | — |

On 3.12.10, too, the counts agree for every company, and the binding had 0 fallbacks and 0 Rust failures. A short pytest run (`-k every_bound_golden`, a few seconds) overlapped the start of the 3.12 binding pass.

## Where the time goes

**Native `analyze`.** I ran macOS `sample` (15 s, 11,554 samples) on the native benchmark. In that sample:
- about 62% of self time is in the system allocator (`malloc`/`free`);
- about 9% is in `memmove`/`memset`.

Other visible costs are SipHash over `String` keys (std `RandomState`), `PyValue::clone` and `IndexMap`/hash-table `clone_from`. No arithmetic routine is visible. The sample also covers the benchmark's untimed JSON decoding, so the shares are approximate.

The port mirrors Python's dicts with owned `PyValue` trees and string-keyed `IndexMap`s, and it clones fact indexes between stages. That costs more than CPython's reference-counted dicts. The likely levers are borrowing instead of cloning indexes, a faster hasher, and fewer intermediate allocations. These are suggestions only; none has been tried or measured.

**The binding.** Binding `analyze` minus native `analyze` is about 6.3 ms per company at the median, or about 11.7 µs per derived fact. That is the cost of converting each company's statement tables (every cell with its source tree) into Rust and its 500–650 derived-fact dicts (median) back into Python. Per-row helpers pay a fixed conversion cost on each call; S1.3 measured, for example, 64 µs for `pick_canonical` with 80 rows against 10.9 µs in Python. Hundreds of thousands of such calls make statement building 1.7× slower.

**For a WebAssembly or JSON caller.** That path pays decoding (1.48 s for the corpus), `analyze` (1.85 s) and encoding (0.43 s). That totals about 3.8 s, against Python's 1.56 s for the same work.

## Reproduce

```sh
S=/path/outside/the/repo   # this run used the session scratchpad
FA_CORE=python python scripts/bench_calc.py export $S/corpus                  # ~55 s, read-only, local DB
FA_CORE=python python scripts/bench_calc.py measure $S/corpus --out python.json --reps 7
FA_CORE=rust   python scripts/bench_calc.py measure $S/corpus --out rust-binding.json --reps 7
(cd rust && cargo build --release -p fa-core --example bench_calc)
rust/target/release/examples/bench_calc $S/corpus/tables.jsonl --reps 7 --out rust-native.json \
    --write-results $S/corpus/native-results.jsonl
FA_CORE=python python scripts/bench_calc.py verify-native $S/corpus $S/corpus/native-results.jsonl
python scripts/bench_calc.py summarize --python python.json --rust-binding rust-binding.json --rust-native rust-native.json
```

## Files

- `scripts/bench_calc.py`: export, measure, verify-native and summarize.
- `rust/fa-core/examples/bench_calc.rs`: the native runner. It uses only existing public `fa-core` APIs (`analytics::Grid::new`, `analytics::ttm_facts`, `analytics::analyze_with`, `codec::decode_map`); no fa-core change was needed.
- Raw results: [s1.4-bench-python.json](logs/s1.4-bench-python.json), [s1.4-bench-rust-binding.json](logs/s1.4-bench-rust-binding.json), [s1.4-bench-rust-native.json](logs/s1.4-bench-rust-native.json), [s1.4-bench-py312-python.json](logs/s1.4-bench-py312-python.json), [s1.4-bench-py312-rust-binding.json](logs/s1.4-bench-py312-rust-binding.json).
- Run logs: [s1.4-bench.log](logs/s1.4-bench.log) (3.14 run, verify-native, summary) and [s1.4-bench-py312.log](logs/s1.4-bench-py312.log).
