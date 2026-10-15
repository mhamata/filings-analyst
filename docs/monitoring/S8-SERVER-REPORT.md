# S8 server report: monitoring and alerts (phase 8, server side)

Started 2026-10-15 by the phase 8 server builder on `build/session-3`. Spec: [PHASE-8-SPEC](PHASE-8-SPEC.md). This report states what is planned, implemented, verified and deployed separately. Nothing here was deployed or run against production.

## 1. Findings before building

### Guidance: `guidance_disclosure`, not `guidance_changed`

No cited, period-tagged guidance values exist anywhere in the code or corpus:

| Source checked | What it holds |
|---|---|
| `pr_facts` (sql/001:80, sql/003:35-46) and its extractor `fa/tier2.py` (prompt at 30-50) | Reported results only. The extraction prompt asks for "reported financial facts", restricted to `fa.facts.METRICS`, with the release's own period wording. There is no forward-period or range field. |
| `fa/earnings.py`, `fa/peer_earnings.py` | No mention of guidance. |
| GUID window, `web/src/terminal/windows/GUID.tsx` lines 1-25 | Full-text search for "guidance" in 8-K Exhibit 99 passages. It states that no source extracts guidance ranges, midpoints or outcomes. |
| `api/services/calendar_announcements.py` | A regex for postponed or rescheduled earnings dates, not guidance values. |

Decision, per the spec's scope limit: the rule kind is **`guidance_disclosure`**. It fires on an 8-K or 8-K/A that lists Item 2.02 or 7.01. Every event's body and explanation say the filing "may contain guidance; the guidance itself was not compared". **Open work:** change detection for guidance needs a cited guidance extractor, with a range, midpoint, period and source span. That is a new extraction slice; it is not built here.

### `figure_revised`: corpus facts are stored per accession

`facts` (sql/001:61-77) keeps one row per `(cik, taxonomy, concept, unit, start_date, end_date, accession)`. It is loaded from SEC companyfacts by `fa.facts.load_companyfacts` (called from `fa/ingest.py:452`). Every filing that tagged a value for a period keeps its own row, with `form` and `filed`. A revision is therefore observable directly: a later accession's value for the same concept, unit and period differs from the latest earlier-filed value.

- The facts table has no load timestamp, so the live cursor is `facts.id` (a bigserial assigned at insert). The first run starts at the corpus's current maximum id, so history is never reported as new.
- The S4.9 rule decides which 8-K rows are the issuer's own restatements. `fa.facts.issuer_restatement_ids` admits them, and only admitted 8-K rows are compared, on both sides. Proxy statements and other forms are excluded.
- Concepts compared by default are every us-gaap concept that a metric (`fa.facts.METRICS`) or a statement line (`fa.statements.LINE_ITEMS`, with fallbacks) reads: 125 concepts, so a revision is one the product would show. A rule may name its own list (up to 40). The first version used the metric concepts only, and the M3 replay showed it missed COHR's recast. COHR's recast corrects `DepreciationAndAmortization`, which is a statement line but not a metric.
- Values are compared as exact numerics. No percentage is derived. Both filed values and both accessions are given.

### Live feed format (2 + 1 SEC requests, 2026-10-15 17:32 UTC)

The live format was checked with `EdgarClient`, the `SEC_USER_AGENT` from the main checkout's `.env`, and `CACHE_DIR` set to a scratch directory. Three requests were made in total.

1. `GET /cgi-bin/browse-edgar?action=getcurrent&type=8-K&count=100&output=atom` returned 100 entries: 98 `8-K` and 2 `8-K/A`, so the type filter is a prefix match. All roles were `(Filer)`. A filing with co-registrants appears once per filer (0001193125-26-422595 appears for GM Financial Trust 2026-4 and for AFS SenSub). The 100 entries covered about 20 hours. A sample entry:
   ```xml
   <title>8-K - WESTAMERICA BANCORPORATION (0000311094) (Filer)</title>
   <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/311094/000117184326006660/0001171843-26-006660-index.htm"/>
   <summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; 2026-10-15 &lt;b&gt;AccNo:&lt;/b&gt; 0001171843-26-006660 &lt;b&gt;Size:&lt;/b&gt; 713 KB
   &lt;br&gt;Item 2.02: Results of Operations and Financial Condition
   &lt;br&gt;Item 9.01: Financial Statements and Exhibits </summary>
   <updated>2026-10-15T13:27:28-04:00</updated>
   <category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
   <id>urn:tag:sec.gov,2008:accession-number=0001171843-26-006660</id>
   ```
