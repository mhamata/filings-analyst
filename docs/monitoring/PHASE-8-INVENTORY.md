# Phase 8 inventory: monitoring and alerts (scout, 2026-10-15, read-only)

Target (SESSION-3-BRIEF.md line 27): persistent watchlists and alert rules; delivery measured (filing accepted -> alert shown); status page and SLOs; cost per user tracked.
Line numbers are from branch build/session-3 at 9c5ec9f. Nothing below was run against production.

## Summary

| Need | State |
|---|---|
| Discovery of new filings | Exists: watcher polls EDGAR submissions JSON per company, 900 s |
| Acceptance timestamp | Exists: filings.acceptance_datetime (sql/010), set at discovery |
| Ingest timestamp | Exists: filings.ingested_at (sql/001:25), set at ingest end |
| Freshness report (accepted -> indexed) | Exists: fa.operations freshness CLI/snapshot, 8-K 60 min, 10-Q/10-K 24 h |
| 8-K item classification | Only "has Item 2.02" gate. No 5.02/7.01/8.01 classifier |
| Guidance change / estimate revisions | None |
| Watchlists | Browser localStorage only (zustand). No server table |
| Alert rules | Exist, browser localStorage only, polled by the open tab every 120 s. No server evaluation |
| Push/notification | None (no SSE besides answers, no Notification API, no email) |
| Status page / metrics endpoint | None. Only /api/health/live and /ready, plus CLI `fa.operations health|freshness` |
| Cost per user | Per payer-hash per day in session_usage, answers only. No report, no accounts |
| Delivery latency (accepted -> alert shown) | Not measured. Only accepted -> ingested exists |

## 1. Watcher

- Entry: `fa/watcher.py` (1159 lines). `main` at 1106, `--poll` flag 1080, poll loop sleeps via `stop.wait(remaining)` at 1154-1155, `run_once` 972-1042 (discovery then `process_jobs`). Default poll seconds `DEFAULT_POLL_SECONDS`, floor `MIN_POLL_SECONDS` (`_poll_seconds` 1063).
- Discovery: `discover_filings` (369-504) calls `client.iter_filings(cik, WATCH_FORMS, since=...)`. `WATCH_FORMS = {"10-K","10-Q","8-K"}` (50). `iter_filings` (fa/edgar_client.py 376-400) reads the per-company submissions JSON (`submissions()` 363, `/submissions/CIK##########.json` plus overflow pages), not the EDGAR Atom/RSS or daily index. It copies `acceptanceDateTime` (parsed at 54) and `items` (399).
- Eligibility: `_is_eligible_filing` (134-138): 8-K only if `"2.02"` is in items. Other 8-Ks never get registered by the watcher.
- Watched set: `_watched_companies` (160-181): companies with a `console.view` operation_event in `WATCHER_ACTIVE_DAYS` (default 7, config.py 191); if no view events at all, every company. This is a polling-per-company design (501 companies x 1 submissions fetch per pass), so 900 s is also the worst-case discovery latency floor.
- Records: `register_filing(connection, cik, filing)` (fa/ingest.py 262-285) inserts pending row with `acceptance_datetime`; backfills it if null. Discovery owns the first durable acceptance record (watcher.py 399-401). Ingest completion sets `status='ingested', ingested_at=now()` (fa/ingest.py 410). Event `watcher.job_enqueued` carries the acceptance time (watcher.py 484-501) into `operation_events`. Corpus version advances per discovery batch (460-471).
- Production: `fly.toml` `[processes] watcher = "python -m fa.watcher --poll --poll-seconds 900 --max-jobs 100"` (fly.toml 17-18); separate Fly process group (own machine plus stopped standby per docs/PRODUCTION.md 18-20). BUT fly.toml sets `WATCHER_ENABLED = "0"` (env block) and PUBLIC_INGEST_FILING_LIMIT 0, so as checked in the watcher refuses to run (run_once 985-ish, main 1110) unless forced. docs/PRODUCTION.md line 30 says `WATCHER_ENABLED=1` as posture; the two disagree. Verify live state before relying on it. Dockerfile CMD (117) is uvicorn only; the watcher gets its command from fly.toml.
- FA_INGEST: NOT routed through discovery. `fa/ingest_backend.py` (ENV_VAR 57, STAGES_VAR 58, `ingest_backend` stage call at ~281) selects engine per ingest stage (flatten/split/etc.), used from `fa/ingest.py` 352 and `fa/facts.py` 323. `discover_filings` is pure Python + `EdgarClient`; the watcher reaches Rust only indirectly through `ingest_ticker`. Rust has no discovery code (rust/fa-ingest*, fa-core*).

