# Gateway inventory: the current API surface (Phase 2 input)

Status: inventory and recommendation only. Nothing here is implemented in a gateway, verified through one, or deployed.

- Source state: worktree `/Users/zazu/Desktop/Projects/Stock Filing app/.claude/worktrees/build-session-1`, branch `build/session-1`, HEAD `c7463f6` (base `43b8238`), read on 2026-10-14 local time (2026-10-15 UTC).
- Method: read `api/`, `fa/` entry points, `fly.toml`, `Dockerfile`, `docs/CONTRACT-answers-v1.md`, `tests/api/`, `web/src/api/`; imported `api.main` offline in demo mode to enumerate operations and middleware. No network, production, database, or paid API was touched.
- Contract pin: `docs/CONTRACT-answers-v1.md` sha256 `cde8006b31657dabb1bf0356fef985bf5c80f82a305db82885b1fda09382b263` (last changed in `b444440`). The Phase 2 exit "contract unchanged" can be checked by recomputing this hash.
- Citations are `file:line` in this worktree. A claim marked "(external)" comes from general knowledge of Fly.io or a library, not from this repository, and must be verified before it is relied on.

## 0. Findings that change the plan

1. The API has 40 operations (counted from `app.openapi()`), plus FastAPI's `/api/docs`, `/api/openapi.json` and `/docs/oauth2-redirect` (main.py:64-65), the `/assets` static mount (main.py:132) and an SPA catch-all (main.py:134). Two operations are SSE over POST (`POST /api/answers`, `POST /api/companies/{ticker}/ingest`). One serves a binary download.
2. A quotes endpoint already exists: `GET /api/market/{ticker}/quote` (routes/market.py:27). The provider is Yahoo Finance's unofficial chart endpoint, live mode only, cached 120 s per process, sharing four download slots with charts. The SPA polls it every 60 s per open ticker (web/src/api/queries.ts:66-67). Section 4.
3. Sessions are stateless signed cookies. Everything else per session (question quota, write limiter, key-check limiter, query ownership, free-retry tokens) is process memory in one uvicorn worker and resets on every deploy. No limit anywhere uses client IP, and the app never reads a client IP (grep of `api/` and `fa/` finds none). A client that discards cookies receives a new session and a new 40-question quota on every request. How much this matters depends on `REQUIRE_USER_KEY`: fly.toml:27 sets `"0"` (operator-funded), `docs/PRODUCTION.md` (2026-09-08 release notes) says `1` "remains in force". The effective production value cannot be determined offline (Fly secrets can override `[env]`); it needs a read-only `fly config`/secrets-name check by the user.
4. `fly.toml:97-98` sets `[deploy] strategy = "rolling"` with the reason "blue-green replacements cannot share its writable disk" (the `/data` volume, fly.toml:100-103). `docs/DEPLOY.md:591` and `:671`, and `docs/PRODUCTION.md:72`, still describe blue-green. The documents disagree with the config. The Phase 2 exit evidence "blue-green deploy with rollback" is only achievable for a process group that has no volume. Section 7.3.
5. SSE passthrough has hard invariants: no retry of POSTs, no buffering, no total timeout, idle timeout above the 15 s keepalive, no compression, hop-by-hop headers handled, and client disconnect must not be treated as cancellation of the work. Section 5.
6. Shutdown timing is not strictly nested as the comments claim. uvicorn's 95 s graceful wait for connections runs first and the 90 s detached-worker drain (lifespan shutdown) runs after it (venv `uvicorn/server.py:272-302`, `api/main.py:53-60`), so the worst case is about 185 s against Fly's 120 s `kill_timeout` (fly.toml:13). Typical answers (up to about 75 s per `docs/DEPLOY.md`) fit. Untested.
7. Test reuse is limited. `tests/api/` has 85 Python files (84 test modules plus `conftest.py`) and 1,400 `def test_` (static count). 42 of the modules use an HTTP client and all of those run in process with `TestClient(app)` and monkeypatched backends. About 175 tests (static AST estimate, needs a manual pass) use only the HTTP client in demo mode with no monkeypatching and could run against a base URL. Section 8.
8. There is no HTTP latency tooling and no recorded HTTP p95 baseline. The only p50/p95 code is `eval/run_experiments.py` (pipeline `latency_ms`). `ab` exists at `/usr/sbin/ab`; `hey`, `wrk`, `k6`, `oha`, `vegeta` are absent. `docs/PRODUCTION.md:104-107` lists idle RSS and start-to-healthy as "to be recorded". Section 7.4.
9. Documentation drift worth fixing when touching these files: `Dockerfile:57-58` says redaction strips "keys and session ids"; `api/redaction.py:16` strips only `sk-` keys (session ids never appear in URLs or logs because they travel only in the cookie).

## 1. Route inventory

Legend for the session column: `none` = no session needed (a cookie is still minted on first contact, section 2.1); `CSRF` = needs `X-Requested-With: filings-analyst` (section 2.2); `session` = identity (session id) used; `owns` = the session must have asked that `query_id`.

External/DB column: `DB` = Postgres through `fa.db`/`deps.backend()` (live mode only; demo mode serves `fa.demo_data` fixtures with no DB or network); `SEC` = sec.gov / data.sec.gov; `Yahoo` = query1.finance.yahoo.com or yfinance; `OpenAI` = api.openai.com. Every `DB`/`SEC`/`Yahoo` route has a synthetic demo branch selected by `runtime.runtime_status().is_synthetic`.

### 1.1 Answers and ingestion (SSE over POST)

| Method and path | Handler (file:line) | Session/auth | Response | External/DB |
|---|---|---|---|---|
| POST `/api/answers` | routes/answers.py:31 (`ask` :34) | CSRF; session (a new session is allowed and used at once); optional `X-OpenAI-Key` | SSE `text/event-stream; charset=utf-8`. Pre-stream JSON failures: 403 csrf, 409 readiness, 413, 422, plus filing-scope 4xx/503 (answers.py:41-43) | OpenAI (generation, embeddings, web-search enrichment) and DB in live mode; none in demo |
| POST `/api/companies/{ticker}/ingest` | routes/ingest.py:20 (`ingest` :24) | CSRF; session; 30 writes/min (429 before the stream); key supplied as `X-OpenAI-Key`, absence is an error frame | SSE; pre-stream JSON: 403, 404, 409 policy, 429, 503 | SEC, OpenAI (key check `GET /v1/models` plus embeddings), DB writes |

### 1.2 Sessions, auth and rate-limited writes

There is no login, no account route and no session route. The session is middleware (main.py:71). The nearest routes:

| Method and path | Handler | Session/auth | Response | External/DB |
|---|---|---|---|---|
| POST `/api/keys/validate` | routes/keys.py:23 (`validate` :26) | CSRF; session must already exist, else 400 `session_required` (keys.py:28-30); 5/min/session and 60/min process-wide, else 429 (keys.py:31-33) | JSON `{ok, masked, message}` | OpenAI `GET https://api.openai.com/v1/models`, 8 s timeout (services/keys.py:14-15, 42-43) |
| POST `/api/answers/{query_id}/rating` | routes/answers.py:86 (`rate` :89) | CSRF; owns; 30/min/session (429) | JSON `{saved}`; 400 on bad reason/comment | DB write in live mode; demo returns `saved:false` |
| POST `/api/answers/{query_id}/background-rating` | routes/answers.py:105 (`rate_background` :107) | CSRF; owns; 30/min/session | JSON `{saved}` | DB write in live mode |
| POST `/api/console/view` | routes/console.py:17 (`view` :18) | CSRF; session; over the 30/min limit it answers 200 `{recorded:false}`, not 429 (console.py:20-21) | JSON `{recorded}` | DB write (watcher attention), best effort |

