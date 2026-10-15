# G1: gateway core (edge, SSE passthrough, contract mode, latency)

Worker report, 2026-10-15. This slice covers spec decisions 5, 6 and 7 and the escape hatch (decision 8) of [the Phase 2 spec](../PHASE2-SPEC.md). Status: **implemented and verified locally; not deployed and not committed.** Base `HEAD` is `ffc94a3` (it was `c7463f6` when work started; other workers committed in between).

**Client outcome.** Every request now reaches FastAPI through a Rust edge, `fa-gateway`. The edge adds a request id, writes a redacted JSON access log, enforces the 64 KB body cap and passes SSE streams through as they arrive. It changes no response body or status, and the answer-stream contract is untouched: `docs/CONTRACT-answers-v1.md` still hashes to `cde8006b…b263`. The evidence is below:

| Evidence | Result |
|---|---|
| Rust tests | 92 pass (39 unit, 53 integration), clippy clean |
| Coverage of the 16 SSE invariants | One or more tests per invariant |
| Contract tests by base URL | The same 138 cases pass in process, against uvicorn and through the gateway |
| Existing `tests/api` suite | 3,257 pass with the new conftest |
| Latency at concurrency 1 | About +0.08 ms per read |

## 1. Architecture

### Modules (`rust/fa-gateway/src`)

| Module | Responsibility |
|---|---|
| `main.rs` | Reads the configuration from the environment, sends JSON logs to stdout, installs the redacting panic hook, and drains on SIGTERM or SIGINT |
| `config.rs` | Parses every spec variable once and exits on an invalid value, naming the variable. `Config::effective()` reports what this build actually does with each switch. Holds the timeouts and the cap as constants: connect 5 s, idle 60 s, pool idle 4 s, body 65,536 B, drain 100 s |
| `server.rs` | Runs the accept loop on hyper-util `auto` (HTTP/1.1, plus h2c with prior knowledge). Sets `TCP_NODELAY`, a 30 s header-read timeout and per-connection peer `ConnectInfo`. Drains with `GracefulShutdown` and a `JoinSet`, closing whatever is still open at the deadline. `Gateway::connection()` serves in-memory pipes for tests |
| `app.rs` | Holds the layer stack and the explicit dispatch: native liveness, otherwise proxy |
| `request_id.rs` | `X-Request-Id`: keeps a well-formed caller id (`[A-Za-z0-9._:-]{1,128}`), otherwise generates 32 hex characters. Forwards the id upstream and echoes it on the response |
| `access_log.rs` | Writes one JSON line per request when the body ends: `method`, `path` (redacted, no query), `status`, `ttfb_ms`, `duration_ms`, `bytes`, `request_id` and `outcome` (`complete`, `client_closed`, `upstream_idle_timeout` or `upstream_error`) |
| `logging.rs` | Ports `api/redaction.py`: the same pattern and replacement. Every formatted line passes through `RedactingWriter`, and the panic hook redacts too |
| `body_cap.rs` | 413 for a declared length over the cap, before contacting the app. A streamed body is counted and aborted once it passes 65,536 B. Exactly 65,536 B passes, as in Python |
| `forwarding.rs` | Strips hop-by-hop headers in both directions, preserves `Host` (or uses the h2 `:authority`), appends the peer to `X-Forwarded-For`, and sets `X-Forwarded-Proto` and `X-Forwarded-Host` only when they are absent |
| `upstream.rs` | Pooled hyper-util client with the retry rule `may_retry`, `IdleTimeoutBody`, connect counters (`UpstreamStats`), and the TCP or in-memory connector |
| `proxy.rs` | Forwards one request with no body reads or rewrites, then maps upstream failures to envelopes |
| `errors.rs` | Builds the gateway's own responses and marks each with a `GatewayError` extension |
| `health.rs` | Native `GET /api/health/live`, byte-identical to FastAPI's `{"status":"ok"}` |

### Layer stack and the seams for the next slices

`app::router` is the only place layers are added. On the way in, a request meets them in this order:

1. `request_id::assign`
2. `access_log::record`
3. **Slot, slice 2 (sessions):** verify or mint `fa_session`, and add `Set-Cookie` to every response, including the 413 and native liveness. This replaces the passthrough check in `health::live`.
4. **Slot, slice 2 (edge limits):** per-IP and per-session buckets. The peer address is already in `ConnectInfo<SocketAddr>` for the `GATEWAY_TRUST_FLY_HEADERS` rule.
5. `body_cap::enforce`
6. **Slot, slice 3 (edge cache).** It sits inside sessions, so a stored response can never hold the gateway's `Set-Cookie`. `GatewayError` lets it refuse to store gateway-made failures.
7. `dispatch`: native liveness, otherwise `proxy::forward`.

