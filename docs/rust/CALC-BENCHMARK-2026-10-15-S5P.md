# Calculation speed after the coarse boundary (S5.P, 2026-10-15)

> **Update, S5.P2 (2026-10-15 16:43–16:47 UTC).** See [the S5.P2 rerun](#s5p2-rerun-static-keys-and-both-interpreters) below. After commits `a2db390` and `a487427`, the binding is faster than Python for TTM and for `analyze` (review off and on), on median and on total, under both CPython 3.14.6 and 3.12.10. The run was under load average 3.4–4.3, not on a quiet machine.

Rerun of [CALC-BENCHMARK-2026-10-15.md](CALC-BENCHMARK-2026-10-15.md) after slice 5.P (R9 in [PHASE-5-SPEC.md](PHASE-5-SPEC.md)). Measured 2026-10-15 16:11–16:13 UTC by worker S5.P on the same machine and local corpus copy, with the same script and method. Nothing was deployed.

**Client outcome.** Before anyone switches production to `FA_CORE=rust` for speed, this shows whether the Rust core is now faster than Python end to end, through the binding the app would use.

## Answer first

CPython 3.14.6. Totals are the sum over all 501 companies, as the median of 7 repetitions.

| Work | Python | Rust native | Old binding (S1.4) | New binding (S5.P) |
|---|---:|---:|---:|---:|
| TTM (`ttm_facts`, grid prebuilt) | 0.225 s | **0.071 s (3.2×)** | 0.433 s (0.5×; per-row helpers) | 0.226 s (**1.0×**, one call) |
| `analyze`, review off | 1.565 s | **0.655 s (2.4×)** | 4.870 s (0.3×) | **1.485 s (1.05×)** |
| `analyze`, review on | 1.883 s | **0.780 s (2.4×)** | 5.622 s (0.3×) | **1.719 s (1.10×)** |

The old-binding column is copied from the S1.4 run (same machine, same corpus, earlier code); the other three columns are this run.

1. **Native Rust `analyze` is now 2.4× faster than Python** (it was 0.85×). The S1.4 sample's allocator time came almost entirely from `data_notes` cloning every table's lines to count tagged lines; it now borrows them. Native TTM stays about 3.2× faster.
2. **Through the binding, `analyze` is now faster than Python, by a small margin:** 1.04× on the median company and 1.05× on the total with review off; 1.06× and 1.10× with review on. 119 (review off) and 75 (review on) of 501 companies are still slower than Python.
3. **TTM through the binding is level with Python, not faster:** 0.458 ms against 0.469 ms on the median company (1.02×), but 0.226 s against 0.225 s on the total. 121 companies are slower.
4. **The outputs agree.** Every runner produced the same per-company counts (24,708 TTM facts; 260,411 and 321,712 derived facts). The binding run used Rust for every call: 501 `ttm_facts` calls and 501 `analyze` calls per review setting, 0 fallbacks, 0 Rust failures. The corpus shadow run compared 2,172,579 calls, including 1,002 `analyze` and 1,002 `ttm_facts` calls, with 0 mismatches.

**What this means.** Phase 1's `rust-core-speed` milestone asks for Rust faster than Python end to end, on median and on total, for `analyze` (review off and on) and TTM. `analyze` now meets that on this run, narrowly. TTM does not: it is level. The milestone is **not** closed by this run. The Python 3.12.10 rerun has not been done (see "Not measured").

## Method

Same as [CALC-BENCHMARK-2026-10-15.md](CALC-BENCHMARK-2026-10-15.md), with these differences:

| Item | Value |
|---|---|
| Code | Commits `6513784`, `2cb642b`, `c959faa` and `38846c6` on `build/session-2`. The Python run's identity says `38846c6`. Another builder committed between the runs, so the binding run says `7450ef5`; `fa/`, `rust/fa-core` and `rust/fa-core-py` are the same in both. The extension is `maturin develop --release` (abi3) from `38846c6`. |
| Background load | Other builders were running. Load average 4.2–7.3 during the runs (S1.4: 2.6–3.9). Every workload is single-threaded. |
| Inputs | A fresh `bench_calc.py export` (56.9 s) from the same corpus copy (501 companies, 12,725,113 facts, max `filed` 2026-09-08). It has 1,516,853 statement rows, against S1.4's 1,517,760: statement building changed between the two runs (phase-4 work, for example S4.9's withheld Q4s). The shadow run and S4.9 report the same 1,516,853 rows. So the inputs are this code's tables for the same companies, not byte-identical to S1.4's. |
| Measures | `grid`, `ttm`, `analyze_off`, `analyze_on` and the native `to_json`. Statement building was skipped (`--skip-build`); this slice did not change it. |
| Binding of TTM | `analytics.ttm_facts` is now dispatched as one call (`fa_core_native.ttm_facts_state`). It builds the Rust grid from the Python `_Grid`'s own state (periods, axes, counter, and the cells of the 11 trailing lines) and leaves the grid untouched. `ttm_facts` then applies the reported grid changes (notes, counter, unreconciled years). The TTM row times all of that. |

