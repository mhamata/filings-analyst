# Gateway latency, before and after (2026-10-15)

Status: measured on one developer machine over loopback. Nothing here was deployed or measured on Fly. Every claim is relative and holds only for this host and setup (inventory section 9.4).

## Result in one paragraph

At concurrency 1 the gateway adds about 0.08 ms to every read: 0.77 ms becomes 0.85 ms at p50 and 1.28 ms becomes 1.36 ms at p95. That is about 10%, and the figure was the same in both pairs of runs. Moving a 2.1 MB uncompressed body costs about 0.36 ms more (p50 1.74 ms becomes 2.10 ms). A demo answer stream reaches its headers, first `status` frame and `done` about 0.1 ms later. The gaps between frames do not change, so no buffering shows. At concurrency 8 the median moves by less than 0.1 ms, but p95 rises by 1.9 to 4.9 ms. At concurrency 32 the single uvicorn worker is saturated: the two direct runs differ from each other more than either differs from the gateway runs, so the result is inconclusive. The gateway process served both gateway runs: 2,799 requests, which is 1,399 per run including warm-ups and session mints, plus one readiness probe. The harness recorded no errors, and every one of those 2,799 access-log lines recorded the outcome `complete`.

## Host and versions

| Item | Value |
|---|---|
| Host | Apple M4, 10 logical CPUs, 16 GB, macOS 15.6 (arm64) |
| Network | loopback only: client, gateway and uvicorn on the same machine |
| Commit | `ffc94a31dcedf83930333369b1a04abfcdada635` (`build/session-1`), plus the uncommitted G1 working tree (`rust/fa-gateway`, `scripts/http_latency.py`) |
| Gateway | `fa-gateway` 0.1.0, release profile (`lto = "thin"`, `codegen-units = 1`), rustc 1.99.0 |
| Upstream | uvicorn 0.52.4, FastAPI 0.141.1, Starlette 1.6.0, Python 3.14.6, one worker, `APP_MODE=demo`, access log on (as in production) |
| Harness | `scripts/http_latency.py`, httpx 0.28.1 (async), keep-alive pools sized to the concurrency |
| Measured | 2026-10-15 02:44 UTC |

## Setup

- **Isolation:** uvicorn ran with `PYTHON_DOTENV_DISABLED=1`, without `OPENAI_API_KEY`, `DATABASE_URL` or `ALLOW_PUBLIC_INGEST`, and with HTTP(S) proxies pointed at a closed local port. No database, OpenAI or internet call was possible.
- **Gateway config:** defaults, with `GATEWAY_LISTEN=127.0.0.1:8540` and `GATEWAY_UPSTREAM=http://127.0.0.1:8530`. The JSON access log was on at `info`, written to a file. Sessions were passthrough; limits and caches were not implemented in this build (startup log: `sessions_effective=Passthrough`, `limits_effective=Off`, `cache_effective=Off`).
- **Cache state:** the gateway had no cache. The app's in-process caches were warm: each scenario ran warm-up requests first. `/api/symbols` was measured both plainly and with `If-None-Match`, which returns 304.
- **Order:** direct (8530), gateway (8540), direct-2 and gateway-2, run back to back against the same uvicorn process, so the second pair shows run-to-run noise.
- **Load per run:**
  - GET mix: 7 request variants × 60 requests at each concurrency level (420 requests per level).
  - Financials: 30 requests for each `Accept-Encoding`, after 2 warm-ups.
  - Demo answers: 40 questions after 1 warm-up, one at a time, with a new session every 10 questions.
- **Timing:** each request is timed from send to the last body byte. The SSE stream is parsed as it arrives.

Raw results: `docs/rust/logs/g1-latency-{direct,gateway,direct-2,gateway-2}.json`.

## Results