The slots are marked in `app.rs`. The escape hatch is `Config::effective()`: each native feature gates itself on it, and its fallback is pure proxying. The switches are parsed and validated now:

- `GATEWAY_SESSIONS=native|passthrough`
- `GATEWAY_LIMITS=off|log|enforce`
- `GATEWAY_CACHE=on|off`
- `GATEWAY_TRUST_FLY_HEADERS=0|1`
- `GATEWAY_NATIVE_HEALTH=on|off`, which is new (see 6.6)

In this build the effective sessions mode is passthrough and limits and caches are off. The startup log line shows requested and effective modes side by side, and never the secret: `Secret` redacts itself in `Debug`.

### Dependencies

**No crate was added.** I enabled features on two pinned crates:

- hyper: `server`, `http2`
- hyper-util: `server`, `server-auto`, `server-graceful`, `service`, `http2`

`Cargo.lock` is byte-identical to before (checked with `diff`). Nothing under `rust/fa-core`, `rust/Cargo.toml`, `fa/`, `eval/`, `Dockerfile` or `fly.toml` was touched.

## 2. Tests

Log: `docs/rust/logs/g1-cargo-test.log`. Command: `cargo test -p fa-gateway` with `CARGO_TARGET_DIR=target-gateway`. The log was built without debug info because the disk was full (section 7).