## 2. 8-K detection, guidance, revisions

- Only classifier: the `"2.02" in items` substring test at watcher.py 138, fa/ingest.py 295, SQL `items like '%2.02%'` at ingest.py 476 and 572, and fa/coverage.py 51-69 (Item 2.02 assigned to a period). `items` text is stored in `filings.items` but there is no parser to item list, and no code for 5.02, 7.01, 8.01, 1.01, 4.02.
- fa/parse.py has `split_items` (imported ingest.py 44) which splits 10-K/10-Q sections, not 8-K item lists for classification.
- Guidance: no "guidance change" detector. Related only: api/services/calendar_announcements.py (_CHANGE regex 37: detects date postponement/rescheduling of earnings announcements), fa/findings.py (descriptive findings), web terminal window `GUID.tsx` (guidance display of text). `fa/earnings.py`, `fa/peer_earnings.py`, `pr_facts` table (press-release facts with reconciliation) hold reported results, not forward guidance.
- Estimate revisions: none in code or schema (expected; phase 4 gate G3 blocks consensus data). Alert kinds that exist today (web/src/features/alerts/models.ts 3-9): filing, risk_change, keyword, insider_sale, insider_purchase. No 8-K-item, guidance or revision kinds.

## 3. Watchlists and alert rules

- Server: api/watchlist_schemas.py (69 lines: WatchlistQuote, WatchlistRow, WatchlistOut, WatchlistFiling with acceptance_datetime/ingested_at/freshness_state, WatchlistFeedOut). Routes api/routes/watchlist.py (24 lines): `GET /api/watchlist?tickers=` (18) and `GET /api/watchlist/feed?tickers=` (23); tickers are passed by the client in the query string (max 259 chars). Service api/services/watchlist.py: `_read_feed` (143) SQL selects accession, form, status, `acceptance_datetime`, `ingested_at` from filings; `_filing` (175-183) calls `operations.filing_freshness`; up to 40 latest filings (`MAX_FILINGS`). Server is stateless: no watchlist table, no user table.
- Storage of the list: browser. `web/src/state/store.ts` 18 (default `["AAPL","MSFT","NVDA","HOOD","TSLA"]`), `watch`/`unwatch` 81-83, persisted via `web/src/lib/preferenceStorage.ts` (localStorage workspace preferences).
- UI: classic `web/src/features/watchlist/{WatchlistRows,WatchlistFeed,useWatchlist,models}.ts(x)`; useWatchlist polls every 120 s while visible (useWatchlist.ts 49). Terminal: `web/src/terminal/windows/QM.tsx` (Watchlist monitor, catalog.ts 46, "Prices, print dates, alerts"), N.tsx, data in dataB.ts.
- Alert rules DO exist, client-only: `web/src/features/alerts/` (AlertsPane.tsx 63 lines, models.ts, monitor.ts, sources.ts, store.ts 213). Rule = {ticker, kind, keyword, enabled, baseline, seen[], notices[]}, limits RULE_LIMIT 12, SEEN_LIMIT 4000, NOTICE_LIMIT 50. Storage key prefix `fa-alert-rule-v1:` in localStorage with per-record merge, deletion tombstones, Web Locks (`filings-analyst-alert-storage`, `filings-analyst-alert-checks`). Evaluation: `useAlertMonitoring` in monitor.ts re-checks every 120 s from the open tab, 3 rules concurrent, 25 s timeout; `observeAlert` (sources.ts) calls existing GET endpoints (company filings, `/changes`, activity insiders) and diffs identities against the saved baseline. Notices are only shown in-app. Consequence: nothing is evaluated when no tab is open; no cross-device; no server record that an alert was ever shown. Design caveat in source: filings list can be cached 30 minutes upstream (sources.ts note) so a 2-minute check is not a freshness guarantee.
- DECISIONS-v1.2.md lines 561-695 state explicitly: no account sync, server backup, team access or background monitoring yet. A server-side watchlist/rules store is therefore a decision change (record in DECISIONS).

## 4. Calendars