### 1.3 Quotes and prices (Yahoo, display only)

| Method and path | Handler | Session/auth | Response | External/DB |
|---|---|---|---|---|
| GET `/api/market/{ticker}/quote` | routes/market.py:27 | none | `QuoteOut` JSON (schemas.py:196); 503 `unavailable` when live data fails | Yahoo chart endpoint via `charts._intraday` (services/market.py live_quote; services/charts.py:74); cache 120 s |
| GET `/api/market/{ticker}/history?range=` | routes/market.py:39 | none | `HistoryOut` | Yahoo through yfinance `Ticker.history` (services/market.py:39-57, 69-75); cache 120 s intraday, 3600 s daily (:59-65) |
| GET `/api/market/{ticker}/stats` | routes/market.py:51 | none | `StatsOut` | Yahoo through yfinance `Ticker.info` (services/market.py:172-180); cache 1800 s |
| GET `/api/market/{ticker}/bars?range&interval&adjustment` | routes/charts.py:10 | none | `ChartOut`; 422 on bad options | Yahoo chart endpoint (charts.py:74), 4 concurrent downloads, 4 MB cap, 10 s total; filing markers from DB |

`{ticker}` is not pattern-validated on quote, history and stats (market.py:28, 40, 52); `live_quote` rejects a bad symbol by regex and the route answers 503 (test_market_quotes.py:63). `bars` validates with a regex (charts.py:11).

### 1.4 Filings and filing documents

| Method and path | Handler | Session/auth | Response | External/DB |
|---|---|---|---|---|
| GET `/api/filings/recent?ticker=` | routes/filings.py:12 | none | `FilingsOut` | DB; cache 60 s (services/console.py:204) |
| GET `/api/companies/{ticker}/filings` | routes/companies.py:36 | none | `FilingsOut` | SEC submissions via `EdgarClient`; cache 120 s over 1800 s (console.py:183, edgar.py:47) |
| GET `/api/documents/{ticker}/latest` | routes/documents.py:15 | none | `DocumentOut` | DB |
| GET `/api/documents/{ticker}/{accession}` | routes/documents.py:26 | none | `DocumentOut` | DB |
| GET `/api/documents/{ticker}/{accession}/find` | routes/documents.py:39 | none | `DocumentFindOut` | DB |
| GET `/api/search` | routes/documents.py:50 | none | `FilingSearchOut` (query up to 300 chars, tickers up to 650) | DB |
| GET `/api/companies/{ticker}/changes` | routes/changes.py:12 | none | `ChangesOut` | DB |
| GET `/api/companies/{ticker}/disclosures` | routes/company_disclosures.py:11 | none | `CompanyDisclosuresOut` | DB |
| GET `/api/companies/{ticker}/financials` | routes/financials.py:11 | none | pre-serialized JSON (about 3.6 MB per main.py:66), `ETag`, `Cache-Control: private, no-cache`, `Vary: Accept-Encoding`, 304 on `If-None-Match` (services/financials.py:458-462); cache 300 s | DB |

### 1.5 Events: earnings and economic calendars, company activity

| Method and path | Handler | Session/auth | Response | External/DB |
|---|---|---|---|---|
| GET `/api/calendar?tickers=&include_earnings=` | routes/calendar.py:12 | none | `CalendarOut`; 422 unless 1 to 20 valid symbols | BEA, Census, BLS `.ics`, Federal Reserve, company IR page, Yahoo earnings via a yfinance worker, SEC indexed announcements (services/calendar_*.py); cache 900 s success, 60 s failure (calendar_cache.py:10-11) |
| GET `/api/calendar/earnings/reported` | routes/reported_earnings.py:13 | none | `ReportedEarningsOut` | DB (indexed earnings exhibits) |
| GET `/api/calendar/economic/mentions?topic&tickers` | routes/economic_mentions.py:12 | none | `EconomicMentionsOut` | DB (indexed passages) |
| GET `/api/calendar/economic/releases?family=` | routes/economic_releases.py:18 | none | `EconomicReleasesOut` (11 families, schemas `ReleaseFamily`) | Agency websites (BLS, BEA, Census, Fed, Michigan, claims) with timeouts `(3, 6 to 8)` s, plus a local source archive |
| GET `/api/calendar/economic/sources/{capture_id}` | routes/economic_releases.py:45 | none | JSON; `X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store` | Local archive on disk only; never contacts the publisher (:33-35) |
| GET `/api/calendar/economic/sources/{capture_id}/original` | routes/economic_releases.py:53 | none | binary `application/octet-stream` download with `Content-Disposition`, `Content-Security-Policy: default-src 'none'; sandbox`, `nosniff`, `X-Content-SHA256`, `ETag`, `no-store` | Local archive on disk |
| GET `/api/companies/{ticker}/activity/{kind}` (`news`, `events`, `insiders`) | routes/activity.py:10 | none | `ActivityOut` | News: Yahoo search (services/activity_sources.py:22). Events/insiders: SEC submissions (activity.py:131) |

### 1.6 Health and runtime

| Method and path | Handler | Session/auth | Response | External/DB |
|---|---|---|---|---|
| GET `/api/health/live` | routes/health.py:12 (async) | none | `{"status":"ok"}`; answers on the event loop so a saturated thread pool cannot fail the platform check | none |
| GET `/api/health/ready` | routes/health.py:18 (sync) | none | `ReadinessOut`; demo mode reports ready | DB readiness (`backend.readiness()`) |
| GET `/api/runtime` | routes/runtime.py:12 | none | `RuntimeOut` (mode, availability, `question_limit`, `can_ingest`, ingestion policy, flags); `runtime_status` cached 20 s (runtime.py:18, 114) | DB probe on cache miss |

### 1.7 Company data (DB-backed reads, no model calls)

| Method and path | Handler | Response | External/DB |
|---|---|---|---|
| GET `/api/symbols` | routes/symbols.py:19 | `[[ticker, name], ...]` (about 10,000 rows live), `ETag`, `Cache-Control: public, max-age=86400`, 304 | SEC ticker map, cached 24 h (edgar.py:22) |
| GET `/api/companies/ingested` | routes/companies.py:12 | `list[str]`; cache 60 s | DB |
| GET `/api/companies/{ticker}` | routes/companies.py:17 | `CompanyOut` | directory (SEC, 24 h) plus DB |
| GET `/api/companies/{ticker}/overview` | routes/companies.py:22 | `OverviewOut`; cache 300 s | DB |
| GET `/api/companies/{ticker}/metrics/{metric}` | routes/companies.py:27 | `MetricSeriesOut`; cache 300 s | DB |
| GET `/api/companies/{ticker}/metrics?mode&peers` | routes/company_metrics.py:11 | `CompanyMetricsOut` (at most 20 peers) | DB |
| GET `/api/companies/{ticker}/valuation-performance` | routes/company_metrics.py:20 | `ValuationPerformanceOut` | DB plus Yahoo summary (services/company_metrics.py:240 comment) |
| GET `/api/companies/{ticker}/ownership` | routes/ownership.py:10 | `OwnershipOut` | DB plus SEC submissions (services/ownership.py:249) |
| GET `/api/grid?tickers=` | routes/grid.py:10 | `GridOut` (at most 5 symbols) | DB |
| GET `/api/watchlist?tickers=` | routes/watchlist.py:17 | `WatchlistOut` | SEC directory/submissions plus DB |
| GET `/api/watchlist/feed?tickers=` | routes/watchlist.py:22 | `WatchlistFeedOut`; cache 60 s (services/watchlist.py:187) | SEC plus DB |