| Scenario | direct p50 / p95 / p99 (ms) | gateway p50 / p95 / p99 (ms) | direct-2 p50 / p95 / p99 (ms) | gateway-2 p50 / p95 / p99 (ms) | errors |
|---|---|---|---|---|---|
| GET mix, concurrency 1 (420 req) | 0.77 / 1.28 / 1.41 | 0.85 / 1.36 / 1.55 | 0.76 / 1.28 / 1.39 | 0.84 / 1.36 / 1.57 | 0 / 0 / 0 / 0 |
| GET mix, concurrency 8 (420 req) | 3.18 / 7.19 / 12.52 | 3.26 / 12.10 / 22.36 | 3.12 / 7.78 / 13.56 | 3.16 / 9.66 / 18.63 | 0 / 0 / 0 / 0 |
| GET mix, concurrency 32 (420 req) | 27.83 / 106.52 / 177.05 | 36.09 / 175.28 / 240.75 | 31.77 / 148.32 / 222.47 | 18.69 / 90.77 / 132.40 | 0 / 0 / 0 / 0 |
| financials, identity (2,091,683 B on the wire) | 1.74 / 1.80 / 1.82 | 2.10 / 2.24 / 2.30 | 1.73 / 1.86 / 1.88 | 2.10 / 2.32 / 2.37 | 0 / 0 / 0 / 0 |
| financials, gzip (118,719 B on the wire) | 9.40 / 10.11 / 10.41 | 9.53 / 10.41 / 10.57 | 9.42 / 10.43 / 10.68 | 9.66 / 10.39 / 10.83 | 0 / 0 / 0 / 0 |
| answers stream, time to headers | 1.28 / 1.47 / 1.52 | 1.39 / 1.58 / 2.58 | 1.28 / 1.57 / 1.74 | 1.44 / 1.59 / 1.68 | 0 / 0 / 0 / 0 |
| answers stream, time to first `status` | 1.34 / 1.55 / 1.57 | 1.45 / 1.65 / 2.64 | 1.34 / 1.61 / 1.79 | 1.50 / 1.68 / 1.76 | 0 / 0 / 0 / 0 |
| answers stream, time to `done` | 1.40 / 1.62 / 1.65 | 1.49 / 1.67 / 2.69 | 1.39 / 1.68 / 1.84 | 1.53 / 1.71 / 1.78 | 0 / 0 / 0 / 0 |
| answers stream, inter-frame gap | 0.01 / 0.05 / 0.06 | 0.01 / 0.06 / 0.06 | 0.01 / 0.06 / 0.06 | 0.01 / 0.02 / 0.06 | 0 / 0 / 0 / 0 |

GET-mix throughput (requests/s):

| Concurrency | direct | gateway | direct-2 | gateway-2 |
|---|---|---|---|---|
| 1 | 1,213 | 1,093 | 1,215 | 1,103 |
| 8 | 2,135 | 1,680 | 2,077 | 1,878 |
| 32 | 763 | 522 | 615 | 1,004 |

Per path at concurrency 1 (p50 / p95, ms):

| Path | direct | gateway | direct-2 | gateway-2 |
|---|---|---|---|---|
| `/api/runtime` | 0.76 / 0.86 | 0.84 / 0.93 | 0.76 / 0.82 | 0.84 / 0.92 |
| `/api/symbols` | 0.69 / 0.74 | 0.77 / 0.82 | 0.69 / 0.73 | 0.77 / 0.81 |
| `/api/symbols` with `If-None-Match` (304) | 0.65 / 0.70 | 0.72 / 0.78 | 0.64 / 0.68 | 0.72 / 0.78 |
| `/api/companies/AAPL/overview` | 0.77 / 0.84 | 0.86 / 0.97 | 0.77 / 0.81 | 0.85 / 0.93 |
| `/api/filings/recent` | 0.79 / 0.86 | 0.88 / 0.97 | 0.79 / 0.86 | 0.88 / 0.94 |
| `/api/market/AAPL/quote` | 0.77 / 0.82 | 0.85 / 0.89 | 0.76 / 0.83 | 0.85 / 0.90 |
| `/api/calendar` | 1.26 / 1.43 | 1.34 / 1.56 | 1.26 / 1.42 | 1.35 / 1.58 |

## Reading the numbers