- Earnings: api/calendar_schemas.py (178), api/earnings_schemas.py (166), api/reported_earnings_schemas.py; routes `GET /api/calendar` (api/routes/calendar.py 12), `GET /api/calendar/earnings/reported` (routes/reported_earnings.py 13). Services: calendar.py, calendar_sources.py, calendar_earnings.py (+ _worker), calendar_announcements.py (indexed 8-K/IR announcements corroborating release dates, _CHANGE regex flags postponements), calendar_company_ir.py, calendar_extra_sources.py, calendar_cache.py, peer_earnings.py, reported_earnings.py. Event model: EarningsTime Literal (Before open/After close/Reported/Time unannounced), EarningsStatus (confirmed/expected/reported), metric evidence with fact-level sources.
- Economic: `GET /api/calendar/economic/releases`, `/sources/{capture_id}[/original]` (routes/economic_releases.py 18, 45, 53), mentions (economic_mentions.py). Many per-source readers (CPI, PPI, employment, retail, durable, housing, claims, FOMC, Michigan, Census) in api/services/economic_*.py with retained originals. api/services/calendar.py 42-60 holds a hard-coded demo schedule (BLS/BEA/Michigan dates, date/time/title/importance/prior).
- Web: classic `web/src/features/calendar/*` (useCalendar.ts refetch every 60 s, line 45; `savedEvents.ts` line 9 says saving is a browser bookmark and notification delivery requires server-side work that does not exist), terminal `CAL.tsx`, `ECO.tsx`, `EVT.tsx`, `EE.tsx`, `calendarHost.tsx`.
- Gateway caches these routes (rust/fa-gateway/src/cache.rs 72-84).

## 5. Notifications / push channels

- SSE exists only for answers: api/sse.py, api/streaming.py (`EventQueue`, `sse_frames`, keepalive), consumed by web/src/api/stream.ts (POST-body SSE). No events/alerts stream.
- Polling endpoints: `GET /api/companies/{ticker}/activity/{kind}` with kind news|events|insiders (api/routes/activity.py 10-13, services/activity.py, activity_sources.py; Form 4 insiders in activity_schemas.py 55). There is no global `/api/activity` feed. `GET /api/watchlist/feed` is the filings feed. `/api/console/view` (routes/console.py 17) POST records views (drives watcher attention).
- Browser Notification API: no use (grep of web/src: none). Email: none in fa/ or api/. Service workers: none found.
- Bookmarks: web/src/features/activity/bookmarks.ts (localStorage).

## 6. Status and SLOs

- Health: `GET /api/health/live` (api/routes/health.py 12-15, async, platform check, fly.toml 88-93 and Dockerfile HEALTHCHECK 110) and `GET /api/health/ready` (17-35; returns ready/code/message/warnings/details from `backend.readiness()`). Gateway can answer live natively (`GATEWAY_NATIVE_HEALTH`, rust/fa-gateway/src/config.rs 164, health.rs). No /healthz, /readyz or /metrics path exists; no Prometheus.
- Operator tooling: `python -m fa.operations health|freshness` (fa/operations.py main 584-596; `health_snapshot` 499, `serving_readiness_snapshot` 413, `freshness_snapshot` 172, `filing_freshness` 136). View `corpus_health` (sql/003). Events table `operation_events` (`record_event` 322; 5 call sites).
- SLO text: docs/DECISIONS-v1.2.md section 4 (162-173): 8-K target 60 min, 10-Q/10-K 24 h, measured from SEC `acceptanceDateTime` to completed ingestion; report gives considered, measured, within-target, breached, unmeasured, p50, p95, max; missing/negative stay "unmeasured". Constants: fa/operations.py 17-20 (`FRESHNESS_TARGET_MINUTES`, lookback 30 d, limit 200). Section 5 (175-202): bounded semaphore and queue, per-session daily question accounting, token usage, per-node and first-token timing, operator daily spend ceiling with DB-lock reservation. docs/PRODUCTION.md has topology/posture but no explicit availability SLO or error budget (grep for "SLO" found none); DEPLOY.md references freshness workflows.
- Status page: none. Nothing public-facing; nothing aggregates uptime.
- Important mismatch for the alerts SLO: the 60 min 8-K target covers acceptance -> indexed, not -> alert shown, and the watcher's poll (900 s) plus per-company submissions JSON lag (SEC publishes submissions after dissemination) set the floor.

## 7. Cost tracking