2. `type=10-K` returned 19 entries (16 `10-K`, 2 `10-K/A`, 1 `10-KT`) covering 2026-10-09 to 2026-10-15. The feed holds only a few days.
3. `data.sec.gov/submissions/CIK0000311094.json` gave `acceptanceDateTime` `2026-10-15T17:27:28.000Z` for the same accession, with items `2.02,9.01`. The feed's `<updated>` time (13:27:28-04:00) is therefore the SEC acceptance time, and the submissions `Z` value is true UTC.

Design consequences:
- Discovery makes one feed request per form prefix (8-K, 10-Q, 10-K), so 3 requests per 60 s poll for all filers.
- Items are taken only from `Item N.NN` lines in the summary, so the `Size:` text is never read as an item.
- Co-registrant CIKs are merged into `discovered_filings.ciks`.
- The submissions sweep reads `submissions/CIK##########.json` directly with a 60 s TTL. `EdgarClient.submissions` caches for an hour, which would defeat a 15-minute sweep. It records only filings from the last 3 days, so adding a rule never floods the ledger with history.
- A DTD in the response is refused, which keeps entity expansion out because `defusedxml` is not installed.

### Gateway

`rust/fa-gateway/src/cache.rs` caches only an explicit allowlist of 7 GET routes (`CachedRoute::ALL`: quote, filings feed, company filings, calendar, reported earnings, economic releases, economic mentions). `/api/alerts/**` and `/api/status` are not in it, so they are never edge-cached. **The gateway was left unchanged.** `/api/status` sets its own `Cache-Control: public, max-age=30` for browsers and any CDN.

## 2. Status by acceptance check (2026-10-15)

| Id | Status | Evidence |
|---|---|---|
| M1 watchlists and rules | **Verified locally** | One store contract runs on memory and on Postgres (`tests/test_alerts_store.py`, 24 cases on each backend). It covers owner-scoped CRUD, a `409` on a stale version, the append-only audit (the trigger rejects UPDATE and direct DELETE), pause/resume/withdraw (withdraw is terminal), `404` across owners and malformed ids, inbox paging and quotas. Over HTTP: `tests/test_alerts_api.py` (23, memory, real app: `401` without an owner, `403` without CSRF, `no-store` on success and error) and `tests/integration/test_alerts_api_database.py` (Postgres). There, deleting the research account through `DELETE /api/work/owner` removes rules, audit and watchlists by cascade |
| M2 evaluation with no client | **Verified locally** | `python -m fa.alerts run --once --no-discovery --no-corpus` runs with no web session, and its event is returned by `GET /api/alerts/inbox` and marked shown (`test_the_cli_creates_events_with_no_web_session_that_the_inbox_returns`) |
| M3 replay | **Verified locally** | [S8.3-REPLAY-REPORT](S8.3-REPLAY-REPORT.md): (a) 135/135 events, 0 missed, 0 duplicates, 0 on the second pass, the pause holds. (b) All 7 recast accessions of KMB, COHR, D, GE and CVS fire with both values and accessions. The control set has 0 false positives after the rounding guard. (c) 93/93 skipped events recovered after downtime and a crash |
| M4 live run | **Not run** (the main loop schedules it) | The command is below. Discovery was checked live with 3 SEC requests (section 1) |
| M5 status and SLOs | **Server part verified** | `tests/test_status_api.py` (24): public, `Cache-Control: public, max-age=30`, no `Set-Cookie`, the contract fields, unmeasured stays `"unmeasured"` with `measured_at: null`, and breach states. `tests/integration/test_alerts_reports_database.py` reads the alert components from Postgres. [SLO.md](SLO.md) is written. The `/status` web page and its Playwright check belong to the web builder |
| M6 cost per user | **Verified on synthetic data** | `tests/test_cost_report.py` (10): owner attribution, the no-account group, an even split for a shared payer, alert work shares, unattributed runs, stored characters and totals. `tests/integration/test_alerts_reports_database.py` runs `scripts/cost_report.py` against Postgres. `tests/integration/test_alerts_api_database.py` shows that an answer request with an owner cookie writes the link, and that one without the cookie writes none, and that the payer identity equals `fa.pipeline._usage_identity`. The answer-path tests pass unchanged (full suite below) |