1. **The cost of the hop is small and steady when the app is not saturated.** Every path at concurrency 1 gains 0.07 to 0.09 ms, in both pairs of runs. Throughput on one connection falls about 9% (1,213 to 1,093 requests/s), because the client waits for each response before sending the next.
2. **Large bodies pay one extra copy.** The 2.1 MB identity body gains 0.36 ms (about 21%). The gzip body gains 0.1 to 0.25 ms on top of about 9.4 ms that the app spends compressing. The gateway neither compresses nor decompresses (the byte counts are identical).
3. **Streams show no buffering.** Time to headers, to the first `status` frame and to `done` each rise about 0.1 ms, and the gaps between frames do not change. Keepalive spacing over 15 s, the 60 s idle cut and client disconnects cannot be seen with instant demo answers; the Rust tests check them with tokio's paused clock (`rust/fa-gateway/tests/sse_invariants.rs`).
4. **Tails under concurrency are noisy, and at 32 the result is inconclusive.**
   - At concurrency 8, p95 rose 1.9 ms (7.78 to 9.66 ms) in one pair and 4.9 ms (7.19 to 12.10 ms) in the other.
   - At concurrency 32 the two direct runs differ by 42 ms at p95. The gateway runs land on both sides of them: worst in the first pair, best in the second. One Python worker serving 32 clients, with a Python client on the same 10 cores, dominates the result. Do not cite the concurrency-32 rows as a gateway effect in either direction.

## What this does not show

- **Fly:** the private-network hop between the `gateway` and `app` process groups (Option B), Fly's proxy, and TLS. These need a gated deploy and `fly ssh`.
- **Live mode:** live answers (up to about 75 s, with real 15 s keepalives), live calendars, and cold caches.
- **Static files:** `/` and hashed assets were not measured, because this worktree has no `web/dist` build.
- **Load-generator independence:** the Python client shares the machine with both servers, so absolute numbers include client overhead, equally in both runs. `ab` was not used as a cross-check in this slice.

## How to reproduce

```bash
# from the worktree root; the release binary comes from
#   cd rust && CARGO_TARGET_DIR=target-gateway cargo build --release -p fa-gateway
export PYTHON_DOTENV_DISABLED=1 HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 NO_PROXY=127.0.0.1,localhost
unset OPENAI_API_KEY DATABASE_URL ALLOW_PUBLIC_INGEST
APP_MODE=demo ../../../.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8530 &
GATEWAY_LISTEN=127.0.0.1:8540 GATEWAY_UPSTREAM=http://127.0.0.1:8530 rust/target-gateway/release/fa-gateway > gateway.log &
for run in direct:8530 gateway:8540 direct-2:8530 gateway-2:8540; do
  ../../../.venv/bin/python scripts/http_latency.py measure --base-url http://127.0.0.1:${run##*:} --label ${run%%:*} --out lat/${run%%:*}.json
done
../../../.venv/bin/python scripts/http_latency.py compare lat/direct.json lat/gateway.json lat/direct-2.json lat/gateway-2.json
kill %2 %1   # SIGTERM: the gateway drains, then exits
```

## Full gateway (sessions native, limits log), 2026-10-15 03:24 UTC

Status: measured on the same developer machine over loopback, with the same harness, scenarios and demo upstream as above. Nothing here was deployed or measured on Fly. Every claim is relative and holds only for this host. Planned, not yet measured: a run on Fly, live mode and TLS (see "What this does not show" above, which still applies).

### Result in one paragraph

With the proposed first-release setup (B: native sessions, limits in `log` mode, cache off), a read at concurrency 1 costs about 0.1 ms more than going straight to uvicorn: GET-mix p50 0.79 ms becomes 0.90 ms and 0.83 ms becomes 0.92 ms, and p95 gains 0.12 to 0.14 ms (about 11 to 14% at p50 and 8 to 10% at p95). That is close to the 0.08 ms measured for the pure proxy earlier, so sessions and log-mode limits add little that this setup can see. At concurrency 8 the median does not move, but p95 rises by 2.0 and 4.7 ms, the same range as the pure proxy. Concurrency 32 is inconclusive again. Stream timings to headers, first `status` and `done` rise by about 0.1 to 0.2 ms, and the gaps between frames do not change. The edge cache (C) is not part of the first release. It made the three cached routes about 2 to 3 times faster per request at concurrency 1, but its concurrency-8 tail was worse than direct in both runs for a reason these runs do not explain.

