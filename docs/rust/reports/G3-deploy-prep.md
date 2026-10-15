# G3 report: gateway deploy preparation (unapplied)

Worker G3, Session 1. Worktree `build-session-1`, branch `build/session-1`. Written 2026-10-14 local time (2026-10-15 UTC).

**Status.** Planned and implemented as files; checked locally; **not built on Fly, not deployed, not committed**. No `fly` command was run (not even a read-only one), and no Docker image was built. The root `Dockerfile`, `fly.toml` and `.dockerignore` are byte-identical to git HEAD; the static check proves it.

**Client outcome served.** When the user approves, the gateway can go live as its own process group in front of the `app` group, which keeps its v68 code and volume. The plan has a smoke check exercised locally, a cookie-continuity proof and a one-command rollback to `filings-analyst:community-pass-20260911-465fa7b` (release v68).

## 1. Files written (all new)

| Path | What it is |
|---|---|
| `deploy/gateway/Dockerfile` | The root Dockerfile verbatim between markers (only edit: `AS runtime` on the Python stage), plus `gateway-build` (`rust:1.99.0-slim-bookworm`, `cargo build --release --locked -p fa-gateway`), plus `final = FROM ${APP_BASE}` with one `COPY` of the binary. `ARG APP_BASE=runtime` builds the Python app from the checkout exactly as production does; `--build-arg APP_BASE=<v68 image>` reuses v68's layers byte for byte |
| `deploy/gateway/Dockerfile.dockerignore` | The root `.dockerignore` verbatim, plus `rust/target/`, `rust/target-*/`, `rust/*/target/`, `.claude/` |
| `deploy/gateway/fly.toml` | Proposed final config |
| `deploy/gateway/fly.transition.toml` | Same, with `[http_service]` on both `app` and `gateway`, so public traffic always has a healthy target during the move and the rollback |
| `deploy/gateway/check_gateway_deploy.py` | Static validation (tomllib parse, allowlisted diff, Dockerfile parity, ignore-list prefix, shutdown-window order, root files unchanged vs HEAD) |
| `deploy/gateway/smoke_gateway.py` | Standard-library smoke checks against any base URL: GET mix, path marker (`x-request-id`), cookie mint and save, cookie continuity with a tampered-cookie control, zero-spend `/api/answers` rejections (403 csrf, 422), optional SSE answer behind `--allow-model-spend`, p50/p95 with `--repeat` |
| `deploy/gateway/rollback-to-v68.sh` | One-command rollback and removal (three ordered fly commands; refuses without `--confirm` or if the root fly.toml changed) |
| `docs/rust/GATEWAY-DEPLOY-RUNBOOK.md` | Preconditions, exact commands, smoke checks, what to watch, rollback, removal, a proposed CI job, and the approval text for `PENDING-APPROVALS.md` |

The deploy files were generated from the production files by a scratch generator with anchored, exactly-once replacements, so every verbatim part is byte-exact. The check script now guards that parity. If the root Dockerfile changes, the check fails until the block between the markers is updated.

## 2. Design choices and why