### 1.8 Documentation and static

| Method and path | Handler | Notes |
|---|---|---|
| GET/HEAD `/api/docs`, `/api/openapi.json` | FastAPI built-ins (main.py:64-65) | Swagger UI and the schema |
| GET/HEAD `/docs/oauth2-redirect` | FastAPI default (confirmed by route listing; outside `/api`) | Reaches production unless shadowed |
| mount `/assets/*` | `StaticFiles` (main.py:130-132) | Only if `web/dist/index.html` exists when the app is created |
| GET `/{path:path}` | `spa` (main.py:134-154) | `api` or `api/*` returns 404 JSON `{"error":{"code":"not_found","message":"API route not found."}}`; a file inside the build root is served; an unknown path returns `index.html`; invalid names and symlink loops return 404 JSON `Resource not found.` |

### 1.9 Cross-cutting facts about the route table

- Only the docs routes accept HEAD. API routes are GET-only or POST-only; OPTIONS is not handled (no CORS, section 6).
- Route order matters in Python and a gateway must not re-derive it: `/api/companies/ingested` before `/api/companies/{ticker}` (companies.py:12, 17); `/api/documents/{ticker}/latest` before `/{ticker}/{accession}` (documents.py:15, 26). Recommendation: the gateway proxies by prefix (`/api/` default) and implements only the routes it owns, rather than copying this table.
- Error envelope: `{"error": {"code", "message", "service"?, "fields"?}}` (main.py:74-109). Statuses: 503 `unavailable` (`runtime.DataUnavailable`), 404 `not_found` (bare `LookupError`), 500 `internal_error`, 422 `invalid_request` with `fields` (no echoed input), other `HTTPException` as `http_error` or its own `detail.error`. Some routes raise `HTTPException(422, detail="text")` (calendar.py:20, watchlist.py:14, grid.py:14), which become `{"error":{"code":"http_error","message":"text"}}`. The 413 from the body limit is not an envelope: Starlette answers `text/plain` "Content Too Large" (venv `starlette/middleware/body_limit.py`).
- Trailing-slash redirects (FastAPI default `redirect_slashes`) are 307 with an absolute `Location` built from the incoming `Host` and the scheme uvicorn believes. A proxy must pass 3xx through untouched and must preserve the original `Host`.

## 2. Sessions, CSRF and bring-your-own key

### 2.1 Cookie sessions

| Property | Value | Source |
|---|---|---|
| Cookie name | `fa_session` | api/session.py:29 |
| Value | `<id>.<sig>`; `id` = `secrets.token_hex(16)` (32 lowercase hex, 128 bits); `sig` = first 32 hex chars of HMAC-SHA256 | session.py:56-57, 60-66 |
| Signing key | the string `SESSION_SECRET` encoded as UTF-8 bytes (not hex-decoded); if unset, a random per-process secret `secrets.token_hex(32)` | session.py:37 |
| Verification | format check (32 hex) then `hmac.compare_digest`; anything unsigned, tampered or malformed is ignored and a new session is minted | session.py:52-79, 91-104 |
| Attributes | `HttpOnly`, `SameSite=lax`, `Path=/`, `Max-Age=2592000` (30 days), no `Domain`, no `Expires` | session.py:30, 113-119 |
| `Secure` rule | on when `request.url.scheme == "https"`, or the first `X-Forwarded-Proto` value is `https`, or `SESSION_COOKIE_SECURE=1` (fly.toml:23 sets it) | session.py:82-88 |
| Minted when | on the first request without a valid cookie, any path or method: API, health checks, `/assets/*`, SPA pages, and 413/4xx responses, because the middleware is outermost | session.py:122-135; main.py:71 |
| Encryption / server-side store | none. The cookie is signed, not encrypted. There is no session table and no revocation. Rotation = change `SESSION_SECRET`; every visitor starts a new session (docs/PRODUCTION.md:83-85) | n/a |
| Identity seam | `Identity(session_id, user_id=None, plan="free")`; accounts later replace `current_identity` | session.py:45-49, 138-139 |
| Per-session state | question quota, free-retry tokens, query ownership, write limiter, key limiters: all in-process `cachetools.TTLCache`, lost on restart, per machine | session.py:149-236; services/keys.py:56-58 |

The middleware is `BaseHTTPMiddleware` (confirmed in the offline middleware listing). It converts Starlette's "No response returned." into `204` when the client has gone (session.py:127-133).

### 2.2 CSRF

`require_csrf` checks the header `X-Requested-With`, trimmed and case-folded, equals `filings-analyst` (session.py:31-32, 142-146). On failure: 403 `{"error":{"code":"csrf","message":"Missing the X-Requested-With: filings-analyst header."}}`. It is a router-level dependency on four routers: answers (answers.py:15-16, so ratings too), keys (keys.py:17-18), console (console.py:13-14), ingest (ingest.py:13-14). GET routes never check it. There is no `Origin` or `Referer` check, and no CORS middleware, so a cross-origin browser POST carrying the custom header fails at the preflight. The SPA sends the header on every write (web/src/api/client.ts:44, web/src/api/stream.ts:87).

### 2.3 Bring-your-own OpenAI key

| Step | Where | Notes |
|---|---|---|
| Entry | header `X-OpenAI-Key` on `POST /api/answers` (answers.py:36) and `POST /api/companies/{ticker}/ingest` (ingest.py:26); JSON body field `key` on `POST /api/keys/validate` (keys.py:34) | never in a URL |
| Use | answers: `answer_service.stream(..., api_key=key)` (answers.py:49) to `AnswerRun.api_key` to `backend.answer(api_key=...)` (services/answers.py:371-373). Ingest: format check, then `keys.validate` (an OpenAI call), then `backend.ingest(ticker, api_key=...)` (services/ingest.py:177-180, 139). Readiness only tests presence (runtime.py:150-153) | used for that request and forgotten |
| Storage | `api/` never persists it (read answers, ingest, keys, runtime). `fa/` handling was not audited here; contract section 9 says the pipeline's daily reservation is keyed on the key for BYOK deployments, presumably hashed via `fa.privacy.stable_session_identifier`. Verify before the gateway touches usage identity | the SPA keeps it in React memory or `sessionStorage` key `fa-key` (contract section 7) |
| Echo | the validate reply carries only a masked form, first 3 and last 4 characters (services/keys.py:27-29) | |
| Logging | `api/redaction.py`: regex `sk-[A-Za-z0-9_\-]{6,}` replaced by `sk-***` in the log record factory (message and args) and in `logging.Formatter.format` (tracebacks), installed in `create_app` (main.py:72); covers uvicorn's loggers. Tests: test_redaction.py (2), test_hardening.py:211, test_answers_stream.py:374 | only `sk-` shaped keys are masked |