### Host and versions

| Item | Value |
|---|---|
| Host | Apple M4, 10 logical CPUs, 16 GB, macOS 15.6 (arm64); load average 2.5 to 3.4 from other processes before and after the runs |
| Commit | `e3c16085d41adf8752629efd1356f666eda68dfc` (`build/session-1`, `git rev-parse HEAD`; recorded in every JSON file). `rust/fa-gateway` has no uncommitted changes: it is the code of `3f5c079`, and the two later commits touch only `deploy/gateway/*.toml` and `docs/handoffs/PENDING-APPROVALS.md` |
| Worktree | Other slices' uncommitted changes (`fa/`, `api/services/financial_values.py`, `rust/fa-core-py`) were present and imported by uvicorn. They apply equally to A, B and C, so they cannot explain a difference between configurations, but they are part of the absolute numbers |
| Gateway | `fa-gateway` 0.1.0, release profile (`lto = "thin"`, `codegen-units = 1`), rustc 1.99.0, built just before the runs |
| Upstream | uvicorn 0.52.4, FastAPI 0.141.1, Starlette 1.6.0, Python 3.14.6, one worker, `APP_MODE=demo`, access log on |
| Harness | `scripts/http_latency.py`, httpx 0.28.1 (async), keep-alive pools sized to the concurrency; the client keeps its cookie jar, so it mints one session per client and reuses it |
| Measured | 2026-10-15 03:24:18 to 03:24:29 UTC |

### Setup

- **Isolation:** as in the first section (no `OPENAI_API_KEY`, `DATABASE_URL` or `ALLOW_PUBLIC_INGEST`, dotenv disabled, proxies pointed at a closed port).
- **Secret:** `SESSION_SECRET` was set to one fixed test value (not a real secret) for both uvicorn and the gateway, so the two sides verify each other's cookies.
- **Configurations:**
  - **A, direct:** harness to uvicorn on 8530.
  - **B, first release:** `GATEWAY_SESSIONS=native GATEWAY_LIMITS=log GATEWAY_CACHE=off`, harness to the gateway on 8540. Startup log: `sessions_effective=Native`, `limits_effective=Log`, `cache_effective=Off`.
  - **C, same with the cache on:** `GATEWAY_CACHE=on`, plus `APP_MODE=demo` in the gateway's environment (the cache stays off without it; both B and C had it set). Startup log: `cache_effective=On`.
- **Order and freshness:** one uvicorn process for all twelve measurements, in the order A1, B1, C1, A2, B2, C2. The gateway was started fresh before each B and C run and stopped after it, so every cache-on run started with an empty cache. Each scenario's warm-up requests warmed the app's in-process caches, as before.
- **Load per run:** unchanged from the first section (GET mix 7 variants × 60 requests per concurrency level, financials 30 per encoding, 40 demo answers).
- **Cache evidence:** the gateway's shutdown line recorded `cache_hits=546 cache_misses=3` in both C runs and `0 / 0` in both B runs. uvicorn's access log agrees: `/api/market/AAPL/quote`, `/api/filings/recent` and `/api/calendar` reached it 734 times each across the six runs (four runs with 183 each, plus one miss per route in each C run), while `/api/runtime` reached it 1,098 times (6 × 183).
- **Limits and errors:** the harness recorded 0 errors in all six runs. Every gateway run logged 1,400 request lines, all with outcome `complete` (status 200 or 304). `limits_exceeded` and `limits_enforced` were 0 in all four gateway runs, so the "would limit" log path and `enforce` mode were not exercised.