| Choice | Reason |
|---|---|
| App command `--host=` (empty host), not `--host ::` | Local probe (section 3.2): uvicorn 0.52.4 with `--host ::` is IPv6-only, because asyncio sets `IPV6_V6ONLY`. `--host=` serves both families. The private network needs IPv6, while IPv4 serves Fly's checks and `fly ssh` probes |
| Gateway `GATEWAY_LISTEN = "0.0.0.0:8080"` | Fly's proxy reaches machines over IPv4 (production binds `0.0.0.0` today). IPv4-only keeps the gateway off the IPv6 private network, which is the condition for `GATEWAY_TRUST_FLY_HEADERS=1` |
| `GATEWAY_UPSTREAM = "http://app.process.filings-analyst.internal:8080"` | Process-group DNS name (external, verify; probed in runbook step 1 before anything depends on it). The gateway re-resolves it per new connection. Flycast was rejected because a `[[services]]` entry for `app` would also expose it on the app's public IPs (external, verify) |
| `[deploy] strategy = "rolling"` kept; gateway blue-green per invocation | `[deploy]` is app-wide in fly.toml (external, verify); `--process-groups` is evidenced by release 67 (`docs/PRODUCTION.md:156`). If flyctl refuses blue-green because another group mounts a volume (external, verify), the fallback is two gateway machines released `rolling` |
| Transition config and four steps | Each step is additive-then-subtractive, so the public URL always has a healthy target, and each step is reversible by the same script |
| App always deployed with `--image $V68_IMAGE` | This branch carries undeployed Python commits after `465fa7b` (`docs/baseline/PRODUCTION-CUTOVER-CHECK-2026-10-15.md:18`). Building `app` from the branch would ship them |
| Builder uses `CARGO_TARGET_DIR=/cargo-target` and `CARGO_PROFILE_RELEASE_STRIP=debuginfo` | Correct even if a builder ignores the per-Dockerfile ignore list and copies host `rust/target*`; smaller binary that keeps symbol names. `rust/Cargo.toml` is untouched |
| Shutdown order kept at 95 ≤ 100 < 120 s | Gateway drain (100) covers uvicorn's graceful window (95) and ends before `kill_timeout` (120). The 185 s worst case of a stopping app machine is pre-existing and left as decision (c) |
| Gateway VM shared-cpu-1x, 512 MB; check every 15 s, grace 10 s | Rust starts in milliseconds and answers liveness natively. 512 MB is headroom for the future caches until RSS is measured |

## 3. Evidence

### 3.1 Static validation (`python deploy/gateway/check_gateway_deploy.py`, Python 3.14.6)

Result: `all checks passed` (exit 0). tomllib parsed all three TOML files. Production hashes: `Dockerfile` `b72a0369…52643`, `fly.toml` `910930a1…eb12ca`, `.dockerignore` `0f17a53a…e0d692`.

`deploy/gateway/fly.toml` against the root `fly.toml` (the tomllib diff, complete):

| Kind | Key | Production → proposal |
|---|---|---|
| changed | `processes.app` | `--host 0.0.0.0` → `--host=` (rest of the command identical) |
| changed | `http_service.processes` | `["app"]` → `["gateway"]` |
| changed | `http_service.checks[0].interval`, `.grace_period` | `30s`, `30s` → `15s`, `10s` (the check now probes the gateway) |
| added | `processes.gateway` | `/usr/local/bin/fa-gateway` |
| added | `env.GATEWAY_*` (9 keys) | `LISTEN 0.0.0.0:8080`, `UPSTREAM http://app.process.filings-analyst.internal:8080`, `SESSIONS native`, `LIMITS log`, `CACHE on`, `TRUST_FLY_HEADERS 1`, `NATIVE_HEALTH on`, `DRAIN_SECONDS 100`, `LOG info` |
| added | `checks.app_live.*` | HTTP GET `/api/health/live` on 8080, 30 s / 5 s / 30 s grace, `processes = ["app"]` |
| added | `vm[2]` | shared-cpu-1x, 512 MB, `processes = ["gateway"]` |
| removed | none | `kill_timeout`, `[deploy]`, `[[mounts]]`, every existing `[env]` value and the app/watcher VMs are unchanged |

`fly.transition.toml` has the same diff, except `http_service.processes = ["app", "gateway"]`, production's check timings, and no `[checks]`.

### 3.2 uvicorn bind probe (local, macOS, uvicorn 0.52.4 and click 8.5.0, the same versions `requirements.lock` pins for the image)

| Command form | IPv4 `127.0.0.1` | IPv6 `::1` |
|---|---|---|
| `--host 0.0.0.0` (today) | 200 | refused |
| `--host ::` | refused | 200 |
| `--host=` (proposed) | 200 | 200 |

The asyncio source confirms that `create_server` sets `IPV6_V6ONLY=True` on IPv6 sockets, independent of the OS sysctl. The local Python is 3.14 and the image's is 3.12.10; that code path is long-standing (external, verify on 3.12).

### 3.3 Release build of `fa-gateway`

`cargo build --release --locked --offline -p fa-gateway --bin fa-gateway` with `CARGO_PROFILE_RELEASE_STRIP=debuginfo`, rustc 1.99.0, in a scratch target directory. Result: finished in 20.37 s on this Mac. The binary is 4,868,624 bytes (arm64 Mach-O), 1,852,092 bytes gzip. During the slice another worker added `fa-core-py` (pyo3) to the workspace; the locked rebuild still resolved, and `fa-gateway` does not depend on pyo3. The linux/amd64 size is to be read from the first real build.