Gateway requirements that follow: forward the header untouched; never log request headers, bodies or query strings that could carry one; port the same regex to every log path including panics and error echoes; keep the key out of tracing spans, metrics labels and cache keys; never cache a response to a request that carried `X-OpenAI-Key`.

## 3. Rate limits and budgets

| Control | Key and scope | Limit and config | Where | On exceed |
|---|---|---|---|---|
| Question quota | session id, process memory, TTL 30 days, 100,000 entries | `SESSION_QUESTION_LIMIT`, default 40 (runtime.py:135-136; fa/config.py:175) | charged before the call, refunded by route (services/answers.py:418-421, 360-364, 389-390) | HTTP 200, SSE `error` frame `route: quota_exceeded`, `error_code: session_question_limit` (answers.py:201-203, 421). Not a 429. |
| Free retry tokens | session, TTL 600 s | at most 3 (session.py:38-39, 179-198) | `charge:false` spends one, else charged | charged like any question |
| Query ownership | session, TTL 24 h | n/a (session.py:205-224) | ratings | 404 `unknown_query` |
| Write limiter | session, sliding window, TTL = window | 30 calls per 60 s (session.py:41-42, 236) | `require_write_budget` (session.py:240-243) for ratings (answers.py:72) and ingest (ingest.py:30); `write_limiter.allow` for console view (console.py:20) | 429 `rate_limited` "Too many requests. Wait a minute and try again."; console view returns `recorded:false` |
| Key check, per session | session | 5 per 60 s (services/keys.py:16-17, 56) | keys.py:31 | 429 `rate_limited` |
| Key check, global | the constant `all-sessions` | 60 per 60 s (services/keys.py:53-54, 58) | keys.py:31 | 429 |
| Public ingest concurrency | process; one per symbol | `PUBLIC_INGEST_MAX_CONCURRENT`, default 2 (fly.toml:50; services/ingest.py:37-70) | services/ingest.py:182-186 | SSE error frame `ingest_busy` (HTTP 200) |
| Answer concurrency | process semaphore | `ANSWER_MAX_CONCURRENCY`, default 8 (fa/config.py:176; fa/pipeline.py:60) | inside the pipeline | a `service_busy` route per the contract (not traced here) |
| Threads | process | `API_THREAD_LIMIT` 32 (main.py:32); detached workers `API_WORKER_LIMIT` 12 (sse.py:27; fly.toml:49) | back-pressure shows as latency | none |
| Yahoo downloads | process | 4 concurrent (charts.py:31, 56-62) | quote, bars | 503 "Price provider is busy" result, not cached |
| Request body | per request | 64 KB (main.py:34, 69) | `RequestBodyLimitMiddleware` | 413 `text/plain` |
| Per-answer provider envelope (model_budget) | per answer, context variable | `ANSWER_MAX_INPUT_TOKENS` 250,000 and `ANSWER_MAX_MODEL_CALLS` 16 (fa/config.py:196-197); `RequestModelBudget` in fa/model_budget.py:19-44, set at fa/pipeline.py:1149-1153 | before every billable provider call | `ModelBudgetExceeded` raised inside the pipeline; the API layer sees only a result route or an error frame |
| Operator daily spend | operator | `OPERATOR_DAILY_SPEND_LIMIT_USD`, default 0 (fa/config.py:205-206) | pipeline reservation (fa/pipeline.py:1141-1146) | `quota_exceeded` route with `operator_daily_spend_limit` |
| Ingestion budget | per ingestion | `INGEST_MAX_USD` 1.00, `INGEST_MAX_INPUT_TOKENS` 50,000,000 (fly.toml:33-37) | `fa.ingestion_budget` | SSE error `embedding_budget` |
| tier2_budget | opt-in tier-2 text extraction during ingestion | `tier2_budget_*` (fa/config.py:143-148); fa/tier2_budget.py:1-30 | not reachable from any `api/` route | n/a |

Relevance to the gateway: `model_budget` and `tier2_budget` live entirely inside `fa/`; no gateway work touches them. They surface only as route values or error frames in a 200 SSE or JSON body. The gateway must treat `quota_exceeded`, `service_busy` and `ingest_busy` as ordinary 200 frames and must not translate them to 429.

Absent today: any per-IP limit, any read-route limit, any global concurrency cap on reads, any `Retry-After` header, and any shared (cross-machine) counter.

## 4. Quotes

There is a quotes endpoint today: `GET /api/market/{ticker}/quote` (routes/market.py:27-36).

- Provider: Yahoo Finance, unofficial, no SLA, delayed. The request is `GET https://query1.finance.yahoo.com/v8/finance/chart/{ticker}` with `range=1d&interval=5m`, timeouts `(3, 8)` s, redirects off, a 4 MB response cap and a 10 s total cap, using the `requests` library (services/charts.py:66-90). `live_quote` reuses that read, so a quote and a 1-day chart share one cached fetch (services/market.py:77-93).
- Cache: `_cached_history(ttl=120, maxsize=16)` with single-flight (charts.py:93-110); errors are cached 30 s; the "provider is busy" result expires immediately so a retry proceeds once a slot frees. At most four Yahoo downloads occupy sockets across all users (charts.py:31, 56-62).
- Validation: `quote_from_metadata` requires the provider symbol to match, a finite price, a positive previous close and a currency; it never assigns USD or a bar timestamp when the source omits them (services/market.py:95-111). The 12 tests in `tests/api/test_market_quotes.py` pin this.
- Failure semantics: live mode returns 503 `unavailable`, "no synthetic quote substituted" (market.py:33-35). Demo mode returns a labelled synthetic quote with `is_synthetic: true` and never contacts Yahoo (market.py:30-31).
- Consumer: the SPA polls every 60 s per open ticker and discards the old value on a failed refresh: "A failed refresh must not leave an old quote or filing number on screen" (web/src/api/queries.ts:41-42, 66-67). It also throws if a response's `is_synthetic` differs from the runtime's (queries.ts:33-34). A gateway that serves stale quotes would contradict this client behaviour.
- Other price routes (history, stats, bars) use yfinance or the same chart endpoint; there is no streaming or websocket price feed, no batch quote route, and no non-Yahoo provider.

## 5. SSE answer and ingest streams: invariants a passthrough must preserve

Sources: docs/CONTRACT-answers-v1.md sections 1, 2, 6, 9; api/streaming.py; api/sse.py; services/answers.py; services/ingest.py.