Raw results: `docs/rust/logs/g2-latency-{direct,native-cacheoff,native-cacheon}-{1,2}.json`.

### Results

Each cell is p50 / p95 / p99 in ms; error rate was 0.00% in every cell.

| Scenario | A direct, run 1 | A direct, run 2 | B native, cache off, run 1 | B run 2 | C native, cache on, run 1 | C run 2 |
|---|---|---|---|---|---|---|
| GET mix, concurrency 1 (420 req) | 0.79 / 1.37 / 1.59 | 0.83 / 1.47 / 1.70 | 0.90 / 1.51 / 1.96 | 0.92 / 1.59 / 1.84 | 0.79 / 1.05 / 1.18 | 0.78 / 1.10 / 1.35 |
| GET mix, concurrency 8 (420 req) | 3.43 / 8.10 / 16.19 | 3.34 / 7.47 / 12.68 | 3.34 / 10.14 / 17.30 | 3.37 / 12.13 / 20.93 | 3.12 / 15.12 / 34.80 | 2.81 / 14.23 / 20.36 |
| GET mix, concurrency 32 (420 req) | 26.99 / 114.73 / 163.17 | 36.96 / 191.31 / 272.97 | 52.33 / 193.12 / 289.68 | 23.62 / 120.49 / 157.57 | 40.56 / 215.72 / 359.42 | 27.60 / 99.89 / 149.20 |
| financials, identity (2,091,683 B on the wire) | 1.86 / 2.02 / 2.09 | 1.98 / 2.41 / 2.74 | 2.38 / 2.82 / 3.04 | 2.30 / 2.53 / 2.70 | 2.40 / 3.19 / 3.30 | 2.24 / 2.54 / 2.62 |
| financials, gzip (118,719 B on the wire) | 9.92 / 10.87 / 10.95 | 11.06 / 11.61 / 11.85 | 10.92 / 11.91 / 12.53 | 10.80 / 12.07 / 12.46 | 11.94 / 13.80 / 14.47 | 10.73 / 11.51 / 11.63 |
| answers stream, time to headers | 1.34 / 1.54 / 1.57 | 1.47 / 1.84 / 2.00 | 1.56 / 1.76 / 3.00 | 1.58 / 1.99 / 2.22 | 1.81 / 2.58 / 2.71 | 1.64 / 2.10 / 2.13 |
| answers stream, time to first `status` | 1.40 / 1.60 / 1.62 | 1.54 / 1.91 / 2.09 | 1.62 / 1.83 / 3.06 | 1.67 / 2.06 / 2.27 | 1.89 / 2.62 / 2.73 | 1.71 / 2.15 / 2.21 |
| answers stream, time to `done` | 1.46 / 1.67 / 1.68 | 1.60 / 2.02 / 2.15 | 1.65 / 2.06 / 3.09 | 1.70 / 2.08 / 2.32 | 1.96 / 2.78 / 2.84 | 1.75 / 2.21 / 2.24 |
| answers stream, inter-frame gap | 0.01 / 0.06 / 0.07 | 0.01 / 0.07 / 0.12 | 0.01 / 0.06 / 0.14 | 0.01 / 0.07 / 0.10 | 0.01 / 0.10 / 0.13 | 0.01 / 0.06 / 0.10 |

Difference from A in the paired run (ms, run 1 / run 2). Each B or C run is compared with the direct run measured just before or after it, so slow stretches of the host partly cancel.