## Results, CPython 3.14.6 (7 repetitions)

### Whole corpus (seconds for all 501 companies: median of the 7 pass totals, [min–max])

| Measure | Python | New binding | Rust native | Python ÷ binding | Python ÷ native | Old binding (S1.4) |
|---|---:|---:|---:|---:|---:|---:|
| grid set-up | 0.091 [0.090–0.095] | 0.093 [0.092–0.094] | 0.062 [0.060–0.064] | 1.0× | 1.5× | 0.099 |
| TTM | 0.225 [0.223–0.228] | 0.226 [0.223–0.229] | 0.071 [0.068–0.071] | 1.0× | 3.2× | 0.433 |
| `analyze`, review off | 1.565 [1.558–1.607] | 1.485 [1.469–1.524] | 0.655 [0.646–0.660] | 1.05× | 2.4× | 4.870 |
| `analyze`, review on | 1.883 [1.852–1.906] | 1.719 [1.699–1.785] | 0.780 [0.768–0.799] | 1.10× | 2.4× | 5.622 |
| native output encoding (`to_json`, review off) | — | — | 0.420 [0.411–0.421] | — | — | — |
| native input decoding (JSON → tables, measured once) | — | — | 1.448 | — | — | — |

The pass ranges of Python and the new binding overlap for TTM (0.223–0.228 against 0.223–0.229) and for review-off `analyze` (1.558–1.607 against 1.469–1.524 do not overlap; review-on 1.852–1.906 against 1.699–1.785 do not overlap).

### Per company (ms; each company's median over the passes, then across the companies)

| Measure | Runner | p50 | p90 | max |
|---|---|---:|---:|---:|
| TTM | Python | 0.469 | 0.550 | 0.606 |
| TTM | New binding | 0.458 | 0.531 | 0.623 |
| TTM | Rust native | 0.147 | 0.173 | 0.188 |
| `analyze`, review off | Python | 3.156 | 3.660 | 9.603 |
| `analyze`, review off | New binding | 3.032 | 3.447 | 9.403 |
| `analyze`, review off | Rust native | 1.346 | 1.556 | 1.764 |
| `analyze`, review on | Python | 3.739 | 4.424 | 11.1 |
| `analyze`, review on | New binding | 3.521 | 3.978 | 9.850 |
| `analyze`, review on | Rust native | 1.603 | 1.876 | 2.204 |
| grid set-up | Python / binding / native | 0.181 / 0.183 / 0.123 | 0.197 / 0.199 / 0.143 | 0.359 / 0.369 / 0.183 |
| output encoding (`to_json`) | Rust native | 0.867 | 1.061 | 1.290 |

S1.4's old binding: TTM p50 0.913 ms, `analyze` p50 10.1 ms (off) and 11.7 ms (on).

### Per-company speed-up (Python median ÷ runner median; above 1 means faster than Python)