### 3.4 Local rehearsal of the proposal

Setup: the demo app ran with the proposed app command (port 18691). The gateway binary ran with the proposed `[env]` (only the listen port changed, and the upstream set to `http://[::1]:18691` to mimic the IPv6 private network). A second gateway ran with the proposed `.internal` upstream unchanged.

| Check | Result |
|---|---|
| App reachable on IPv6 and IPv4 with `--host=` | both true |
| Gateway on `0.0.0.0` reachable on `::1` | false (IPv4-only, as intended) |
| Smoke, direct path (`--expect direct --save-cookie`) | every required check passed except `GET /` 404: `web/dist` is not built in this worktree, and the result is the same on both paths |
| Smoke, through the gateway, with the directly minted cookie (`--check-cookie --repeat 10`) | cookie accepted with no new `fa_session`; tampered-cookie control re-minted; `x-request-id` on every response; 403 csrf and 422 pass through as JSON; GET p95 1.1 ms over 90 requests (loopback, demo; not a production claim) |
| Startup log | `session_secret_set: true`, `trust_fly_headers: true`, `drain_seconds: 100`; requested `Native/Log/On`, effective `Passthrough/Off/Off` (this build) |
| Unresolvable upstream | `/api/health/live` 200 natively; `/api/runtime` 503 `{"error":{"code":"unavailable",...}}` with `Retry-After: 5` |
| SIGTERM | "shutdown requested; no longer accepting, draining", then `stopped outcome=Drained`, exit 0 |
| Secrets in logs | the session secret appears 0 times; `sk-` appears 0 times |

## 4. Size and time impact

- **Final image:** one added layer, about 4.9 MB (1.9 MB compressed) on top of v68's 154 MB compressed image. Python layers are unchanged, and identical to v68 when `APP_BASE` is the v68 image.
- **Build:** the Rust stage compiled in 20 s on this Mac, and will take longer on a shared builder. Under BuildKit it runs in parallel with the web and Python stages, which are skipped entirely when `APP_BASE` is an image. The layer is reused until `rust/` changes. The toolchain image never enters the final image.
- **Runtime:** one extra machine (shared-cpu-1x, 512 MB; cost external, verify), plus one private-network hop per request. Production p95 before and after comes from runbook step 2, not from here.

## 5. Risks, surprises and open items

1. **External claims to verify before go-live** (all marked in the runbook): per-group strategy and blue-green next to a volume; `.internal` process-group DNS and stopped machines; secrets reaching new groups; `--ignorefile`, `--ha`, `--image-label` and `fly scale count gateway=0`; `fly-force-instance-id`; how a blue-green release stops the old gateway; Fly's edge not adding `x-request-id`; the Rust 1.99 bookworm tag and its digest; Fly-side pull of the v68 image as `APP_BASE`.
2. **Lost auto-failover:** once `app` leaves `[http_service]`, Fly's proxy will not auto-start the stopped spare app machine (external, verify). The runbook gives the manual start.
3. **A bare `fly deploy` from the repository root after go-live would undo the topology** and ship this branch's Python. The runbook warns about it, and approval decision (d) asks when to promote the config.
4. **The current gateway build implements none of the native modes** (sessions, limits, caches). Going live today means a pure proxy with native liveness. The runbook tells the operator to record the effective modes from the startup log.
5. **Pre-existing, not changed:** the 185 s worst-case app shutdown against `kill_timeout` 120 s; DEPLOY.md and PRODUCTION.md still describe blue-green for the app; the root `.dockerignore` lacks `rust/target*` and `.claude/`, so root builds from the main checkout upload large contexts (harmless to the image, slow to upload).
6. **CI never builds the gateway image.** Runbook section 8 has a proposed job; the main loop owns `ci.yml`.

## 6. Next actions for the main loop

1. Paste the approval block from runbook section 9 into `docs/handoffs/PENDING-APPROVALS.md`.
2. Add the CI job from runbook section 8, or fold it into the existing `image` job.
3. Before any go-live: pin the Rust base digest, rerun the static check, and have the user confirm the effective `REQUIRE_USER_KEY` and approve decisions (a) to (d).
