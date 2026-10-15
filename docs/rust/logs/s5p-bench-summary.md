### Whole-corpus totals (seconds for all companies; median of repetitions, [min–max])

| Measure | Python | Rust via binding (FA_CORE=rust) | Rust native | Python ÷ binding | Python ÷ native |
|---|---:|---:|---:|---:|---:|
| grid set-up | 0.091 [0.090–0.095] | 0.093 [0.092–0.094] | 0.062 [0.060–0.064] | 1.0× | 1.5× |
| TTM (`ttm_facts`, grid prebuilt) | 0.225 [0.223–0.228] | 0.226 [0.223–0.229] | 0.071 [0.068–0.071] | 1.0× | 3.2× |
| `analyze`, review off | 1.565 [1.558–1.607] | 1.485 [1.469–1.524] | 0.655 [0.646–0.660] | 1.1× | 2.4× |
| `analyze`, review on | 1.883 [1.852–1.906] | 1.719 [1.699–1.785] | 0.780 [0.768–0.799] | 1.1× | 2.4× |
| statement building (`build_from_rows` + `number_cells`) | — | — | — | — | — |
| native output encoding (`to_json`, review off) | — | — | 0.420 [0.411–0.421] | — | — |

### Per company (ms; each company's median over repetitions, then across the companies)

| Measure | Runner | p50 | p90 | max |
|---|---|---:|---:|---:|
| grid set-up | Python | 0.181 | 0.197 | 0.359 |
| grid set-up | Rust via binding (FA_CORE=rust) | 0.183 | 0.199 | 0.369 |
| grid set-up | Rust native | 0.123 | 0.143 | 0.183 |
| TTM (`ttm_facts`, grid prebuilt) | Python | 0.469 | 0.550 | 0.606 |
| TTM (`ttm_facts`, grid prebuilt) | Rust via binding (FA_CORE=rust) | 0.458 | 0.531 | 0.623 |
| TTM (`ttm_facts`, grid prebuilt) | Rust native | 0.147 | 0.173 | 0.188 |
| `analyze`, review off | Python | 3.156 | 3.660 | 9.603 |
| `analyze`, review off | Rust via binding (FA_CORE=rust) | 3.032 | 3.447 | 9.403 |
| `analyze`, review off | Rust native | 1.346 | 1.556 | 1.764 |
| `analyze`, review on | Python | 3.739 | 4.424 | 11.1 |
| `analyze`, review on | Rust via binding (FA_CORE=rust) | 3.521 | 3.978 | 9.850 |
| `analyze`, review on | Rust native | 1.603 | 1.876 | 2.204 |
| native output encoding (`to_json`, review off) | Rust native | 0.867 | 1.061 | 1.290 |

### Per-company speed-up (Python median ÷ runner median)

| Measure | Runner | min | p10 | p50 | max | companies where the runner is slower |
|---|---|---:|---:|---:|---:|---:|
| grid set-up | Rust via binding (FA_CORE=rust) | 0.5× | 1.0× | 1.0× | 1.5× | 344 |
| grid set-up | Rust native | 0.8× | 1.2× | 1.5× | 8.5× | 3 |
| TTM (`ttm_facts`, grid prebuilt) | Rust via binding (FA_CORE=rust) | 0.0× | 0.9× | 1.0× | 1.1× | 121 |
| TTM (`ttm_facts`, grid prebuilt) | Rust native | 2.8× | 3.1× | 3.2× | 229.7× | 0 |
| `analyze`, review off | Rust via binding (FA_CORE=rust) | 0.3× | 0.9× | 1.1× | 3.0× | 119 |
| `analyze`, review off | Rust native | 1.5× | 2.2× | 2.4× | 7.0× | 0 |
| `analyze`, review on | Rust via binding (FA_CORE=rust) | 0.3× | 1.0× | 1.1× | 3.7× | 75 |
| `analyze`, review on | Rust native | 1.6× | 2.2× | 2.3× | 7.6× | 0 |

### Output cross-check (counts per company must agree)

- ttm_facts: total 24,708; all runners agree per company: True
- derived_review_off: total 260,411; all runners agree per company: True
- derived_review_on: total 321,712; all runners agree per company: True

### Binding counters during the timed warm-up (FA_CORE=rust)

- grid+ttm: calls 36,800 {'analytics.parse_label': 36299, 'analytics.ttm_facts': 501}; fallbacks 0; rust_failures 0
- analyze_off: calls 501 {'analytics.analyze': 501}; fallbacks 0; rust_failures 0
- analyze_on: calls 501 {'analytics.analyze': 501}; fallbacks 0; rust_failures 0

Python: {"started_utc": "2026-10-15T16:11:12+00:00", "commit": "38846c6ada783d7bdf7321078bc950363e8d61d8", "python": "3.14.6", "fa_core_mode": "python", "native_module": null, "machine": {"hw.model": "Mac16,10", "cpu": "Apple M4", "ncpu": "10", "memory_bytes": "17179869184", "os": "macOS-15.6-arm64-arm-64bit-Mach-O", "loadavg": [4.23, 6.92, 7.31]}, "finished_loadavg": [4.61, 6.72, 7.22], "runner": "python 3.14.6 FA_CORE=python", "reps": 7, "companies": 501}

Rust via binding (FA_CORE=rust): {"started_utc": "2026-10-15T16:11:49+00:00", "commit": "7450ef54c68e2a9bbcd9aaab6783eeea348f77fa", "python": "3.14.6", "fa_core_mode": "rust", "native_module": "/Users/zazu/Desktop/Projects/Stock Filing app/.venv/lib/python3.14/site-packages/fa_core_native/__init__.py", "machine": {"hw.model": "Mac16,10", "cpu": "Apple M4", "ncpu": "10", "memory_bytes": "17179869184", "os": "macOS-15.6-arm64-arm-64bit-Mach-O", "loadavg": [4.48, 6.66, 7.2]}, "finished_loadavg": [4.19, 6.38, 7.08], "runner": "python 3.14.6 FA_CORE=rust", "reps": 7, "companies": 501}

Rust native: {"runner": "rust native (cargo --release example bench_calc)", "fa_core_version": "0.1.0", "sum_semantics": "Py314", "reps": 7, "companies": 501, "decode_total_seconds": 1.4477296349999995}
