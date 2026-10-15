# G2: gateway sessions, edge limits and edge caches

Worker report, 2026-10-14. This slice covers decisions 2, 3, 4 and 8 of [the Phase 2 spec](../PHASE2-SPEC.md). It builds on [G1](G1-gateway-core.md). Status: **implemented and verified locally; not deployed, not committed.** Base `HEAD` is `43b8238`.

**Client outcome.**

- A visitor keeps one stable `fa_session`, whether the gateway or FastAPI sees them first.
- Bursts on the write routes are seen at the edge, and stopped when enforcement is on, without touching Python's quota.
- Repeated quote, filings and calendar reads are answered from a short edge cache. The cache never shares one visitor's cookie with another and never serves an entry past its TTL.

| Evidence | Result | Log |
|---|---|---|
| Rust tests | **182 pass** (83 unit, 99 integration); clippy clean with `-D warnings` | `docs/rust/logs/g2-cargo-test.log` |
| Mutation check | 9 deliberate bugs (TTL off by one, Set-Cookie stored, no single flight, key header cached, no cookie injection, `Secure` strip, first-cookie-wins, log mode refusing, enforce minting), **each caught**, then restored | (run in session; summarised here) |
| Golden vectors, both ways | 8 tokens, 20 cookie values, 17 `Cookie` header sets, 17 `Secure` cases, 4 exact `Set-Cookie` values; Python regenerates and compares, Rust asserts | `tests/fixtures/gateway_session_vectors.json` |
| Python interop with the debug binary | 10 new tests pass (3 vector, 7 live interop), plus `test_session.py` (12) | `docs/rust/logs/g2-pytest-vectors.log` |
| Contract cases through the gateway, **sessions native, cache on, limits log** | **138 passed**, 365 deselected. The gateway's startup line shows `sessions_effective: Native`, `cache_effective: On`, `app_mode: demo`. At exit: 20 cache hits, 12 misses, no secret-mismatch event, `sessions_native_at_exit: true` | `docs/rust/logs/g2-contract-gateway.log` |
| Whole `tests/api` suite | 3,267 pass (G1's 3,257 plus the 10 new) | (scratch; not kept) |
| `docs/CONTRACT-answers-v1.md` | sha256 still `cde8006b…b263` | |

## 1. Sessions (decision 2): `src/session.rs`

**What it does.** For each request the layer:

1. reads `fa_session` exactly as Starlette 1.6 reads it;
2. verifies the token as `api.session.parse_token` does, or mints a new id (`getrandom`, 16 bytes, lowercase hex);
3. rewrites the request so the app receives **one** `Cookie` header that holds every other cookie in order plus `fa_session=<verified token>`. Python therefore always finds a valid session and never mints a second one;
4. adds one `Set-Cookie` to the response when it minted.

That includes every path and every gateway-made answer: the 413, the 429, the 502/503/504 envelopes and native liveness. **G1's cookie-less 413 is fixed.** Cookies the app sets for other names pass through beside the session cookie.

**Byte compatibility, rule by rule.**

| Rule | Python | Gateway |
|---|---|---|
| Token | `<id>.<hmac_sha256(SESSION_SECRET utf-8, id)[:32]>` | Same. The vectors use a non-ASCII secret to prove the key is the UTF-8 bytes |
| Verify | 32 lowercase hex id, then `hmac.compare_digest` | Same, with `subtle::ConstantTimeEq`; different lengths compare unequal |
| Which cookie | All `Cookie` headers in order; split on `;`; `str.strip()` on latin-1; `_unquote` (octal escapes); last `fa_session` wins | Same, on raw bytes. Vectors cover duplicates, multiple headers, quoting, NBSP and empty values |
| `Set-Cookie` | `fa_session=<t>; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax[; Secure]` | Identical, asserted against Starlette's own output |
| `Secure` | `scheme == https`, or first `X-Forwarded-Proto` value stripped `== "https"`, or `SESSION_COOKIE_SECURE == "1"` | The last two. The scheme rule cannot add anything behind a plain-http gateway, because uvicorn only derives the scheme from that same header. Case-sensitive, as in Python (`HTTPS` is not secure) |

**The one deliberate difference, which is a Python bug.** A cookie whose signature holds a non-ASCII byte makes `hmac.compare_digest` raise `TypeError`. The app then answers **500**, which I checked with `TestClient`. The gateway rejects the cookie and mints a fresh session, so behind the gateway the app never sees it. The vectors record the case as `python_error`. The fix belongs in `api/session.py`, which is outside this slice.

**Escape hatch.**

- With `SESSION_SECRET` unset or `GATEWAY_SESSIONS=passthrough`, cookies pass through opaquely and Python mints them.
- In that mode G1's liveness rule stays: a cookie-less `/api/health/live` goes to Python so Python can mint. With native sessions, liveness is always answered natively, with the cookie.
- If `GATEWAY_SESSIONS=native` is set without a secret, it falls back to passthrough with a startup warning. Python's fallback secret is random per process, so nothing else can verify its cookies.

**Safety latch for mismatched secrets.** The app may set `fa_session` even though the gateway sent it a verified token. That only happens when the two hold different `SESSION_SECRET` values, and left alone it would give every request a new Python session and void the question quota. When it happens, the gateway:

- passes the app's cookie through;
- logs one error;
- falls back to passthrough for the rest of the process.

It is tested.

**Logs.** Logs never contain a token, an id or the secret. A trace-level capture is tested, and so is the binary's real log (Python test). `Session` and `SessionState` redact themselves in `Debug`.

## 2. Edge limits (decision 3): `src/limits.rs`, `src/client_ip.rs`

**Buckets.** Each rule is a token bucket of `count` tokens refilled continuously over `per`:

- buckets apply per client address, with IPv6 grouped by /64 and IPv4-mapped addresses treated as IPv4;
- when native sessions verify the session, each write route also has a per-session bucket;
- a request takes tokens from both buckets or from neither, so a refused request costs nothing;
- routes are matched on the **percent-decoded** path as uvicorn routes it, so `POST /api/%61nswers` is counted.

| Rule (POST) | Per session | Per IP | Python's own limit, for comparison |
|---|---|---|---|
| `answers`: `/api/answers` | 20 / 60 s | 60 / 60 s | quota 40 per session; concurrency 8 |
| `ingest`: `/api/companies/{t}/ingest` | 10 / 60 s | 30 / 60 s | write limiter 30/min/session; 2 slots |
| `keys`: `/api/keys/validate` | 10 / 60 s | 30 / 60 s | 5/min/session; 60/min overall |
| `rating`: `/api/answers/{id}/rating`, `/background-rating` (one bucket) | 60 / 60 s | 240 / 60 s | 30/min/session |
| `console`: `/api/console/view` | 60 / 60 s | 240 / 60 s | 30/min/session (soft) |
| `mint`: any request that needs a new session | n/a | 120 / 3600 s | none |

Every per-session default is at least twice Python's own limit, so one honest session never meets the edge before Python.

**Tuning.** Each rule is set with `GATEWAY_LIMIT_<RULE>_<IP|SESSION>=<count>/<seconds>`, plus `GATEWAY_LIMIT_MINT_IP` and `GATEWAY_LIMIT_MAX_KEYS` (default 100,000). Invalid values stop startup and name the variable.

**Modes (`GATEWAY_LIMITS`).**

- **`off`** does nothing: no buckets, no mint cap, no log lines.
- **`log`** (default) keeps identical accounting and changes no response. Writes over a bucket log one `warn` line each (`action: logged`). Reads over the mint cap log a summary at most once a minute with a count. Otherwise the health checker, which mints a session on every check as Python does today, would write a line per check. The first contract run showed that: 19 per-request lines.
- **`enforce`** answers 429 with the app's exact envelope and `Retry-After`:
  - the body is `{"error":{"code":"rate_limited","message":"Too many requests. Wait a minute and try again."}}`, as `api/session.py` sends it;
  - `Retry-After` is the seconds until a token frees, rounded up, at least 1;
  - the app is not contacted.
  
  Over the mint cap, a cookie-less **write** gets 429. A cookie-less **read** is still served, without a cookie: the app is handed an ephemeral valid token, so it does not mint one itself. A shared address therefore never loses read access.

**Client address.**

- `Fly-Client-IP` is used only with `GATEWAY_TRUST_FLY_HEADERS=1` and only when it parses; otherwise the socket peer is used.
- Tests prove a forged header buys nothing when untrusted.
- Without a verified session (passthrough mode), only per-IP buckets apply.

**Bounded memory.**

- Refilled buckets are swept every minute, and at most once a second when the store is full.
- Past `GATEWAY_LIMIT_MAX_KEYS`, new keys go untracked (allowed), with one warning a minute.
- Log lines carry `ip_fp` and `session_fp`: 12-hex HMAC fingerprints under a key that is random per process. Never the address or the id.

**Untouched.** The app's own 429s and the 200 SSE frames (`quota_exceeded`, `service_busy`, `ingest_busy`) pass through unchanged (tested).

## 3. Edge caches (decision 4): `src/cache.rs`

**Routes and TTLs.** No edge TTL exceeds Python's. A higher value is refused at startup, naming the variable and Python's source line. `0` turns that route's cache off, which is the per-route escape hatch.

| Route (GET) | Python TTL behind it (source) | Edge default | Variable |
|---|---|---|---|
| `/api/market/{t}/quote` | 120 s, `api/services/charts.py` `_intraday` `@_cached_history(ttl=120)` via `market.live_quote`; demo quotes are deterministic (`market.demo_quote`) | **30 s** | `GATEWAY_CACHE_TTL_QUOTE` |
| `/api/filings/recent` | 60 s, `api/services/console.py` `recent_filings` `@cached(ttl=60)` | **30 s** | `GATEWAY_CACHE_TTL_FILINGS_FEED` |
| `/api/companies/{t}/filings` | 120 s, `console.py` `filings_for` `@cached(ttl=120)` (over `edgar.py` 1800 s) | **60 s** | `GATEWAY_CACHE_TTL_COMPANY_FILINGS` |
| `/api/calendar`, `/api/calendar/earnings/reported`, `/api/calendar/economic/releases`, `/api/calendar/economic/mentions` | `api/services/calendar_cache.py`: 900 s success, **60 s failure**. The edge cannot tell a degraded calendar from a healthy one, so it uses 60 s | **60 s** | `GATEWAY_CACHE_TTL_CALENDAR`, `_REPORTED_EARNINGS`, `_ECONOMIC_RELEASES`, `_ECONOMIC_MENTIONS` |

`/api/calendar/economic/sources/*` is never cached: it is not in the route list, and its responses carry `private, no-store`.

**Rules.**

- **Only `GET` and only 200 responses are stored.** A response is not stored if it:
  - carries `Set-Cookie`;
  - carries `Content-Range`;
  - has `Cache-Control: no-store`, `private` or `no-cache`;
  - varies on anything but `Accept-Encoding`;
  - was made by the gateway;
  - is over `GATEWAY_CACHE_MAX_ENTRY_BYTES` (default 1 MiB; such bodies are delivered whole).
- **Bypassed requests are neither looked up nor stored:**
  - `X-OpenAI-Key` or `Authorization`;
  - `If-None-Match` and the other conditional or range headers, which go to the app so its 304 passes through;
  - a client `Cache-Control: no-cache|no-store|max-age=0` or `Pragma: no-cache`;
  - a request body;
  - in passthrough mode, a request without an `fa_session` cookie, so Python can mint.
- **Key:** method, raw path and query, `APP_MODE`, and the `Accept-Encoding` bytes. Gzip bodies are stored as sent and never re-encoded.
- **Expiry:** counted from when the response headers arrived. An entry is served while `now < expiry` only: no stale serving, no stale-on-error. A paused-clock test checks 29.999 s (hit) and 30.000 s (fresh read).
- **Single flight:** concurrent misses wait for the first request. If its answer cannot be stored, or its client leaves, each waiter asks the app itself, so nothing un-storable is ever shared. In tests, 10 concurrent requests produce 1 upstream read, and 5 concurrent requests on a slow 503 produce 5 distinct 503s.
- **Bounded:** `GATEWAY_CACHE_MAX_BYTES`, default 32 MiB. Expired entries are evicted first, then the soonest to expire.
- **Mode:** the cache is on only when `APP_MODE` is `demo` or `live`. Under `auto`, the runtime can switch between demo and live underneath the cache, and the SPA rejects a quote whose `is_synthetic` disagrees with the runtime. Production sets `live` (fly.toml).
- **Isolation:** the cache sits inside the session layer, so a stored response can never hold the gateway's cookie. In tests, two new visitors share one stored body, and each gets only their own cookie.
- **Counters** (hits, misses, stores, coalesced, bypasses, not stored, fallbacks) are logged in the gateway's `stopped` line.

## 4. Configuration added

`APP_MODE` (read as Python reads it), `GATEWAY_LIMIT_{ANSWERS,INGEST,KEYS,RATING,CONSOLE}_{IP,SESSION}`, `GATEWAY_LIMIT_MINT_IP`, `GATEWAY_LIMIT_MAX_KEYS`, `GATEWAY_CACHE_TTL_{QUOTE,FILINGS_FEED,COMPANY_FILINGS,CALENDAR,REPORTED_EARNINGS,ECONOMIC_RELEASES,ECONOMIC_MENTIONS}`, `GATEWAY_CACHE_MAX_BYTES` and `GATEWAY_CACHE_MAX_ENTRY_BYTES`.

`Config::effective()` now reports the real modes, and the startup line adds `app_mode`.

## 5. Tests

| Binary | New tests | Covers |
|---|---|---|
| unit (`src/`) | 44 | Token, parse, Starlette cookie reading, unquote, strip, injection, `Secure`, `Set-Cookie`; limit classification (decoded paths, trailing slashes), all-or-nothing buckets, refill and `Retry-After`, /64 mint cap, sweep and bound, fingerprints; cache classification, TTL ceiling, bypass rules, storability, key parts, eviction, expiry edge; client IP trust; path decoding; the new config parsing |
| `tests/session_vectors.rs` | 7 | Every golden vector |
| `tests/sessions.rs` | 12 | First contact, returning visitor, tampering, duplicate cookies, `Secure` (header and setting), 413, liveness and 503 with the cookie, other cookies kept, secret-mismatch latch, both passthrough paths, no secrets in logs |
| `tests/edge_limits.rs` | 10 | Log mode (responses unchanged, one line, no address), enforce (exact envelope, `Retry-After`, app not contacted), all five routes and an encoded path, per-session versus per-IP, header trust and /64, refill on a paused clock, off mode, the app's 429 untouched, mint cap under enforce (read without a cookie, write 429, cookied visitor fine) and under log (one summary for reads, every write) |
| `tests/edge_cache.rs` | 17 | Hit, all seven routes cached and four others not, TTL edge on a paused clock, per-route TTL, single flight, unstorable waiters, Set-Cookie, key header, non-200, private, conditional/304 with ETag kept, `Accept-Encoding` entries, oversized body, cross-visitor isolation, POST/HEAD, switches (`off`, `auto`, TTL 0), passthrough first contact |

**One G1 assertion changed, and why.** `config::tests::this_build_falls_back_to_pure_proxying_for_every_native_switch` asserted that a secret plus `enforce` plus `on` still gave passthrough, off and off, because G1 had no native features. Decisions 2 to 4 require that behaviour to change, so the test cannot stay as written. I replaced it with:

- `every_native_switch_falls_back_to_pure_proxying_when_turned_off`, which keeps the escape-hatch intent;
- `requested_native_modes_take_effect_when_they_can_be_honoured`.

The reason is left as a comment. No other existing test was changed. G1's 53 integration tests run unchanged and pass.

## 6. What a human must decide before `GATEWAY_LIMITS=enforce` in production

1. **Trust `Fly-Client-IP` (`GATEWAY_TRUST_FLY_HEADERS=1`), or do not enforce.**
   - Without it, the socket peer behind Fly's proxy is the proxy itself, so every per-IP bucket, including the mint cap, would be shared by all visitors.
   - With it, anyone who can reach the gateway's port directly can forge the header. Under Option B, that includes other machines on the organisation's private network.
   - External and unverified: whether Fly's proxy overwrites a client-supplied `Fly-Client-IP`, and what address health checks arrive from.
2. **The mint cap's value.**
   - The contract run alone minted more than 120 sessions from 127.0.0.1 in under a minute.
   - Offices behind NAT, carrier-grade NAT and Fly's health checker (one session per check today) will exceed 120 an hour.
   - Under enforcement, those addresses lose cookies on reads, and writes without a cookie get 429 until the bucket refills.
   - Recommendation: run `log` in production, read the per-minute summaries and `ip_fp` spread, then set `GATEWAY_LIMIT_MINT_IP`, or leave the mint cap unenforced by raising it.
3. **Per-route thresholds.** Confirm them against a week of `log` lines. Limits are per gateway process, not shared: with N gateway machines the effective limit is about N times the setting, as with Python's own limiters.
4. **`SESSION_SECRET` must be identical for the `gateway` and `app` process groups.** Fly secrets are app-wide; external, unverified.
   - The latch makes a mismatch safe but visible: one error line, and passthrough per gateway process.
   - Rotating the secret still logs every visitor out, as today.
5. **Quote staleness.**
   - Python's 120 s fetch cache and the 30 s edge cache stack, so the worst-case quote age is 150 s, against 120 s today.
   - Filings are at most 60 + 30 s and 120 + 60 s.
   - Lower `GATEWAY_CACHE_TTL_QUOTE` if 150 s is too old for the card.
   - Calendar views compute `today` per request, so an edge copy can lag a date boundary by up to 60 s.
6. **Python bug to fix separately:** a non-ASCII `fa_session` signature gives a 500 in `api/session.py`. The fix is to compare bytes or catch `TypeError`. The gateway masks it, but direct traffic does not.

## 7. Behaviour notes

- **At most one session `Set-Cookie` per response.** Other cookies the app sets pass through.
- **Waiting on a cache miss.** The single-flight leader reads up to 1 MiB of the body before answering. These JSON responses are small; first byte waits for the last.
- **A trailing-slash write is not counted.** It gets FastAPI's 307, and the follow-up request is counted.
- **No crate added.** The limits use `hmac`, `sha2`, `hex`, `subtle` and `getrandom`, which were already pinned. The `rust/Cargo.lock` and `rust/Cargo.toml` changes in `git status` belong to the `fa-core-py` worker (pyo3), not this slice.
- **Disk.** 8.2 GB free at the end. `rust/target-gateway` is 707 MB with the debug build. The Python interop tests use `debug/fa-gateway` and skip if it is missing. No release build was made, and Docker was not used.

## 8. How to run

```bash
cd rust && PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=target-gateway cargo test -p fa-gateway
PATH="$HOME/.cargo/bin:$PATH" CARGO_TARGET_DIR=target-gateway cargo clippy -p fa-gateway --all-targets -- -D warnings
# from the worktree root
PYTHON_DOTENV_DISABLED=1 ../../../.venv/bin/python -m pytest tests/api/test_gateway_session_vectors.py -q
# after an intended change to api/session.py or Starlette: regenerate, then rerun the Rust vectors test
FA_REGENERATE_GATEWAY_VECTORS=1 PYTHON_DOTENV_DISABLED=1 ../../../.venv/bin/python -m pytest tests/api/test_gateway_session_vectors.py -q
# contract cases through the gateway with native sessions and the cache on
../../../.venv/bin/python rust/fa-gateway/scripts/contract_native.py --gateway-bin rust/target-gateway/debug/fa-gateway --log docs/rust/logs/g2-contract-gateway.log
```

## 9. Files

- **Added:**
  - `rust/fa-gateway/src/{session,limits,cache,client_ip,route}.rs`
  - `rust/fa-gateway/tests/{sessions,edge_limits,edge_cache,session_vectors}.rs`
  - `rust/fa-gateway/scripts/contract_native.py`
  - `tests/api/test_gateway_session_vectors.py`
  - `tests/fixtures/gateway_session_vectors.json`
  - `docs/rust/logs/g2-{cargo-test,contract-gateway,pytest-vectors}.log`
  - this report
- **Changed:**
  - `rust/fa-gateway/src/{app,config,errors,health,lib,server}.rs`
  - `rust/fa-gateway/tests/common/mod.rs` (helpers appended only)