| Binary | Tests | Covers |
|---|---|---|
| unit (`src/`) | 39 | Config parsing and defaults, the redaction port (synthetic key, Python's minimum length, no word boundary, the writer), request-id format, hop-by-hop and forwarded-header rules, the retry rule, the upstream URI, cookie detection, `Content-Length` parsing |
| `tests/sse_invariants.rs` | 23 | The 16 invariants (table below) |
| `tests/proxy_edge.rs` | 22 | Request ids; Host and `X-Forwarded-*`; Fly's `X-Forwarded-Proto: https` kept; path and query bytes; 307 untouched; multiple `Set-Cookie`; body cap (declared over, exactly 64 KiB, streamed over, streamed at the cap); GET retried once and at most once; no retry after the connection opened; a stopped app gives a 503 envelope with `Retry-After`; native liveness (with a cookie, on first contact, with the app down, other methods, the switch off); HTTP/2 client |
| `tests/access_log.rs` | 5 | Exact field set and no query string; a synthetic key in the header, cookie, path, query, body and error path never reaches a log line; `client_closed` outcome; a gateway 413 logged without its body; upstream 503 logged as sent |
| `tests/drain.rs` | 3 | An in-flight stream finishes while new connections are refused; streams past the drain window are cut and the gateway exits; an idle gateway stops at once |

The test bed (`tests/common/mod.rs`) is a fake app built on axum. It plays scripted SSE (frames, pauses, resets), records requests and can close or refuse connections. Tests that depend on timing run on tokio's paused clock over in-memory pipes (`MemoryConnector` and `Gateway::connection`), so virtual time is exact. Paused time with real sockets is unreliable, because tokio advances the clock while I/O is still in flight. All other tests use real loopback TCP.

**The tests are stable and can fail.** Three consecutive full runs were green. As a mutation check, I made the proxy buffer the whole upstream body. That failed 8 SSE tests (both header-flush tests, keepalive spacing, the idle cut, reset, disconnect, lock-step and cut-after-answer) and hung the rest; the file was then restored.

### The 16 SSE invariants (inventory section 5)

| # | Invariant | Test(s) | What the proxy can and cannot show |
|---|---|---|---|
| 1 | POST with a JSON body ≤ 64 KB and `Accept: text/event-stream` | `inv01_…`, plus the four body-cap tests | Method, body bytes and headers reach the app unchanged |
| 2 | Pre-stream errors keep status and body | `inv02_…` (403, 409 ×2, 413, 422, 404, 429, 503, and a non-JSON 500) | Status, body, `Content-Type` and `Retry-After` are intact |
| 3 | App stream headers | `inv03_…` | `Content-Type`, `Cache-Control` and `X-Accel-Buffering` exact. `Connection` and `Keep-Alive` are not re-sent (hop-by-hop, see 6.2) |
| 4 | Headers flushed before the first frame | `inv04_…` on the paused clock (head at t=0, first frame at exactly 30 s) and over real TCP (head in under 400 ms while the frame waits 800 ms) | Fully shown |
| 5 | UTF-8 never re-encoded | `inv05_…`: chunks split inside a 4-byte emoji and a 2-byte `é` | Byte-identical |
| 6 | Event names and order | `inv06_…` | The app produces the order; the proxy can only keep it, so the test proves the whole live sequence is byte-identical |
| 7 | Exactly one terminal frame; none made up, none swallowed | `inv07_…` (reset after `status`: the client sees exactly the bytes sent, then an error, with no `done` or `error`), `inv07_…` (a complete stream ends cleanly after its single terminal frame) | Fully shown |
| 8 | Keepalive every 15 s | `inv08_…`: 6 keepalives arrive at exactly 15, 30 … 90 s of virtual time; the 90 s stream outlives the 60 s idle limit because each keepalive resets it | The app generates keepalives; spacing and reset are shown |
| 9 | A client disconnect stops the response, not the work | `inv09_…`: the client leaves after the first frame. The app's response body is dropped (the gateway closed the upstream stream), the detached work still completes, and there is 1 upstream request and 0 retries | The gateway cannot see whether Python's own worker survives. That remains covered in process by `test_a_client_disconnect_does_not_stop_the_pipeline` |
| 10 | Never re-send answers or ingest | `inv10_…` (the connection breaks after the request was sent: 502, exactly 1 connection), `inv10_…` (ingest connect refused: 503, 1 attempt, 0 retries) | Fully shown |
| 11 | No total timeout; idle timeout above 15 s | `inv11_…`: frames 59 s apart for 590 s complete; 60 s of silence cuts the stream at exactly 60 s with no made-up frame; no headers for 60 s gives a 504 at 60 s | Fully shown |
| 12 | No buffering, compression or size cap | `inv12_…`: lock-step (frame n+1 is produced only after frame n reached the client, including 13-byte keepalives); gzip neither added nor removed; a 5 MB body passes with its `Content-Length` | Fully shown |
| 13 | Hop-by-hop headers dropped | `inv13_…`: raw request with `Connection`-listed, `Keep-Alive`, `Proxy-*`, `TE` and `Trailer`; response with `Connection`-listed, `Keep-Alive` and `Proxy-Authenticate` | Fully shown, plus an h2 client test. `Upgrade` is checked by unit test only |
| 14 | Key header and cookie unchanged, never logged | `inv14_…` and `access_log::a_synthetic_key_never_reaches_any_log_line` | Fully shown |
| 15 | Long streams must not queue short requests | `inv15_…`: 12 open streams, then 20 GETs finish in under 2 s, then the streams finish | The pool has no connection maximum. The 8, 12 and 2 ceilings belong to the app |
| 16 | `answer` and `done` intact and in order on a cut stream | `inv16_…`: a cut after a 10 KB `answer` frame keeps that frame byte-whole and adds no `done` | How the client renders this is the SPA's behaviour; the proxy side is shown |

**Not tested here, and why:**

- Fly's own proxy in front of the gateway, and the private-network hop. These need a gated deploy.
- SSE over an HTTP/2 downstream. h2 is tested for a GET only; Fly speaks HTTP/1.1 to apps by default (external, unverified).
- Python's detached worker surviving a disconnect. That is app behaviour, already tested in process.

## 3. Contract tests by base URL

- **Mode switch.** `tests/api/conftest.py` gains `FA_API_BASE_URL` (or `--base-url` when `tests/api` is on the command line) and `FA_API_CONTRACT_ONLY=1`. When either is set:
  - only the tests listed in `tests/api/contract_base_url.txt` are selected;
  - a stale entry is a usage error;
  - `TestClient` becomes a `RemoteClient` (`httpx.Client`, same call surface), both in `demo_client` and in the module fixtures that build the full demo app.
- **Nothing else changes.** No test body or assertion was edited, and with no variable set the suite is unchanged: 3,257 passed.
- **Runner.** `scripts/run_api_contract.py {inprocess|direct|gateway|all}` starts and stops uvicorn (`APP_MODE=demo`, 127.0.0.1:8530) and the release gateway (127.0.0.1:8540). Every mode runs with `PYTHON_DOTENV_DISABLED=1` and without a key or database URL. (Without that flag, `fa/config.py`'s `load_dotenv()` walks up to the main checkout's `.env`, which holds `DATABASE_URL` and `OPENAI_API_KEY`.) Proxies point at a closed port.

| Mode | Result | Log |
|---|---|---|
| (a) in process | **138 passed**, 365 deselected | `docs/rust/logs/g1-contract-inprocess.log` |
| (b) uvicorn direct | **138 passed**, 365 deselected | `docs/rust/logs/g1-contract-direct.log` |
| (c) through the gateway | **138 passed**, 365 deselected (the gateway logged 260 requests and drained on SIGTERM) | `docs/rust/logs/g1-contract-gateway.log` |

**How the list was chosen.** It holds 84 test functions from 20 files, which expand to 138 cases. The rule, written in the list's header, comes from a static scan. A test qualifies when:

- its only client is the full app in demo mode: `demo_client`, or one of six module fixtures that build `create_app()` or `api.main.app` with only `APP_MODE=demo` set;
- it takes no other fixture apart from parametrize arguments;
- it neither patches nor reads process state.

The inventory's estimate of about 175 was an upper bound. It also counted tests on mini-apps: a single router, a monkeypatched `runtime_status`, and no error handlers or session middleware. Those are not the real server, so they are excluded. Every scanned candidate passed in all three modes, so none had to be removed.

## 4. Latency

Full write-up: [GATEWAY-LATENCY-2026-10-15.md](../GATEWAY-LATENCY-2026-10-15.md). Raw data: `docs/rust/logs/g1-latency-*.json`.

The measurements were taken on an Apple M4 over loopback, with demo uvicorn and the release gateway, in the order direct, gateway, direct-2, gateway-2:

| Scenario | direct p50 / p95 (ms) | gateway p50 / p95 (ms) | Change |
|---|---|---|---|
| GET mix, concurrency 1 | 0.77 / 1.28 (0.76 / 1.28) | 0.85 / 1.36 (0.84 / 1.36) | About +0.08 ms (+10%), the same in both pairs |
| GET mix, concurrency 8 | 3.18 / 7.19 (3.12 / 7.78) | 3.26 / 12.10 (3.16 / 9.66) | p50 under +0.1 ms; p95 +1.9 to +4.9 ms (noisy) |
| GET mix, concurrency 32 | 27.8 / 106.5 (31.8 / 148.3) | 36.1 / 175.3 (18.7 / 90.8) | Inconclusive: Python is saturated, and the run-to-run spread exceeds any gateway effect |
| financials, 2.1 MB identity | 1.74 / 1.80 | 2.10 / 2.24 | +0.36 ms (one extra copy) |
| financials, gzip 119 KB | 9.40 / 10.11 | 9.53 / 10.41 | +0.1 to +0.3 ms |
| answer stream: headers / first `status` / `done` (p50) | 1.28 / 1.34 / 1.40 | 1.39 / 1.45 / 1.49 | About +0.1 ms; frame gaps unchanged |

There were no errors in any run.

## 5. How to run

```bash
# Rust tests (own target dir; on this nearly full disk add CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_DEBUG=0)
cd rust && PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=target-gateway cargo test -p fa-gateway
PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=target-gateway cargo clippy -p fa-gateway --all-targets
PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=target-gateway cargo build --release -p fa-gateway
# Contract tests, all three modes (from the worktree root)
../../../.venv/bin/python scripts/run_api_contract.py all --log-dir docs/rust/logs
# Latency: see the reproduce block in GATEWAY-LATENCY-2026-10-15.md
```

## 6. Behaviour choices the main loop should know about

1. **`X-Request-Id` is echoed on every response.** This is the one additive response header, so a visitor or support can quote the id. Bodies and statuses are unchanged. Removing the echo is a one-line change in `request_id::assign` if "no response change" must be literal.
2. **`Connection` and `Keep-Alive` from the app are not re-sent.** They are hop-by-hop, which is RFC behaviour and required by invariant 13. HTTP/1.1 stays persistent by default, so clients see no behavioural change.
3. **Native liveness in passthrough-session mode.** The SPA's first request is `GET /api/health/live`, and Python mints `fa_session` on first contact. Answering a cookie-less liveness natively would let the SPA's parallel first requests each mint a session. So, until the gateway mints sessions:
   - a cookie-less liveness is proxied, and answered natively only if the app is unreachable, which keeps the platform check green during an app restart;
   - a request that already carries a session cookie is answered natively.

   The sessions slice should remove this branch.
4. **A gateway-made 413 has no `Set-Cookie` in passthrough mode.** Python adds one for a first-contact visitor. The sessions layer sits outside the body cap, so native sessions fix this. The SPA reads only `statusText` for non-JSON errors.
5. **New upstream-failure responses**, all in the app's envelope:
   - 503 `unavailable` (`service: "gateway"`, `Retry-After: 5`) when the app cannot be reached;
   - 504 `upstream_timeout` when no headers arrive within 60 s;
   - 502 `bad_gateway` when the connection breaks before headers.

   The 60 s header wait means a non-streaming route that takes over 60 s to start answering now gets a 504; through Fly it would probably hit Fly's own idle limit anyway (external, unverified). Live-mode cold calendar and document routes should be timed before deploy.
6. **New switch `GATEWAY_NATIVE_HEALTH=on|off`** (default on). It is the escape hatch for the one native route in this slice and is not in the spec's variable list.
7. **The pooled-connection race is handled without retrying.** hyper's automatic "retry a request cancelled on a reused connection" is off, so the only retry is the explicit GET rule. Pooled connections are dropped after 4 s idle, below uvicorn's 5 s keep-alive. In the rare race, a POST gets a 502 rather than a silent resend.
8. **uvicorn's proxy-header trust.** uvicorn trusts `X-Forwarded-*` only from 127.0.0.1 (`FORWARDED_ALLOW_IPS`). Behind the gateway on one machine it will apply them; across 6PN (Option B) it will not unless configured. Today's behaviour is unaffected because `session.py` reads `X-Forwarded-Proto` directly. This belongs in the deploy runbook.
9. **Drain.** The default is 100 s, against uvicorn's 95 s and Fly's `kill_timeout = 120`. A value under 95 s logs a warning at startup.

## 7. Incidents and open items

- ⚠️ **The disk is full.** The data volume was at 100%, with 139 to 834 MB free during the session, and builds failed with `ENOSPC` twice. To continue, I deleted only my own regenerable build caches: `rust/target-gateway/debug` (twice) and a partial `rust/target-gateway/release`. I then built with `CARGO_INCREMENTAL=0`, and with no debug info for tests. Other workers sharing this volume (`rust/target` for fa-core) may hit the same error. **The user should free disk space.** `rust/target-gateway` now holds only the release build (about 230 MB). It can be deleted if space is needed (`rm -rf rust/target-gateway`), at the cost of a rebuild for the next slice.
- **The coordinator's later disk rules were met.**

  | Rule | Status |
  |---|---|
  | Release build only with at least 400 MB free | Ran with 641 MB free |
  | No debug artifacts left in `target-gateway` | None remain |
  | Free space never below 300 MB | 711 MB at the end; no further build is pending |
  | Docker not used | Not used |

- `git status` shows `rust/Cargo.toml` as modified (`fa-gateway` added to the workspace members). That edit predates this worker: the file already listed both members when I first read it, and I did not change it.
- I did not write a separate end-to-end test that launches the release binary under `cargo test`. The binary's configuration, startup line, request handling and SIGTERM drain were exercised by the gateway contract run and the latency run (startup and "stopped, outcome Drained" lines are in `g1-contract-gateway.log`).
- Gated and not done: any deploy, Fly-side latency, the Dockerfile stage and the `fly.toml` process group (owned by other workers).

## 8. Files

- **Added:**
  - `rust/fa-gateway/src/{lib,config,logging,request_id,access_log,body_cap,forwarding,upstream,proxy,health,errors,app,server}.rs`
  - `rust/fa-gateway/tests/{common/mod.rs,sse_invariants.rs,proxy_edge.rs,access_log.rs,drain.rs}`
  - `tests/api/contract_base_url.txt`
  - `scripts/run_api_contract.py` and `scripts/http_latency.py`
  - `docs/rust/GATEWAY-LATENCY-2026-10-15.md`
  - `docs/rust/logs/g1-cargo-test.log`, `docs/rust/logs/g1-contract-{inprocess,direct,gateway}.log` and `docs/rust/logs/g1-latency-{direct,gateway,direct-2,gateway-2}.json`
  - this report
- **Changed:**
  - `rust/fa-gateway/src/main.rs`, which was an empty stub
  - `rust/fa-gateway/Cargo.toml`, features only
  - `tests/api/conftest.py`: contract mode only; fixtures otherwise unchanged