| Scenario | B minus A, p50 | B minus A, p95 | C minus A, p50 | C minus A, p95 |
|---|---|---|---|---|
| GET mix, concurrency 1 | +0.11 / +0.09 | +0.14 / +0.12 | +0.01 / -0.05 | -0.32 / -0.36 |
| GET mix, concurrency 8 | -0.09 / +0.03 | +2.04 / +4.67 | -0.31 / -0.53 | +7.02 / +6.76 |
| GET mix, concurrency 32 | +25.34 / -13.35 | +78.39 / -70.81 | +13.57 / -9.36 | +100.99 / -91.42 |
| financials, identity | +0.52 / +0.32 | +0.79 / +0.12 | +0.54 / +0.26 | +1.17 / +0.13 |
| financials, gzip | +1.01 / -0.26 | +1.03 / +0.47 | +2.02 / -0.33 | +2.93 / -0.10 |
| stream, time to headers | +0.22 / +0.12 | +0.22 / +0.15 | +0.47 / +0.17 | +1.04 / +0.26 |
| stream, time to first `status` | +0.23 / +0.13 | +0.23 / +0.15 | +0.50 / +0.17 | +1.02 / +0.24 |
| stream, time to `done` | +0.20 / +0.09 | +0.40 / +0.06 | +0.50 / +0.15 | +1.11 / +0.20 |
| stream, inter-frame gap | +0.00 / -0.00 | -0.00 / -0.00 | +0.00 / -0.00 | +0.04 / -0.00 |

GET-mix throughput (requests/s):

| Concurrency | A run 1 | A run 2 | B run 1 | B run 2 | C run 1 | C run 2 |
|---|---|---|---|---|---|---|
| 1 | 1,150 | 1,081 | 992 | 987 | 1,427 | 1,397 |
| 8 | 1,896 | 2,047 | 1,817 | 1,722 | 1,549 | 1,705 |
| 32 | 809 | 523 | 416 | 805 | 481 | 852 |

Per path at concurrency 1 (p50 / p95, ms):

| Path | A run 1 | A run 2 | B run 1 | B run 2 | C run 1 | C run 2 |
|---|---|---|---|---|---|---|
| `/api/runtime` | 0.78 / 0.91 | 0.83 / 1.09 | 0.91 / 1.18 | 0.93 / 1.11 | 0.94 / 1.15 | 0.95 / 1.36 |
| `/api/symbols` | 0.71 / 0.81 | 0.75 / 0.91 | 0.82 / 1.10 | 0.84 / 0.94 | 0.85 / 1.01 | 0.85 / 1.04 |
| `/api/symbols` with `If-None-Match` (304) | 0.66 / 0.75 | 0.69 / 0.86 | 0.76 / 0.91 | 0.78 / 0.87 | 0.80 / 1.03 | 0.78 / 0.98 |
| `/api/companies/AAPL/overview` | 0.79 / 0.92 | 0.83 / 1.00 | 0.89 / 1.08 | 0.92 / 1.18 | 0.95 / 1.09 | 0.94 / 1.19 |
| `/api/filings/recent` | 0.83 / 1.02 | 0.87 / 1.11 | 0.93 / 1.14 | 0.96 / 1.14 | 0.42 / 0.48 | 0.43 / 0.50 |
| `/api/market/AAPL/quote` | 0.79 / 0.86 | 0.82 / 1.12 | 0.90 / 1.18 | 0.92 / 1.09 | 0.40 / 0.46 | 0.41 / 0.45 |
| `/api/calendar` | 1.35 / 1.69 | 1.43 / 1.75 | 1.46 / 2.03 | 1.54 / 1.90 | 0.42 / 0.46 | 0.43 / 0.52 |

### Conclusions (relative, this host only)