- `session_usage` (sql/003 103-111): PK (session_id, window_start); question_count, token_count, cost_usd, updated_at. sql/005: index `session_usage_daily_spend (window_start) include (cost_usd)`; session_id is a non-reversible SHA-256 payer identity (never a raw key). Writes in fa/pipeline.py: reserve+upsert 455-473 (`_OPERATOR_SPEND_LOCK` 66; `_maximum_answer_cost_usd` 402), settlement updates 616 and 639. Operator daily ceiling `OPERATOR_DAILY_SPEND_LIMIT_USD` (fa/config.py 121, 205); token prices from fly.toml env (GEN_/FAST_/EMBED_ per million, WEB_SEARCH_COST_PER_CALL_USD).
- Per query: `queries.usage` jsonb (sql/003 52; constraints sql/008 126-141); answer payload has `usage` and `cost_usd` (api/schemas.py 515-516; services/answers.py 54, 71-78, 157).
- Ingestion spend: fa/ingestion_budget.py (embedding-input ledger, INGEST_MAX_USD), fa/tier2_budget.py, fa/model_budget.py (conservative spend retention). Web enrichment cost per card measured in fly.toml comments.
- Gaps: no per-user identity (api/session.py 48-49 has `user_id: str|None` and `plan="free"` fields on Identity but no accounts), no report/dashboard/API over session_usage, nothing attributes watcher/ingest/alert-evaluation cost to a user, and BYOK sessions are hashed by key so cost is per key not per person.

## 8. Delivery measurement

- Existing: accepted -> ingested only. Columns: `filings.acceptance_datetime timestamptz` (sql/010_freshness_telemetry.sql, comment: null means unmeasured), `filings.ingested_at timestamptz` (sql/001:25), index on `(ingested_at desc, form)` (sql/010 11). No discovered_at or created_at column on filings (checked sql/001); discovery time exists only as the `operation_events` `watcher.job_enqueued` row. Alert-shown time: nowhere (client only).
- Docs: DECISIONS-v1.2.md 162-173, BUILD-STATUS.md 73 and 151 (commit b6fa750 "Acceptance-time freshness measurement"), DEPLOY.md freshness workflow. docs/INGESTION-RECOVERY*.md/json are recovery manifests for failed skipped filings (LULU pilots), not latency reports. No recorded production latency report found in docs.
- To measure accepted -> alert shown, three timestamps are missing: discovered_at (watcher), alert_created_at (server evaluation), and alert_shown_at (client beacon / inbox read). Needs a server-side alert_events table.

## 9. Gateway (rust/fa-gateway)

- A reverse proxy with: request ids, access log (access_log.rs), body cap, client ip, limits, session cookie handling (session.rs), edge cache for six GET routes (cache.rs 72-84: quote, /api/filings/recent, company filings, /api/calendar, reported earnings, economic releases/mentions), drain, native `/api/health/live`. It does not serve events or activity endpoints, has no event/alert routes, and tests include `sse_invariants.rs` (answer stream passthrough only). Relevance to alerts: any new alert/inbox endpoint must pass its routing and must stay out of the edge cache (route.rs/cache.rs classify allow-list); /api/filings/recent and company filings are cached, which adds to alert-visible latency (check TTLs in cache.rs).

## Recommendations for the Phase 8 plan (not done)

1. Decide and record (DECISIONS) the move from browser-only to server-side watchlists/rules; needs an identity story (cookie session only today, no accounts). Tables: watchlists, alert_rules, alert_events (accepted_at, discovered_at, created_at, delivered_at, read_at).
2. Add an 8-K item parser (items string -> list) and kinds 5.02/7.01/8.01/2.02, widening the `_is_eligible_filing` gate deliberately (it feeds ingest cost); guidance and revisions stay out until G3.
3. Evaluate rules in the watcher pass (after register_filing), not in the browser; reuse `operation_events` or new table.
4. Delivery metric: extend freshness_snapshot style (p50/p95 by form) with accepted -> alert created -> alert shown.
5. Status page: expose a public read-only JSON/HTML status from health_snapshot + freshness_snapshot; add real /metrics or log-derived SLOs; write an explicit SLO into docs/PRODUCTION.md.
6. Cost per user: report over session_usage plus attribution for alert evaluation; accounts needed for true per-user.
7. Resolve the WATCHER_ENABLED mismatch (fly.toml "0" vs PRODUCTION.md "1") before claiming any live delivery number.