| # | Invariant | Source |
|---|---|---|
| 1 | Method and framing: `POST` with a JSON body (at most 64 KB) and `Accept: text/event-stream`; the response is a long-lived body of SSE frames. The client reads it with `fetch` plus a `ReadableStream` parser, not `EventSource` | contract section 1; web/src/api/stream.ts:81-119 |
| 2 | Pre-stream failures are normal JSON responses with real status codes: 403 csrf, 409 readiness (`backend_unavailable`, `api_key_required`), 413, 422, 404, 429, 503, plus filing-scope errors. They must pass through with status and body intact. The client turns any non-OK response into an `error` event using `error.code` and `error.message` | contract section 2; answers.py:41-47; stream.ts:93-104 |
| 3 | Response headers set by the app: `Content-Type: text/event-stream; charset=utf-8` (Starlette appends the charset to `text/*`), `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`, `Connection: keep-alive` | streaming.py:79-83; sse.py:39-43 |
| 4 | Headers are sent before the first frame, so the gateway must flush response headers immediately and never wait for a first body chunk | Starlette `StreamingResponse` sends `http.response.start` first (external library behaviour) |
| 5 | Frame format: `event: <name>\ndata: <one-line JSON>\n\n`; JSON is compact, `ensure_ascii=False` (raw UTF-8), never contains a newline. Keepalive is a comment frame `: keepalive\n\n`. The gateway must not re-chunk in a way that splits UTF-8 sequences visibly to clients that decode per chunk (it may re-chunk bytes; it must not re-encode) | streaming.py:21-27 |
| 6 | Event names and order for a live answer: `status` (synthesized first frame, `node: "start"`), `status`... one per graph node, `progress` every 25 words (count only, never text), `answer` (partial), `background` zero or more, `done`. `answer` precedes `background`, which precedes `done`. Error routes still end in `done`. A raise or quota exhaustion before the call ends in one `error` frame. Demo: `status`, `answer`, `done`. Ingest: `status`, keepalives, then `done` or `error` | contract section 2 and 6; services/answers.py:197-199, 439-445 |
| 7 | Exactly one terminal frame (`done` or `error`) per stream, then the stream closes. A truncated stream with no terminal frame is a failure the client must see, so the gateway must not synthesize one, must not swallow an upstream reset, and must not append frames | services/answers.py:366-384; contract section 9 |
| 8 | Keepalive: a `: keepalive` comment after every 15 s of silence (reset by each real frame), until the queue closes. Constant `KEEPALIVE_SECONDS = 15.0` | streaming.py:17, 55-76 |
| 9 | Disconnect semantics: a client that disconnects stops the response, not the work. The pipeline or ingestion runs on a detached worker to completion, settles the quota, records query ownership and finishes the log. Dropping the upstream connection when the client leaves is therefore safe and expected; the gateway must never cancel or retry the work, and must not assume disconnect means "unbilled" | sse.py:1-8, 63-69; streaming.py:6-9; test_answers_stream.py:192 |
| 10 | Non-idempotent: `POST /api/answers` charges the session quota, reserves operator or key spend, and bills OpenAI. `POST .../ingest` takes filing claims and spends embedding budget. There is no idempotency key (`conversation_id` is not one). The gateway must never auto-retry, hedge or replay either POST, even on connect errors after the request body was sent | answers service 418-443; ingest service 182-189 |
| 11 | No total timeout. A report can run 75 s (docs/DEPLOY.md:665); an ingestion "runs for minutes" (services/ingest.py:4). Use a connect timeout of a few seconds and an idle read timeout comfortably above 15 s (suggest at least 45 s, three keepalives), never a wall-clock cap | services/ingest.py:1-7 |
| 12 | No buffering and no transformation: no compression (Starlette's `GZipMiddleware` already excludes `text/event-stream`, venv `starlette/middleware/gzip.py:13-25`), no response-size limits, no body rewriting, `TCP_NODELAY`, write each upstream chunk downstream as it arrives | streaming.py:79-83 |
| 13 | Hop-by-hop headers: the app sends `Connection: keep-alive`; a gateway speaking HTTP/2 downstream must drop it, and must always drop `Transfer-Encoding`, `Keep-Alive`, `Upgrade`, `Proxy-*` rather than forward them | HTTP semantics (external) |
| 14 | The key header and cookie pass through unchanged; `Cookie` carries the session whose quota is charged; `X-OpenAI-Key` is forwarded and never logged (section 2.3) | answers.py:36 |
| 15 | Concurrency ceilings are upstream's: 8 concurrent answers (`ANSWER_MAX_CONCURRENCY`), 12 detached workers, 2 public ingestions. The gateway must size upstream connection pools to hold at least that many long-lived streams per machine plus normal traffic, and must not queue stream requests behind short requests | section 3 |
| 16 | Client behaviour on a cut stream: if the stream closes after `answer` but before `done`, the card stays and rating stays off; if it closes before any `answer`, the client shows a `stream_ended` error card and decrements its own question counter (the server has already charged and refunds only if the pipeline later settles that way). The client also compares `filing_scope` in `answer`/`done` and withholds a mismatch. A frame whose `data` is not JSON is delivered as raw text. So the gateway must forward `answer` and `done` frames intact and in order | web/src/state/chat.ts:283-318; stream.ts:61-72 |

### 5.1 Drain and shutdown

| Setting | Value | Where |
|---|---|---|
| Detached-worker drain | `API_DRAIN_TIMEOUT`, default 90 s; waits for all `run_detached` tasks in the lifespan shutdown | main.py:36, 53-60; sse.py:72-76 |
| uvicorn graceful wait | `--timeout-graceful-shutdown 95` | fly.toml:16; Dockerfile:59 |
| Fly kill timeout | `kill_timeout = 120` (top-level, applies to all process groups) | fly.toml:13 |
| Stated intent | "this must stay the largest of the three" | fly.toml:10-12 |

Observed ordering (venv `uvicorn/server.py:272-302`): stop listening, ask connections to close, wait for open connections and tasks up to 95 s, cancel what remains, then run lifespan shutdown (which drains detached workers for up to 90 s). The two waits add rather than overlap in the worst case, about 185 s against 120 s. A gateway that sits in front adds its own drain: it must stop accepting new connections, keep proxying in-flight streams until each upstream stream ends (up to the same 95 s window), and then exit before the platform kill; its drain must not be shorter than the upstream's or clients lose streams the app would have completed.

## 6. Middleware, headers, logging and privacy

Order, outermost first (offline listing of `app.user_middleware`): `BaseHTTPMiddleware` (session) then `RequestBodyLimitMiddleware` then `GZipMiddleware` (main.py:68-71). Responses flow back through gzip, then the body limit, then the session middleware adds `Set-Cookie`.

| Concern | Current behaviour | Source |
|---|---|---|
| Session cookie | minted on first contact for every path, section 2.1 | session.py:122-135 |
| Body limit | 64 KB; 413 `text/plain` "Content Too Large"; enforced on `Content-Length` and on streamed bytes | main.py:34, 69; starlette body_limit.py |
| Compression | gzip, `minimum_size=1024`, `compresslevel=6`; skips `text/event-stream` and responses that already have `Content-Encoding`; the financials body is pre-serialized and varies on `Accept-Encoding` | main.py:66-68; services/financials.py:460 |
| CORS | none. No `CORSMiddleware` anywhere in `api/`. Same origin only | grep of `api/` |
| Security headers | none globally: no HSTS, CSP, `X-Frame-Options` or `X-Content-Type-Options`. Only the economic source routes set `nosniff`, `no-store` and (on the download) a sandbox CSP. Fly `force_https` redirects but does not add HSTS | routes/economic_releases.py:48-49, 62-68; fly.toml:79 |
| Request IDs | none in the app. Fly adds its own request id header (external) | grep of `api/` |
| Client IP | never read. uvicorn's `ProxyHeadersMiddleware` is on by default but trusts only `127.0.0.1` (`FORWARDED_ALLOW_IPS` default), so behind Fly's proxy `request.client` is the proxy and the scheme stays `http` | venv `uvicorn/config.py:220-223, 355-357, 526-527` |
| Forwarded proto | read directly from the header, first comma-separated value, for the `Secure` flag | session.py:86 |
| Access and error logs | uvicorn defaults, access log on (Dockerfile:57-58 comment); no `basicConfig`, no structured logging | grep of `api/`, `fa/` |
| Privacy redaction | `sk-` keys only, in records and formatted output | api/redaction.py:35-60 |
| Exception shapes | envelope handlers for `DataUnavailable`, `LookupError`, `RequestValidationError`, `HTTPException`; a bare `KeyError`/`IndexError` is a generic 500 that never leaks the key name (test_hardening.py:239) | main.py:74-109 |
| Caching headers | only `symbols` (ETag, public, 1 day), `financials` (ETag, private, no-cache) and the economic source routes. Static files get Starlette's `ETag`/`Last-Modified` only; hashed `/assets/*` files carry no `Cache-Control: immutable` | symbols.py:24; financials.py:458-462 |

## 7. Deployment

### 7.1 Dockerfile (59 lines)

| Stage | Base | What it does |
|---|---|---|
| 1 `web` (Dockerfile:6-19) | `node:22-bookworm-slim@sha256:83f487e0...` | `npm ci`, `npm run build` into `/web/dist` |
| 2 runtime (Dockerfile:22-59) | `python:3.12.10-slim-bookworm@sha256:fd95fa22...` | installs `requirements.lock` with hashes, pre-warms tiktoken `cl100k_base`, copies `fa`, `api`, `sql`, `web/dist`; `EXPOSE 8080`; `HEALTHCHECK` GET `/api/health/live` every 30 s, timeout 5 s, 20 s start period; `CMD python -m uvicorn api.main:app --host 0.0.0.0 --port 8080 --timeout-graceful-shutdown 95` |

There is no Rust stage. `.dockerignore` excludes `docs/`, `tests/`, `scripts/`, `*.md` (except README) and `web/dist/`, but has no entry for `rust/target/` or `target/` (and `.gitignore` has none either; `git status` shows `rust/` untracked with a `target` directory). A gateway crate needs a build stage (for example a pinned `rust:1.8x-bookworm` stage running `cargo build --release -p fa-gateway`) and a `COPY --from` into the runtime image, plus `rust/target/` added to both ignore files. The workspace is `rust/Cargo.toml` (members: `fa-core`; resolver 2; `rust-version = "1.80"`; release profile `lto = "thin"`), so `rust/fa-gateway` is the natural member.

### 7.2 fly.toml (119 lines)

| Item | Value | Line |
|---|---|---|
| App, region | `filings-analyst`, `iad` | 7-8 |
| `kill_timeout` | 120 | 13 |
| `[processes]` | `app` = uvicorn on `0.0.0.0:8080`; `watcher` = `python -m fa.watcher --poll --poll-seconds 900 --max-jobs 100` | 15-17 |
| Env of interest | `APP_MODE=live`, `SESSION_COOKIE_SECURE=1`, `REQUIRE_USER_KEY=0`, `ALLOW_PUBLIC_INGEST=1`, `WATCHER_ENABLED=0`, `WEB_ENRICH=1`, `API_WORKER_LIMIT=12`, `PUBLIC_INGEST_MAX_CONCURRENT=2`, `API_DRAIN_TIMEOUT=90`, ingestion budget and pricing vars, `CACHE_DIR=/data/edgar`. Secrets (not in file): `DATABASE_URL`, `SEC_USER_AGENT`, `SESSION_SECRET`, `OPENAI_API_KEY` | 19-75, 1-6 |
| `[http_service]` | `internal_port = 8080`, `force_https = true`, `auto_stop_machines = "off"`, `auto_start_machines = true`, `min_machines_running = 1`, `processes = ["app"]` | 77-83 |
| Health check | GET `/api/health/live`, interval 30 s, timeout 5 s, grace 30 s | 88-93 |
| Deploy strategy | `rolling`; comment: the corpus volume cannot be shared by blue-green replacements | 95-98 |
| Volume | `edgar_sources` mounted at `/data` for `app` only | 100-103 |
| VMs | `app`: shared-cpu-1x, 2 GB; `watcher`: shared-cpu-1x, 1 GB | 111-119 |

Observed state (docs/baseline/PRODUCTION-CUTOVER-CHECK-2026-10-15.md:16): release v68, image `filings-analyst:community-pass-20260911-465fa7b`, one `app` machine started and one stopped spare, watcher machines stopped. Rollback target for any Phase 2 change is that image tag.

### 7.3 Where a gateway could sit

Fly process groups run on separate machines from one image; a second process on the same machine needs a supervisor inside the container. Two options (Option B is recommended below; the choice is for the main loop and, because it changes production topology, needs user approval before any deploy):

| | Option A: same container | Option B: separate `gateway` process group |
|---|---|---|
| Shape | an entrypoint starts uvicorn on `127.0.0.1:8081` and the gateway on `0.0.0.0:8080`; `http_service` unchanged | new `[processes] gateway = ".../fa-gateway"`; `http_service.processes = ["gateway"]`; gateway proxies to the `app` group on Fly's private network (`app.process.filings-analyst.internal:8081`, external naming scheme) |
| Volume / strategy | shares the app's volume, so it inherits `rolling`; no blue-green possible | gateway has no volume, so `fly deploy --process-groups gateway --strategy bluegreen` is possible (the 2026-09-08 release already used `--process-groups app`, docs/PRODUCTION.md:156); the app group stays rolling |
| Rollback | redeploy previous image tag | flip `http_service.processes` back to `["app"]` and redeploy, or redeploy the previous image; both need approval |
| Network | loopback; uvicorn would trust the gateway's `X-Forwarded-*` automatically (`127.0.0.1` is its default trusted host), so `Location` redirects gain `https` | Fly's private network is IPv6; uvicorn currently binds `0.0.0.0` (IPv4 only), so the app group would need `--host ::` (external, verify). uvicorn would not trust the gateway's forwarded headers unless `FORWARDED_ALLOW_IPS` is set |
| Failure domain / memory | shared 2 GB machine; one crash policy must restart the container | independent machines; extra machine cost; a gateway rolling deploy never restarts Python |
| Health checks | one check; if it targets the gateway it must not depend on upstream | gateway needs its own check; the app group needs a standalone `[checks]` entry once it stops being the `http_service` |
| Cost of being wrong | breaks the volume machine on a bad gateway release | moves the public entry point; needs a tested revert path |

In either option the gateway answers its own `GET /api/health/live` (same body `{"status":"ok"}`) so a restarting upstream does not take the gateway out of rotation, and proxies `/api/health/ready`.

### 7.4 Latency and benchmark tooling that exists

- `eval/run_experiments.py:275, 420-421, 537`: pipeline `latency_ms` p50 and p95 for the answer benchmark. It is not an HTTP measurement.
- Playwright e2e: 45 specs in `web/e2e/` (plus `web/tests/` Vitest). The config starts `uvicorn api.main:app --host 127.0.0.1 --port 8531` in `APP_MODE=demo` with `WEB_ENRICH=0`, `ALLOW_PUBLIC_INGEST=0`, `WATCHER_ENABLED=0` and serves `web/dist` (web/playwright.config.ts:62-72). `baseURL` is a single constant (`BASE_URL`, :20, used at :53), so the same suite can target a gateway by changing it. `web/dist` is not built in this worktree.
- `make demo-api` runs the demo API on 8530 (Makefile). `python -m api.openapi` prints the OpenAPI document (api/openapi.py:12-15), a ready route list for contract tests.
- Absent: locust, k6, hey, wrk, oha, vegeta, autocannon (repo grep). Present on this host: `/usr/sbin/ab` (GET only, no SSE parsing). Python 3.14 venv has `httpx 0.28.1`, which can stream SSE for a harness. `docs/PRODUCTION.md:104-107` records no p95, RSS or start-to-healthy numbers.

## 8. Tests that exercise the API

`tests/api/`: 85 Python files (84 test modules plus `conftest.py`), 1,400 `def test_` (static count; parametrized cases add more). 42 test modules use an HTTP client: 29 import `TestClient` directly and the rest use the `demo_client` / `live_client` fixtures from `tests/api/conftest.py`. The other 42 modules are service, schema and source-parser unit tests (economic readers, calendar sources, disclosures) with no HTTP.

All HTTP tests are in-process: `TestClient(app)` with `monkeypatch` of `runtime.runtime_status`, `console.directory`, `deps._backend`, `requests`, caches, and a `FakeAnswerBackend` that scripts pipeline callbacks (conftest.py:102-131; helpers `parse_frames` :133, `stream_text` :152, `ask` :159). Starlette's `TestClient` buffers a streamed body, so ordering is asserted on the full text and disconnect is tested by closing the async generator directly (conftest.py:1-8).

Reuse by base URL, estimated with an AST scan (tests that use a client fixture and neither take `monkeypatch`/`live` nor mention `monkeypatch`/`_backend`):

| Class | Count (estimate) | Gateway use |
|---|---|---|
| Client tests overall (42 modules) | 289 | upper bound |
| Client tests with no monkeypatch in the test | 175 | candidates for a `--base-url` mode against a demo-mode upstream, after a manual pass (some import `api.*` internals for setup or clear process caches) |
| `demo_client`-only tests | 60 | cleanest subset |

Best contract anchors (name: count of tests that fit a black-box rerun):

| File | Black-box candidates | What they pin |
|---|---|---|
| test_read_routes.py | 6 of 8 | liveness, runtime, symbols ETag and 304 (`test_symbols_are_compact_rows_with_a_day_of_caching`), company, overview, feed, demo market context; the safe-503 test monkeypatches and does not fit |
| test_answers_stream.py | 3 of 23 clean (`test_demo_mode_streams_status_answer_done_with_the_synthetic_prefix`, `test_demo_questions_are_scoped_to_the_console_symbol`, `test_demo_refunds_by_route_like_live`), plus `test_every_post_needs_the_csrf_header` and `test_malformed_requests_are_rejected_before_any_work` | order, prefix, CSRF, validation |
| test_hardening.py | 4 of 20 (including `test_oversized_bodies_are_refused`, status 413) | body limit |
| test_session.py | 0 as written (it builds its own mini FastAPI app) | specification for the gateway's cookie behaviour: HttpOnly/Lax, no `Set-Cookie` on the second request, `Secure` from `X-Forwarded-Proto`, forged value replaced, CSRF 403/200. Port as Rust unit tests and as a base-URL test |
| test_static_routing.py | 6 of 6 conceptually | API 404 JSON, SPA fallback, symlink and traversal safety, missing asset 404 JSON. Builds its own temp static root today |
| test_console_view.py, test_rating_routes.py, test_keys.py | 3, 5, 6 | CSRF, validation, demo no-ops, key-check limiter (needs a patched `requests`; only the format and CSRF cases fit) |
| test_market_quotes.py | 0 over HTTP; 12 in-process | pin `quote_from_metadata` rules: port as Rust unit tests with the same fixtures if quotes become native |
| test_calendar_api.py, test_documents_api.py, test_financials_api.py, test_grid_api.py, test_changes_api.py | 13, 19, 25, 16, 13 | demo-mode JSON and ETag behaviour for the filings and events paths |

Not reusable: tests that depend on `FakeAnswerBackend` (stream order, keepalive, disconnect, quota refund by route, key never logged). These need a black-box replacement: a fake slow upstream that emits scripted frames, used for the gateway's own SSE tests (frame order byte-for-byte, keepalive spacing, mid-stream disconnect, upstream reset, 409 and 413 pass-through, no retry on POST).

Web: `web/e2e` (45 Playwright specs, desktop plus a mobile project) and Vitest under `web/tests` pin the client side of the same contract.

## 9. Recommended responsibility split, risks and open decisions

### 9.1 What the gateway owns in Phase 2

Rule for every native route: a per-route switch (environment variable or runtime flag) falls back to pure proxying, and a shadow mode compares the native response with FastAPI's before the switch is flipped. Native means the gateway can answer without calling Python; it does not mean Python code is deleted.

| Area | Gateway owns | Stays in FastAPI |
|---|---|---|
| Edge | listener, connection pool to upstream, request id (`X-Request-Id`, additive), structured access log with `sk-` redaction, 64 KB body cap (413), connect and idle timeouts, own `GET /api/health/live`, graceful drain at least as long as upstream's, optional security headers (additive; check the SPA first) | everything else on the wire |
| Sessions | verify and mint `fa_session` byte-compatibly (section 2.1); inject the normalized `Cookie` upstream so FastAPI sees the same id and does not mint a second; add `Set-Cookie` once; mint on first contact for every path, including health and static; compute `Secure` the same way; fall back to opaque passthrough when `SESSION_SECRET` is unset | quota, free-retry tokens, ownership, write and key limiters, identity seam |
| Rate limits | additive edge limits: per-IP and per-session token buckets on `POST /api/answers`, `/ingest`, `/keys/validate`, rating and console writes; a cap on new sessions minted per IP; 429 using the existing envelope plus `Retry-After` | the authoritative question quota and refund-by-route logic (it depends on the answer's outcome inside Python), the 30/min write limiter, the 5/min and 60/min key limiters, ingest slots. Do not mirror counters in two places |
| Quotes | proxy first, with an edge cache that coalesces concurrent misses and bounds upstream concurrency (keyed on path and runtime mode, TTL no longer than Python's 120 s, no stale serving past it); later a native Yahoo fetch behind a flag and shadow-compared, reproducing `quote_from_metadata` exactly and still returning 503, never a stale or synthetic value, in live mode | demo/synthetic quotes, history, stats, bars, chart markers (DB) |
| Filings | proxy with an edge response cache (single-flight, ETag/304 pass-through, TTLs not above Python's: 60 s feed, 120 s per-company list) | all DB and SEC reads, documents, search, changes, disclosures, financials, metrics, ownership |
| Events | proxy with a long enough read timeout and an edge cache that honours Python's 900 s / 60 s split; pass the binary source download through unbuffered with its security headers | calendar assembly, agency fetches, archive, indexed earnings and mentions |
| SSE | passthrough per section 5 for answers and ingest; no retry, no buffering, no total timeout | all stream production, quota and refunds |
| Static | defer to Phase 2b. Serve `web/dist` natively only after parity: API 404 JSON, SPA fallback, traversal and symlink safety, cookie minting on first contact, `Cache-Control` for hashed assets (a new latency gain) | until then `/assets/*` and `/` are proxied |

Explicitly out of the gateway in Phase 2: any native DB access, any OpenAI call, any presentation text, any change to `docs/CONTRACT-answers-v1.md` or to response bodies.

### 9.2 Risks and mitigations

| Risk | Detail | Mitigation |
|---|---|---|
| Cookie compatibility | Different byte layout, a hex-decoded secret, a truncated or longer signature, a different attribute set, minting only on API paths, or two `Set-Cookie` headers would log visitors out or double-mint. Without `SESSION_SECRET` Python uses a random per-process secret the gateway cannot share | Treat `session.py` and `test_session.py` as the spec; golden-vector test (fixed secret and id to exact token); cross-verify gateway-minted cookies with `api.session.parse_token` in a Python test; opaque passthrough mode; stage the secret identically for both process groups (Fly secrets are app-wide, external; verify) |
| Shared-cache leaks | A cached upstream response that carries `Set-Cookie`, or a response to a request with `X-OpenAI-Key`, served to another visitor | Never store `Set-Cookie`; since the gateway injects a valid cookie upstream, FastAPI does not set one; never cache non-GET, any request with `X-OpenAI-Key`, or non-200; key the cache on runtime mode and epoch (the SPA rejects a mode mismatch) |
| SSE buffering and timeouts | A body-buffering layer, a `TimeoutLayer`, a compression layer, an HTTP/2 downstream with `Connection: keep-alive` forwarded, or an idle timeout under 15 s breaks streaming or truncates long answers | section 5 invariants as tests against a fake slow upstream; exclude `/api/answers` and `/ingest` from every generic layer; measure first-byte and inter-frame gaps through the gateway |
| Retried POSTs | Proxy "retry on connection error" doubles quota charge and OpenAI spend | no automatic retry for any non-GET; GET retry at most once and only on connect failure |
| Disconnect semantics | Cancelling upstream on client abort is fine; treating it as cancellation of work or surfacing it as a billing refund is wrong | document and test: after a client abort the upstream worker still completes (black-box rerun of `test_a_client_disconnect_does_not_stop_the_pipeline`) |
| Request body limits | Python's 64 KB cap returns a plain-text 413 after the session middleware has run; a gateway cap must use the same bytes limit, count chunked bodies, answer the same status, and keep sending `Set-Cookie`; the SPA only reads `statusText` for non-JSON | match status and limit; decide whether to replicate the `text/plain` body or use the envelope (SPA tolerant either way) |
| Client IP for rate limits | Python ignores IP; the gateway must read the Fly-provided client address (external: `Fly-Client-IP`, `X-Forwarded-For`) and only trust it when the listener is reachable solely through Fly's proxy; shared NATs (offices, funds, classrooms) make tight per-IP limits harmful; IPv6 needs prefix bucketing | env-tunable generous defaults; per-IP limits only on writes and session minting; log, then enforce; in Option B anything on Fly's private network can reach the app group directly, bypassing gateway limits (acceptable, same org) |
| Blue-green vs volume | Section 0 item 4. Option A cannot blue-green; Option B can for the gateway group only. During an app-group rolling restart the gateway has no healthy upstream for the machine's start-to-healthy time (unrecorded) | Option B; gateway serves a JSON 503 envelope with `Retry-After` and (later) static files during that window; record start-to-healthy before claiming any availability gain |
| Fly 6PN reachability (Option B) | `--host 0.0.0.0` listens on IPv4 only; private-network traffic is IPv6 (external) | verify with the user before any deploy; use `--host ::` for the app group |
| Redirects and `Host` | FastAPI trailing-slash 307 builds `Location` from `Host` and an `http` scheme | pass 3xx unchanged, preserve `Host` and set `X-Forwarded-Proto`/`-Host` |
| Compression | Double gzip, or caching a gzip body without `Vary: Accept-Encoding` | pass `Accept-Encoding` and `Content-Encoding` through; cache keyed on encoding; never re-encode |
| Memory and process model (Option A) | one crash must restart the whole machine; 2 GB hosts the pipeline-loaded Python RSS (unrecorded) | supervisor exits the container when either process dies; record RSS first |
| Observability | no p95 baseline and no request ids exist | measure before building, section 9.4 |
| Logging | a Rust panic, `Debug` print of a request, or a trace span with headers can leak `X-OpenAI-Key` | never log headers or bodies; port the regex; test with a synthetic key in every log path |
| Documentation drift | DEPLOY.md and PRODUCTION.md claim blue-green; Dockerfile comment overstates redaction | correct in the same slice that changes deployment |

### 9.3 Decisions to put to the user (candidate entries for `docs/handoffs/PENDING-APPROVALS.md`)

1. Topology: Option A (same container) or Option B (separate `gateway` process group). Recommendation: B, because it is the only way to meet "blue-green deploy" for the new component, and it leaves the volume-bound app group on `rolling`.
2. Who mints sessions: the gateway (recommended, needs the shared secret and an unchanged cookie format) or Python (the gateway only reads `Set-Cookie`).
3. Quota ownership: keep in Python for Phase 2 (recommended); consider moving to the gateway only with a reconciliation design for refunds.
4. Native quotes: proxy-plus-cache first (recommended) versus a Rust Yahoo client. The second adds a dependence on an unofficial provider in a second place.
5. Per-IP limit thresholds, and whether to enable enforcement or only log in the first release.
6. Effective `REQUIRE_USER_KEY` and `OPENAI_API_KEY` presence in production (needs a read-only check by the user), because it sets the urgency of per-IP limits.
7. New crates (candidate set: axum, tokio, hyper, hyper-util, tower, tower-http without compression/timeout on SSE, reqwest or hyper client, hmac, sha2, subtle, getrandom, tracing, a single-flight cache such as moka, a limiter such as governor). Fetching them needs crates.io access, which this worker was not allowed to use.
8. Any `fly deploy`, config change, or secret access is gated; nothing in this inventory authorizes one.

### 9.4 Evidence plan for "p95 latency measured before and after"

Measure on one host, same demo-mode upstream, so the only variable is the gateway; no production calls and no spend.

1. Harness (new, not yet written): a small script using `httpx` (already in the venv) that records p50, p95, p99, error rate, and for SSE the time to headers, time to first `status` frame, time to `done`, and the gaps between frames.
2. Scenarios: (a) read mix at concurrency 1, 8, 32 with keep-alive: `/api/runtime`, `/api/symbols` (with and without `If-None-Match`), `/api/companies/AAPL/overview`, `/api/filings/recent`, `/api/market/AAPL/quote`, `/api/calendar`; (b) `/api/companies/AAPL/financials` large body with and without `Accept-Encoding: gzip`; (c) demo `POST /api/answers` end to end; (d) a fake slow upstream for keepalive spacing at 15 s and for mid-stream client disconnect; (e) static `/` and one hashed asset.
3. "Before": harness direct to uvicorn (`make demo-api`, port 8530). "After": same harness through the gateway to the same uvicorn. Record host, commit, date, Python and Rust versions, and cache state. Use `/usr/sbin/ab` only as a cross-check for GET.
4. Claims: only relative before/after on the same host, per the project rule on comparative claims. Fly-side numbers (cold start, RSS, start-to-healthy) are gated on user approval and `fly ssh`.

### 9.5 Suggested slice order

1. Fake-upstream SSE test bed plus the `--base-url` contract test mode (no gateway behaviour yet).
2. Pure proxy gateway (all routes), `/api/health/live`, request ids, redaction, timeouts, body cap; contract tests green; p95 "pass-through overhead" measured.
3. Sessions (cookie parity with golden vectors) and additive rate limits.
4. Edge caches for quotes, filings and events with single-flight and ETag pass-through.
5. Deploy preparation: Dockerfile build stage, `fly.toml` variant for Option B, rollback runbook with the v68 image tag (all unapplied, gated).
6. Optional: static serving; native quote fetcher behind a flag.
