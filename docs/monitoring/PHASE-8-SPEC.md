# Phase 8 spec: monitoring and alerts

Written 2026-10-15 by the Session 3 main loop from [the inventory](PHASE-8-INVENTORY.md) and row 8 of [the build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Shared worker facts: [SESSION-3-BRIEF](../handoffs/SESSION-3-BRIEF.md). It depends on the phase 7 research account (`fa_owner`, `WorkStore`, migration 017, [spec](../workflows/PHASE-7-SPEC.md)). Freshness targets come from DECISIONS-v1.2 §4: 8-K in 60 minutes, 10-Q and 10-K in 24 hours.

## Client outcome

An analyst keeps watchlists and sets rules on the server. Rules can fire on:
- any 8-K;
- chosen 8-K items, such as 2.02 results, 5.02 officer changes, 1.01 material agreements or 4.02 non-reliance;
- a new 10-Q or 10-K;
- a reported figure revised in a later filing;
- a saved thesis check changing its verdict.

Rules run while the app is closed. Each alert lands in an auditable inbox and says:
- which rule matched;
- which filing it was, with its SEC acceptance time;
- what changed;
- what was actually checked.

Alerts show in the browser and as desktop notifications. The time from SEC acceptance to the alert being shown is measured. A status page shows the service against written SLOs, and the operator can see cost per user.

Today, alert rules exist only in an open browser tab. They are rechecked every 120 s from GET endpoints, nothing is recorded server-side, and nothing runs when no tab is open.

## Exit evidence (row 8) and how each part is shown

| Row 8 requirement | Acceptance | Status at spec time |
|---|---|---|
| Persistent watchlists and alert rules | M1, M2 | browser-only |
| Learn about 8-Ks, guidance changes and revisions when they happen | M3 (known-event and revision replay), M4 (live run) | 8-K Item 2.02 substring only |
| Delivery measured (filing accepted → alert shown) | M4 live measurement and M3 replay, reported by `scripts/alert_delivery_report.py` | only accepted → ingested |
| Status page and SLOs | M5 | health endpoints only, no SLO |
| Cost per user tracked | M6 | `session_usage` per payer hash, no report |

**Gates.**
- Production needs G8: migrations 017 and 018 on Supabase production.
- It also needs G9: deploy, and run discovery and evaluation in production. The `watcher` process has `WATCHER_ENABLED="0"` in `fly.toml`, which contradicts `docs/PRODUCTION.md`; resolving that is part of G9.
- An external uptime probe for the availability SLO is G10 (a new service or account).

Phase 8 is complete when M1–M6 pass locally with live SEC data. It can at best be **complete except gates G8–G10**.

## Scope limits stated up front

- **Guidance.** No cited extraction of numeric guidance exists. The builder first checks `pr_facts`, `fa/earnings.py` and the GUID window's data source.
  - If cited, period-tagged guidance values exist, a `guidance_changed` rule compares the latest with the previous values.
  - Otherwise the rule kind is `guidance_disclosure`: an 8-K with Item 2.02 or 7.01. Its explanation says "may contain guidance; the guidance itself was not compared". Change detection is then recorded as open work.
- **Estimate revisions** need consensus data (gate G3) and are not built. **Revisions** here means filed figures restated in a later filing.
- **Delivery.** In-app inbox and desktop OS notifications only. Email or push to people needs a provider and contact with people, so it is not built.
- **Ingest cost.** Discovery for alerts never widens `_is_eligible_filing` and never ingests. Ingest cost is unchanged.

## Decisions

**D8.1 Tables.** Migration `sql/018_alerts.sql`, additive, owner-scoped, with `ON DELETE CASCADE` from `work_owners`.

| Table | Columns and notes |
|---|---|
| `watchlists` | `owner_id`, `watchlist_id`, `name`, `tickers text[]`, `version int` for optimistic concurrency (`409` on a stale version), `updated_at` |
| `alert_rules` | `owner_id`, `rule_id`, `ticker`, `cik`, `kind`, `params jsonb`, `status` (`active`/`paused`/`withdrawn`), `created_at`, `updated_at`, `version` |
| `alert_rule_changes` | Append-only audit of every create, edit, pause, resume and withdraw, with time and the before and after values |
| `discovered_filings` | `accession pk`, `cik`, `form`, `items text[]`, `accepted_at`, `discovered_at` (first seen), `sources text[]` (`current_feed`, `submissions`), `primary_url`. A discovery ledger independent of the corpus `filings` table, so non-ingested 8-Ks are present |
| `alert_events` | `event_id`, `owner_id`, `rule_id`, `dedupe_key` (unique with `rule_id`), `ticker`, `accession`, `form`, `items`, `accepted_at`, `discovered_at`, `created_at`, `shown_at`, `shown_channel`, `read_at`, `explanation jsonb`, `source_url` |
| `alert_runs` | `run_id`, `started_at`, `finished_at`, `cursor`, `filings_seen`, `events_created`, `sec_requests`, `errors jsonb` |
| `work_owner_payers` | `owner_id`, `payer_hash`, `day`: links an owner to the answer payer identities it used, for the cost report (D8.7) |

**D8.2 Discovery** (`fa/alerts/discovery.py`). Two sources, both deduplicated by accession, with `discovered_at` set at first sight:
1. **The EDGAR current-filings Atom feed**, polled every 60 s for forms 8-K, 10-Q and 10-K. It is one request per poll for all filers, and gives low latency. Parse accession, CIK, form and acceptance time, plus 8-K items from the entry summary when present.
2. **Per-company submissions JSON**, every 15 minutes, for CIKs with active rules. It is authoritative for `acceptanceDateTime` and `items` and fills anything the feed missed.

Further rules:
- Use the existing `EdgarClient` (`fa/edgar_client.py`) for its user agent and rate limits (DECISIONS §3).
- Any live run must point `CACHE_DIR` at a scratch directory. The main checkout's `.cache/edgar` is read-only.
- Items are parsed into a list by a pure function with tests, for example `"2.02,9.01"` → `["2.02", "9.01"]`.
- The builder verifies the live feed format with one or two real fetches and records a sample in the report.

**D8.3 Rules and evaluation** (`fa/alerts/rules.py` holds pure matching; `fa/alerts/evaluator.py` holds runs).

| Rule kind | Matches when |
|---|---|
| `filing` | A new filing of the chosen forms for the ticker |
| `8k_items` | An 8-K whose items intersect the chosen set |
| `guidance_disclosure` or `guidance_changed` | See the scope limits |
| `figure_revised` | Corpus `facts` hold a later filing's value for the same concept, unit and period that differs from an earlier filing's value. The explanation gives both filed values and both accessions, with no derived percentages |
| `thesis_check_changed` | When a new 10-Q or 10-K for the subject is ingested in the corpus, the newest saved `thesis_version` of each owner's monitored checklists is re-graded with the phase 7 grader. Any verdict that differs from the last saved `thesis_grade` fires an event, and the new grade is saved as a `thesis_grade` record |

The evaluator:
- Reads `discovered_filings`, plus corpus `facts` and `filings` for the revision and thesis kinds, after a stored cursor.
- Inserts events with `ON CONFLICT DO NOTHING` on `(rule_id, dedupe_key)`.
- Advances the cursor in the same transaction. Reruns and recovery from a missed run are therefore exact.
- Paused and withdrawn rules never produce events after the change time.
- Every event's `explanation` names the rule, the filing (form, items, accepted time, link), what matched, and the check time.
- Entry point: `python -m fa.alerts run --once | --poll`. It runs as its own loop or after the watcher's discovery when `ALERTS_ENABLED=1`. It reads `WORK_DATABASE_URL` for alert tables and `DATABASE_URL`, read-only, for corpus facts.

**D8.4 Inbox and rule endpoints.** All require the owner (`401` otherwise). Other owners' ids return `404`. POSTs carry the CSRF header. Nothing is edge-cached: add these routes to the gateway's uncached classification if it has an allowlist.

| Endpoint | Behaviour |
|---|---|
| `GET /api/alerts/inbox?status=unseen\|unread\|all&limit&cursor` | `{events: [{event_id, rule_id, kind, ticker, title, body, accession, form, items, accepted_at, discovered_at, created_at, shown_at, read_at, source_url, explanation}]}`, newest first. `title` and `body` are plain text, which the desktop notifier (phase 6 D6.5) shows as-is |
| `POST /api/alerts/events/{id}/shown` `{channel: "web"\|"os"}` | Records the **first** `shown_at` and channel only |
| `POST /api/alerts/events/{id}/read` | Records `read_at` |
| `GET/POST /api/alerts/rules`, `POST /api/alerts/rules/{id}/pause\|resume\|withdraw`, `GET/PUT /api/alerts/watchlists[/{id}]` | Rule and watchlist management, with versions and audit |

**D8.5 Web** (built after the server).
- A terminal `ALRT` window (inbox plus rules) and a classic alerts pane, both on the server inbox when an owner exists.
- Existing local rules keep working without an owner. "Move my rules to my research account" is an explicit action.
- The inbox polls every 60 s while open. It records `shown` (channel `web`) when an event row is first rendered while the page is visible.
- A public `/status` page (D8.6).

**D8.6 Status and SLOs.**
- `GET /api/status` is public, without session or owner, and cacheable for 30 s. Each component reports `{state, measured_at, value, target}`. Components:
  - API.
  - Database ping.
  - Corpus freshness p50/p95 against the §4 targets, from `fa.operations` `freshness_snapshot`.
  - Watcher last run age.
  - Alert evaluator last run age and cursor lag.
  - Alert delivery p95 over 24 hours, split into accepted → created and created → shown.
  - Answer runtime capacity, from the existing readiness data.
- Unmeasured values say "unmeasured" and are never invented.
- `docs/monitoring/SLO.md` writes the targets, their measurement source, the window and the error budget:
  - Freshness, per §4.
  - Alert creation: accepted → created p95 ≤ 10 minutes with the 60 s feed.
  - Alert display: created → shown p95 ≤ 2 minutes while an inbox or the desktop app is open.
  - Evaluator run age < 5 minutes.
  - API availability 99.5% monthly. This one is measured only by an external probe (G10) and is marked unmeasured until then.

**D8.7 Cost per user.**
- `scripts/cost_report.py --from --to [--json]` reports per owner per day:
  - answer questions, tokens and cost, from `session_usage` joined through `work_owner_payers`;
  - alert work: SEC requests and evaluation time, attributed by each owner's share of matched rules in a run;
  - stored record characters.
- Payers not linked to any owner are reported as one "no research account" group.
- `work_owner_payers` is written by a small best-effort dependency on the answer route when a valid owner cookie is present. It must not change the spend reservation or settlement code in `fa/pipeline.py`. A failure to record the link never fails the answer.
- The report runs against the local disposable database with synthetic usage in tests. Production numbers come after G9.

## Acceptance checks

| Id | Check |
|---|---|
| M1 | Watchlists and rules: owner-scoped CRUD, version conflicts, append-only audit, pause/resume/withdraw, `404` across owners, CSRF on POSTs, and deletion with the owner (cascade). Tested on the memory and disposable-Postgres stores |
| M2 | Evaluation while no client is connected: the evaluator runs from the CLI with no web session and creates events that the inbox later returns |
| M3 | **Replay.** <br>(a) Known events: take every 8-K, 10-Q and 10-K in the corpus `filings` table for 20 issuers over a 90-day window, feed them through discovery and evaluation as if live, and require 0 missed and 0 duplicates. A second run over the same window creates 0 events. Pausing a rule mid-replay stops its later events. <br>(b) Revisions: the S4.9 recasts (KMB, COHR, D, GE, CVS) each fire `figure_revised` with both filed values and both accessions; record false positives on a control set. <br>(c) Missed-run recovery: a stopped evaluator restarted later creates exactly the skipped events |
| M4 | **Live.** Run discovery and evaluation locally against SEC for at least 2 hours during US market hours, with an `8k_items` or `filing` rule on the 501-company universe and the web inbox open in a headless browser. Report accepted → discovered → created → shown p50/p95/max by form, plus unmeasured counts, from `scripts/alert_delivery_report.py`. Also check the desktop notifier against this local server if the phase 6 build is available |
| M5 | `/api/status` contract tests (unmeasured stays unmeasured); `/status` page renders in Playwright; `docs/monitoring/SLO.md` written |
| M6 | Cost report on synthetic data: owner attribution, an unlinked group, alert work shares; the answer path still passes its existing spend tests unchanged |