| Measure | Runner | min | p10 | p50 | max | Companies where the runner is slower |
|---|---|---:|---:|---:|---:|---:|
| TTM | New binding | 0.0× (a company with no TTM window; timer floor) | 0.9× | 1.0× | 1.1× | 121 |
| TTM | Rust native | 2.8× | 3.1× | 3.2× | 229.7× | 0 |
| `analyze`, review off | New binding | 0.3× | 0.9× | 1.1× | 3.0× | 119 |
| `analyze`, review off | Rust native | 1.5× | 2.2× | 2.4× | 7.0× | 0 |
| `analyze`, review on | New binding | 0.3× | 1.0× | 1.1× | 3.7× | 75 |
| `analyze`, review on | Rust native | 1.6× | 2.2× | 2.3× | 7.6× | 0 |
| grid set-up | New binding | 0.5× | 1.0× | 1.0× | 1.5× | 344 |
| grid set-up | Rust native | 0.8× | 1.2× | 1.5× | 8.5× | 3 |

## Where the binding's time goes

`fa_core_native.analyze_phases` times the three steps inside one `analyze` call (review off, one pass over the corpus, under load 6–7, so read the shares rather than the absolute values):

| Step | Median per company | Corpus total |
|---|---:|---:|
| Convert the tables in (about 12,000 nodes per company after pruning) | 0.81 ms | 0.40 s |
| Compute (`analyze_with`) | 1.44 ms | 0.67–0.70 s |
| Build the Python `Analysis` | 0.46 ms | 0.21–0.23 s |
| Outside the three steps: freeing the converted tables and the Rust result | about 0.75 ms | about 0.38 s |

So about half of the binding's time is the boundary: allocating and freeing a Rust copy of each node (each dict key and string is its own allocation) and creating the result objects. TTM has the same shape at a smaller scale: about 0.15 ms of compute inside a 0.46 ms call.

## Not measured

- **CPython 3.12.10 (production).** Not rerun in this slice: the session's 3.12.10 venv from S5.0 no longer exists. uv's `cpython-3.12.10` is installed, so the next step is a scratch venv (`uv venv -p 3.12.10`, `uv pip install --offline -r requirements.lock`), `maturin build --release` and the two `measure` runs above.
- Statement building (`--skip-build`).

## Reproduce

```sh
S=/path/outside/the/repo
FA_CORE=python python scripts/bench_calc.py export $S/corpus
FA_CORE=python python scripts/bench_calc.py measure $S/corpus --out python.json --reps 7 --skip-build
FA_CORE=rust   python scripts/bench_calc.py measure $S/corpus --out rust-binding.json --reps 7 --skip-build
(cd rust && cargo build --release -p fa-core --example bench_calc)
rust/target/release/examples/bench_calc $S/corpus/tables.jsonl --reps 7 --out rust-native.json --write-results $S/corpus/native-results.jsonl
python scripts/bench_calc.py summarize --python python.json --rust-binding rust-binding.json --rust-native rust-native.json
```

## Files

- Raw results: [s5p-bench-python.json](logs/s5p-bench-python.json), [s5p-bench-rust-binding.json](logs/s5p-bench-rust-binding.json), [s5p-bench-rust-native.json](logs/s5p-bench-rust-native.json); summary output: [s5p-bench-summary.md](logs/s5p-bench-summary.md).
- Profiling aid: `rust/fa-core/examples/analyze_loop.rs` (decodes once, then runs `analyze` in a loop for a sampler).

## S5.P2 rerun: static keys and both interpreters

Measured 2026-10-15 16:43–16:47 UTC by worker S5.P2 on the same machine, from the same corpus export, with the same script and `--reps 7 --skip-build`. Nothing was deployed.

- **Code.**
  - New binding: `a487427`, which adds static dict keys, the Fx hasher for `PyDict` and date checks without formatting.
  - Old binding: the S5.P build of `59b0902`, saved before the rebuild and loaded with `PYTHONPATH`.
  - Python: unchanged.
  - Native: `bench_calc` example at `a487427`.