1. **The first release (B) adds about 0.1 ms to a read at concurrency 1.** Every path gains 0.09 to 0.13 ms at p50 in both pairs, and the GET-mix p95 gains 0.12 to 0.14 ms. The earlier pure-proxy figure was 0.08 ms. The extra 0.01 to 0.05 ms for native sessions and log-mode limits is smaller than the difference between the two direct runs (0.04 ms at p50, 0.10 ms at p95), so no cost of sessions or limits can be separated from noise here.
2. **At concurrency 8, B's p95 is 2.0 and 4.7 ms above direct; p50 is unchanged.** The earlier pure proxy showed +1.9 and +4.9 ms, so the tail cost looks the same with sessions and limits added. The per-path p95s at concurrency 8 (6 to 18 ms) are too noisy to rank paths.
3. **At concurrency 32 the result is inconclusive.** The two direct runs differ by 77 ms at p95 (114.7 vs 191.3), and B and C land on both sides of them, worst in run 1 and best in run 2. One Python worker plus a Python client on the same 10 cores dominates. Do not cite these rows as a gateway effect in either direction.
4. **Large bodies pay one more copy.** The identity body gains 0.32 to 0.52 ms at p50 (the earlier pure proxy: 0.36 ms). The gzip rows are inconclusive: the app's own compression time varied by 1.1 ms between the two direct runs (9.92 vs 11.06 ms), more than the gateway effect (+1.01 and -0.26 ms).
5. **Streams show no buffering with sessions and limits.** Time to headers, to first `status` and to `done` rise by 0.09 to 0.23 ms at p50 (p95 up to +0.40 ms in one run), and the inter-frame gap is unchanged (p50 0.01 ms, p95 0.06 to 0.07 ms in all A and B runs). The first pair is slightly worse than the second; the second direct run was itself 0.13 ms slower than the first, so treat the delta as 0.1 to 0.2 ms. Each answer request now also passes a session check and a log-mode limit check in the gateway; no limit event occurred.
6. **The cache (C) does not apply to the first release, which ships with it off.** For reference only:
   - At concurrency 1 the three cached routes took 0.40 to 0.43 ms at p50 (quote, filings, calendar) against 0.79 to 1.43 ms direct, so the GET-mix p95 fell 0.32 to 0.36 ms below direct. The uncached paths cost the same as in B (within 0.06 ms at p50).
   - At concurrency 8, C's p95 was 7.0 and 6.8 ms above direct, worse than B, and the uncached routes rose too (for example `/api/runtime` p95 13.9 and 14.1 ms vs 6.0 and 6.6 ms direct). This run set cannot say why. One untested explanation is that answering three of seven variants instantly lets the closed-loop client push more load at the one uvicorn worker; another is gateway overhead. Re-measure with a load generator that does not share the machine's CPUs before relying on, or enabling, the cache.
   - The cache-on stream rows were slower in run 1 (time to headers p50 +0.47 ms over direct) than in run 2 (+0.17 ms). A POST does not touch the cache, so treat this as noise until repeated.
7. **Noise level to keep in mind:** direct-vs-direct differences were up to 0.04 ms (p50) and 0.10 ms (p95) at concurrency 1, 1.1 ms on gzip financials, 0.6 ms on the p95 at concurrency 8, and 77 ms on the p95 at concurrency 32. Only two runs per configuration were taken, and the host carried a load average of 2.5 to 3.4 from other processes. Conclusions 1, 2 and 5 point the same way in both pairs and in the earlier section; the rest should be read as indicative.

### How to reproduce this section

```bash
# from the worktree root; release binary as above
export PYTHON_DOTENV_DISABLED=1 HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 NO_PROXY=127.0.0.1,localhost
unset OPENAI_API_KEY DATABASE_URL ALLOW_PUBLIC_INGEST
export SESSION_SECRET=<one fixed test value, the same for uvicorn and the gateway>
APP_MODE=demo ../../../.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8530 &
# per run n in 1 2: direct, then the gateway fresh with the cache off, then fresh with the cache on
../../../.venv/bin/python scripts/http_latency.py measure --base-url http://127.0.0.1:8530 --label direct-$n --out docs/rust/logs/g2-latency-direct-$n.json
for cache in off on; do
  APP_MODE=demo GATEWAY_LISTEN=127.0.0.1:8540 GATEWAY_UPSTREAM=http://127.0.0.1:8530 GATEWAY_SESSIONS=native GATEWAY_LIMITS=log GATEWAY_CACHE=$cache \
    rust/target-gateway/release/fa-gateway > gateway-$cache-$n.log &
  ../../../.venv/bin/python scripts/http_latency.py measure --base-url http://127.0.0.1:8540 --label native-cache$cache-$n --out docs/rust/logs/g2-latency-native-cache$cache-$n.json
  kill %2   # SIGTERM; the "stopped" line reports cache_hits, cache_misses and limits_exceeded
done
```