Phase 8 server side is **complete except M4 (scheduled) and gates G8–G10**. The web inbox, the `ALRT` window, the `/status` page and the desktop notifier hookup belong to the other builders.

## 3. Endpoints (JSON contracts for the web builder)

All `/api/alerts/**` routes:
- require the research account (`fa_owner` cookie from phase 7). Without it they return `401 {"error":{"code":"no_owner",…}}`; with the work store disabled, `503 work_store_disabled`;
- answer another owner's id, or a malformed id, with `404 not_found` (a non-UUID path id is a `422` from validation);
- need `X-Requested-With: filings-analyst` on POST and PUT (`403 csrf`), and pass the write limiter (`429 rate_limited`);
- send `Cache-Control: no-store` on every response.

Errors use `{"error": {"code", "message"}}`. Codes are `invalid_alert_request` (422), `version_conflict` (409), `alert_quota` (413, 200 rules or 50 watchlists per account) and `not_found` (404). Times are ISO 8601 UTC with `Z`.

| Endpoint | Request | Response |
|---|---|---|
| `GET /api/alerts/inbox?status=unseen\|unread\|all&limit=1..200&cursor=` | — | `{events: [Event], next_cursor: string\|null, durable: bool}`, newest first. `unseen` means `shown_at` is null; `unread` means `read_at` is null |
| `POST /api/alerts/events/{event_id}/shown` | `{channel: "web"\|"os"}` | `Event`. Only the **first** `shown_at` and channel are kept; later calls return the event unchanged |
| `POST /api/alerts/events/{event_id}/read` | no body | `Event`, with the first `read_at` kept |
| `GET /api/alerts/rules` | — | `{rules: [Rule], durable: bool}`, newest first |
| `POST /api/alerts/rules` | `{ticker, kind, params}` | `201 Rule`. The CIK is resolved from the SEC ticker directory (demo: the demo companies) |
| `PUT /api/alerts/rules/{rule_id}` | `{version, params}` | `Rule` with `version+1`; `409` if stale or withdrawn |
| `POST /api/alerts/rules/{rule_id}/pause\|resume\|withdraw` | optional `{version}` | `Rule`; `409` on a stale version or an invalid transition (withdrawn is final) |
| `GET /api/alerts/rules/{rule_id}/changes` | — | `{changes: [{change_id, rule_id, action: create\|edit\|pause\|resume\|withdraw, changed_at, before, after}]}` |
| `GET /api/alerts/watchlists` | — | `{watchlists: [Watchlist], durable}` |
| `GET /api/alerts/watchlists/{watchlist_id}` | — | `Watchlist` |
| `PUT /api/alerts/watchlists/{watchlist_id}` (client-minted UUID) | `{name (1–80), tickers (≤200), version: null\|0 to create, else the version read}` | `Watchlist`; `409` on a stale version |
| `GET /api/status` (public, no session or owner) | — | `{generated_at, mode: live\|demo\|unavailable, overall: ok\|degraded, slo_document, components: {name: {state, measured_at, value, target, detail}}}`, with `Cache-Control: public, max-age=30` and no `Set-Cookie` |

**Event** fields: `event_id`, `rule_id`, `kind`, `ticker`, `title`, `body`, `accession`, `form`, `items[]`, `accepted_at`, `discovered_at`, `created_at`, `shown_at`, `shown_channel`, `read_at`, `source_url`, and `explanation`.
- `title` and `body` are plain text, for example `"AAPL 8-K: Item 2.02 Results of Operations and Financial Condition"`. The desktop notifier can show them as-is.
- `explanation` is `{rule: {rule_id, kind, ticker, label, params}, filing: {accession, form, items, accepted_at, discovered_at, company, url, sources}, matched: {...kind-specific}, checked: "what was compared", checked_at}`.
- `matched` by kind:
  - `8k_items`: `{items_matched, items_watched}`.
  - `filing`: `{form, forms_watched}`.
  - `guidance_disclosure`: `{items_matched, not_checked: "may contain guidance; the guidance itself was not compared"}`.
  - `figure_revised`: `{revisions: [{concept, unit, period_start, period_end, previous: {value, accession, form, filed}, revised: {...}}], revision_count, truncated}`, with values as filed strings and no percentages.
  - `thesis_check_changed`: `{changes: [{id, metric, previous_verdict, verdict, value, unit, period_end, accession, form, filed_at, evidence_id, reason}], thesis_version_id, previous_grade_id, new_grade_id}`.