- **Interpreters.** The 3.14.6 venv, and a scratch 3.12.10 venv built with `uv venv -p 3.12.10 --offline` and `uv pip install --offline -r requirements.lock`. The binding wheel for it came from `maturin build --release -i venv312`.
- **Load.**
  - The target was a 1-minute load average under 2. After about nine minutes it was still 3.3–3.6, from macOS `mediaanalysisd` and Spotlight, not from other builders.
  - The runs then went ahead at load 3.4–4.3 ([load log](logs/s5p2-bench-load.txt)). For each interpreter, Python, the old binding and the new binding ran back to back in one window.
  - **These are not quiet-machine numbers.**

### Median per company (ms) / total for 501 companies (s, median of 7 passes)

| Interpreter | Measure | Python | Old binding | New binding | Rust native | New binding ÷ Python (median / total) |
|---|---|---:|---:|---:|---:|---|
| 3.14.6 | TTM | 0.461 / 0.220 | 0.453 / 0.222 | 0.348 / 0.170 | 0.097 / 0.047 | 1.33× / 1.29× |
| 3.14.6 | `analyze`, review off | 3.102 / 1.526 | 3.026 / 1.471 | 2.567 / 1.247 | 1.211 / 0.591 | 1.21× / 1.22× |
| 3.14.6 | `analyze`, review on | 3.676 / 1.821 | 3.493 / 1.705 | 3.009 / 1.472 | 1.467 / 0.709 | 1.22× / 1.24× |
| 3.14.6 | grid set-up | 0.185 / 0.092 | 0.184 / 0.092 | 0.186 / 0.094 | 0.082 / 0.042 | 1.0× / 0.98× (Python `_Grid` in both) |
| 3.12.10 | TTM | 0.418 / 0.199 | 0.457 / 0.224 | 0.342 / 0.168 | (same) | 1.22× / 1.19× |
| 3.12.10 | `analyze`, review off | 3.099 / 1.590 | 2.979 / 1.467 | 2.532 / 1.244 | (same) | 1.22× / 1.28× |
| 3.12.10 | `analyze`, review on | 3.726 / 1.909 | 3.417 / 1.676 | 2.954 / 1.451 | (same) | 1.26× / 1.32× |

- **Pass ranges** (min–max of the 7 pass totals) do not overlap Python's for any binding row. Under 3.14.6, for example: TTM 0.169–0.171 against 0.218–0.222; `analyze` off 1.244–1.257 against 1.513–1.546.
- **Companies slower than Python (new binding):**
  - 3.14.6: TTM 31, `analyze` off 27, `analyze` on 23;
  - 3.12.10: TTM 35, `analyze` off 28, `analyze` on 20;
  - old binding: 90–499.
- **Every binding run used Rust for every call:** 501 `ttm_facts` and 501 `analyze` calls per setting, 0 fallbacks, 0 Rust failures.

**What this means.** On this run, the phase-1 `rust-core-speed` criteria are met under both interpreters. The old binding, rerun in the same window, does not meet them: its TTM is level under 3.14.6 and slower under 3.12.10. The quiet-machine rerun is still owed.

### Files

- Raw results:
  - [3.14 Python](logs/s5p2-bench-314-python.json), [3.14 old binding](logs/s5p2-bench-314-old-binding.json), [3.14 new binding](logs/s5p2-bench-314-new-binding.json);
  - [3.12 Python](logs/s5p2-bench-312-python.json), [3.12 old binding](logs/s5p2-bench-312-old-binding.json), [3.12 new binding](logs/s5p2-bench-312-new-binding.json);
  - [native](logs/s5p2-bench-rust-native.json).
- Comparison: [s5p2-bench-compare.txt](logs/s5p2-bench-compare.txt), made by [s5p2-compare.py](logs/s5p2-compare.py). The runner script is [s5p2-bench.sh](logs/s5p2-bench.sh).
