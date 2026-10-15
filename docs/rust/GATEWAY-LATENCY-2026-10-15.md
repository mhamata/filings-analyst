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