**Rule** fields: `rule_id`, `ticker`, `cik`, `kind`, `params`, `status` (`active`\|`paused`\|`withdrawn`), `effective_from`, `created_at`, `updated_at`, `version`. Filings accepted before `effective_from` never match, so a new rule does not fire on history.

| `kind` | `params` |
|---|---|
| `filing` | `{forms: ["8-K"\|"10-Q"\|"10-K", …], include_amendments: true}`. The default forms are 10-Q and 10-K |
| `8k_items` | `{items: ["2.02", "5.02", …]}`, valid Form 8-K item numbers only |
| `guidance_disclosure` | `{}` |
| `figure_revised` | `{}` (125 default concepts) or `{concepts: [≤40 us-gaap names]}` |
| `thesis_check_changed` | `{thesis_lineage_id: "<saved thesis_version lineage id>"}` |

**Watchlist** fields: `watchlist_id`, `name`, `tickers[]` (upper-case, deduplicated), `version`, `created_at`, `updated_at`.

**Status components**, in order: `api`, `api_availability` (always `unmeasured` until G10), `database`, `freshness_8k`, `freshness_periodic`, `watcher`, `alert_evaluator`, `alert_cursor_lag`, `alert_creation`, `alert_display`, `answer_capacity`.
- States are `ok`, `breached`, `saturated`, `unavailable` and `unmeasured`.
- An `unmeasured` or `unavailable` component always has `value: "unmeasured"` and `measured_at: null`.
- Targets are in [SLO.md](SLO.md).

## 4. Running it

The worker needs no web session. `WORK_DATABASE_URL` holds the alert tables; `DATABASE_URL` is the corpus and is only read.

```bash
python -m fa.alerts migrate              # sql/work/017 + 018 on WORK_DATABASE_URL (same as scripts/migrate.py --work)
python -m fa.alerts run --once           # one discovery + evaluation run
ALERTS_ENABLED=1 python -m fa.alerts run --poll   # every ALERTS_POLL_SECONDS (60); submissions sweep every 900 s
```

Each run makes 3 feed requests (8-K, 10-Q, 10-K). Every 15 minutes it also makes one submissions request per CIK with an active rule. All requests go through `EdgarClient` (user agent and the shared limiter). `--no-discovery` makes no SEC request, and `--no-corpus` skips `figure_revised` and the thesis rules.

