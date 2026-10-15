# Phase 2 spec: `fa-gateway` (Rust edge gateway in front of FastAPI)

Written 2026-10-15 by the Session 1 main loop. Workers start here, then read only the ranges of [the gateway inventory](gateway-inventory.md) their slice names. Session brief: [SESSION-1-BRIEF.md](../handoffs/SESSION-1-BRIEF.md).

**Client outcome.** Quotes, filings, events and streaming answers arrive fast and dependably. The gateway absorbs abuse and repeated reads at the edge, never changes what an answer says, and can be removed by routing straight to FastAPI again.

## Decisions (made by the main loop; do not reopen)

1. **Topology: Option B.** A separate `gateway` Fly process group in the same app and image, in front of the volume-bound `app` group. It is the only layout that permits blue-green for the new component, and the `app` group stays `rolling`. **Deploying is gated**: prepare config and runbook only.
2. **Sessions: the gateway verifies and mints `fa_session` byte-compatibly with `api/session.py`.** Token: `<32 lowercase hex id>.<first 32 hex chars of HMAC-SHA256(SESSION_SECRET utf-8, id utf-8)>`, constant-time comparison, same cookie attributes (name, `Max-Age` 30 days, path, `HttpOnly`, `SameSite`, `Secure` computed the same way). It mints on first contact for every path and injects the cookie upstream so FastAPI never mints a second one; at most one `Set-Cookie`. If `SESSION_SECRET` is unset, it passes cookies through opaquely. Proven by golden vectors and by a Python test that verifies gateway-minted tokens with `api.session.parse_token`.
3. **Quota, write limiter, key limiters and ingest slots stay in Python.** The gateway adds edge limits only: per-IP and per-session token buckets on `POST /api/answers`, `POST /api/companies/{ticker}/ingest`, `/keys/validate`, rating and console writes, plus a cap on sessions minted per IP. **Default `GATEWAY_LIMITS=log`** (log what would be limited); `enforce` returns 429 with the existing error envelope and `Retry-After`. Client IP comes from `Fly-Client-IP` only when `GATEWAY_TRUST_FLY_HEADERS=1`, else the socket address. IPv6 is bucketed by /64.
4. **Quotes, filings and events: proxy plus an edge cache**, single-flight on misses, keyed on method, path, query, runtime mode and `Accept-Encoding`; TTLs never above Python's (quotes 120 s, filings feed 60 s, per-company filings 120 s, calendars per the inventory); no stale serving past the TTL; never store a response with `Set-Cookie`, never cache non-GET, non-200, or any request carrying `X-OpenAI-Key`; ETag/304 pass through. No second Yahoo client.
5. **SSE passthrough** for `/api/answers` and `/ingest` obeys all 16 invariants in inventory section 5: headers flushed immediately, no buffering, compression, retry, synthesized or swallowed frames, or total timeout; connect timeout 5 s; idle read timeout 60 s; the upstream keeps working after a client disconnect.
6. **Everything else is proxied unchanged**, including static files (native static serving is optional and last). No DB access, no OpenAI call, no presentation text in the gateway. `docs/CONTRACT-answers-v1.md` stays byte-identical: sha256 `cde8006b31657dabb1bf0356fef985bf5c80f82a305db82885b1fda09382b263`.
7. **Edge behaviour:** `GET /api/health/live` answered natively; `X-Request-Id` added if absent and forwarded; structured access log without headers or bodies, with `sk-` redaction ported from Python; 64 KB request body cap (same status as Python); `Host` preserved, `X-Forwarded-Proto`/`-Host`/`-For` set; hop-by-hop headers dropped; no retry of any non-GET, at most one GET retry on connect failure only; graceful drain at least as long as upstream's 95 s.
8. **Per-route escape hatch:** each native behaviour (sessions, limits, each cache) has an env switch that falls back to pure proxying.

## Configuration (env)

`GATEWAY_LISTEN` (default `0.0.0.0:8080`), `GATEWAY_UPSTREAM` (default `http://127.0.0.1:8530`), `SESSION_SECRET`, `SESSION_COOKIE_SECURE`, `GATEWAY_SESSIONS=native|passthrough`, `GATEWAY_LIMITS=off|log|enforce`, `GATEWAY_CACHE=on|off`, `GATEWAY_TRUST_FLY_HEADERS=0|1`, `GATEWAY_DRAIN_SECONDS` (default 100).

## Tests and evidence

- Rust: unit tests per module; integration tests against an in-process fake upstream (axum) that covers the SSE invariants (15 s keepalive spacing using tokio time control, slow frames, mid-stream client disconnect with the upstream still completing, upstream reset without a synthesized terminal frame, non-JSON pre-stream errors).
- **Contract tests against a base URL**: add a `--base-url` / `FA_API_BASE_URL` mode that runs the HTTP-only demo-mode API tests (inventory section 8) as a black box, once against uvicorn directly and once through the gateway. Same pass count both ways.
- **Latency**: `scripts/http_latency.py` (httpx, already in the venv) per inventory section 9.4, recording p50/p95/p99 and error rate for GETs at concurrency 1/8/32, and for SSE the time to headers, to first `status` frame and to `done`, plus inter-frame gaps. Same host, same demo upstream (`APP_MODE=demo`), before (direct) and after (gateway). Results in `docs/rust/GATEWAY-LATENCY-<date>.md` with host, commits, versions and cache state. Claims are only relative and only for that host.
- Deploy preparation (gated, unapplied): Dockerfile stage building `fa-gateway` with `--release`, a `fly.toml` change adding the `gateway` process group and moving `[http_service]` to it, `app` listening on `::` for the private network, a blue-green runbook with smoke checks and a rollback to image `filings-analyst:community-pass-20260911-465fa7b` (release v68). Written to `docs/rust/GATEWAY-DEPLOY-RUNBOOK.md`; the exact request goes to `docs/handoffs/PENDING-APPROVALS.md`.

## Commands

`cd rust && PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=target-gateway cargo test -p fa-gateway` (own target dir so it does not block the `fa-core` worker). Demo upstream: `APP_MODE=demo ../../../.venv/bin/python -m uvicorn api.main:app --port 8530` from the worktree root (run in the background, stop it when done).