**M4, one command** (from the worktree root; it loads `SEC_USER_AGENT` and the corpus `DATABASE_URL` from the main checkout's `.env` without printing them; the cache is a scratch directory; stop with Ctrl-C):

```bash
set -a; source "../../../.env"; set +a; \
export WORK_DATABASE_URL=postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test \
       CACHE_DIR="$(mktemp -d)/edgar" ALERTS_ENABLED=1; \
../../../.venv/bin/python -m fa.alerts migrate && \
../../../.venv/bin/python -m fa.alerts seed-universe --kind filing --forms 8-K,10-Q,10-K && \
../../../.venv/bin/python -m fa.alerts run --poll
```

- **Seeding.** `seed-universe` creates one research account with a rule on every corpus company (501), with an audit row for each rule. It prints `{"rules", "kind", "params", "recovery_key"}`. The key is a local test value: link the headless browser with `POST /api/work/owner/link {recovery_key}` so its inbox shows the events and records `shown` (`web`). It is an operator measurement tool and bypasses the API's 200-rule quota.
- **API server.** Run the API with the same `WORK_DATABASE_URL` and with `WORK_STORE_ENABLED=1` in live mode.
- **Report.** Afterwards, run `WORK_DATABASE_URL=… python scripts/alert_delivery_report.py --from <start>Z --to <end>Z`. It gives accepted → discovered → created → shown p50/p95/max by form, with unmeasured counts.

Other tools:
- `scripts/cost_report.py --from --to [--json]`
- `scripts/alert_replay.py` (M3; disposable database only).

## 5. Changes outside `fa/alerts`

- **Migration layout** (main-loop decision, commit f95caf4):
  - The files moved to `sql/work/017_user_work.sql` and `sql/work/018_alerts.sql`. The names are unchanged, so existing ledger rows still match.
  - `fa/user_work/schema.py` applies a sorted glob of `sql/work/*.sql` (`work_migrations()`) through the same ledger and drift check.
  - `fa.db.apply_schema` and `fa.operations` readiness and health still glob only top-level `sql/*.sql`, so a corpus without G8 stays healthy (`tests/test_alerts_schema_layout.py` checks this).
  - `scripts/migrate.py --work` applies the work migrations. CI's `test` job runs it right after `scripts/migrate.py`.
  - `tests/integration/test_database_migrations.py` now accepts work-migration rows in the shared ledger, when `--work` ran on the same database, and asserts that `apply_schema` never applies them. Every original assertion on the corpus names is kept.
  - The docstring path in `fa/user_work/postgres.py` was updated.
- **`api/main.py`**: registers the `alerts` and `status` routers.
- **`api/routes/answers.py`**: the hunk is 2 lines. One import, and `dependencies=[Depends(link_answer_payer)]` on `POST /api/answers`.
  - `link_answer_payer` (in `api/routes/alerts.py`) is an async dependency. It returns at once unless an `fa_owner` cookie is present. If one is, it reads the cached JSON body for `conversation_id` and starts a daemon thread.
  - The thread validates the owner and derives the payer with the loaded backend's own `_effective_key`, `_operator_key_is_in_use` and `_usage_identity`, on session id `"{session}:{conversation_id}"`, exactly what `fa.pipeline` writes to `session_usage`. It then inserts `work_owner_payers` at most once per owner, payer and day per process.
  - Every error is logged at warning level by type name only and swallowed. `fa/pipeline.py` is untouched.
- **Gateway**: unchanged. Its edge cache is an allowlist of 7 routes, and alerts and status are not among them.

## 6. Tests (2026-10-15, CPython 3.14.6)

| Suite | Result | Log |
|---|---|---|
| `../../../.venv/bin/python -m pytest tests --ignore=tests/integration -q -x` | 6649 passed, 56 skipped | `/private/tmp/claude-502/-Users-zazu-Desktop-Projects-Stock-Filing-app--claude-worktrees-heuristic-elion-94bd48/c1852aad-2884-42f2-ab1d-a505d6de96e2/scratchpad/unit.log` |
| `TEST_DATABASE_URL=…/filings_analyst_test pytest tests/integration tests/test_alerts_store.py -q` | 126 passed (all integration suites, including phase 7's, plus the Postgres half of the store contract) | `…/scratchpad/integration.log` |

Phase 8 tests:
- Unit: `tests/test_alerts_{items,discovery,rules,store,delivery,api,schema_layout}.py`, `tests/test_status_api.py` and `tests/test_cost_report.py`.
- Integration: `tests/integration/test_alerts_{evaluator,reports,thesis,api}_database.py`, plus the `test_alerts_support.py` helper. Each test runs in its own new schema and drops it afterwards.

The `seed-universe` test was added after these runs and passes (`test_alerts_evaluator_database.py`, 15 passed).

## 7. Open issues

1. **M4 has not run.** It needs 2 hours during US market hours, with the web inbox open. The command is in section 4.
2. **Guidance change detection is not built.** Only `guidance_disclosure` exists, until a cited guidance extractor exists.
3. **Demo-mode owner deletion.** `MemoryWorkStore.delete_owner` does not clear the `MemoryAlertStore`. Postgres cascades correctly, and the demo store is labelled non-durable. A hook from `api/routes/work.py` to `alerts._memory.delete_owner` would close this.
4. **The watcher is not wired.** `ALERTS_ENABLED` is read only by `python -m fa.alerts run --poll`. Running alert evaluation inside the watcher process, and the `fly.toml` process for the worker, are part of G9. `fly.toml` and `WATCHER_ENABLED` were not touched.
5. **The thesis rule uses private phase 7 helpers** (`api.routes.work._metrics_for`, `_grade_one`), so its verdicts equal the API grader's. If they are renamed, `tests/integration/test_alerts_thesis_database.py` does not catch it, because it injects a grader. A public grader function in `fa/user_work/thesis.py` would be tidier.
6. **`figure_revised` scope.**
   - Revisions are detected when companyfacts rows load, which happens during a company's ingestion. They are therefore not real-time. An 8-K recast that the watcher never ingests surfaces only at the next companyfacts load.
   - The live path keys on `facts.id`. The first run starts at the current end of the corpus.
7. **Discovery sequencing.** `discovered_filings.seq` assumes a single discovery writer, which the CLI is. Concurrent writers could commit sequence numbers out of order around the cursor.
8. **G8–G10.** These remain gates: migrations on production, deploy and run in production, and the external uptime probe.
