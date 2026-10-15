# S9 inventory: what phase 9 (teams, roles, sharing, review trails, revocation) builds on

Scout report, 2026-10-15, branch build/session-4 at bff7b85. Read-only: only this file was written.
All paths are relative to the worktree root. Line numbers are as of this commit.

## A. Owner identity

| Item | Where |
|---|---|
| Cookie name, key format, TTL, context label | `fa/user_work/owner_keys.py:19-28` (`OWNER_COOKIE="fa_owner"`, `OWNER_COOKIE_MAX_AGE=400d`, `CONTEXT_LABEL=b"fa_owner:v1"`, `KEY_PATTERN fa1_[a-z2-7]{52}`) |
| Key generation / hash | `new_recovery_key()` :32, `key_hash()` :37 (sha256 of the key; server stores only the hash) |
| Sign / verify | `OwnerCookieSigner.token()` :60, `.parse()` :63; value is `<uuid>.<generation>.<hmac-hex>`; HMAC = `hmac(secret, CONTEXT_LABEL + \0 + "uuid.gen")`; canonical uuid and no leading-zero generation enforced (:78-89) |
| Secret | `api/session.py:37` `_SECRET = SESSION_SECRET or random per process`; `api/routes/work.py:156 _signer()` reuses it. No separate owner secret |
| Set / clear cookie | `api/routes/work.py:180 _set_owner_cookie` (HttpOnly, SameSite=Lax, Path=/, Secure via `session._secure_cookie`), :186 `_clear_owner_cookie` |
| Resolve current owner | `work._current_owner(request, store)` :162 (parse cookie, `store.owner(id)`, generation must equal stored generation) and FastAPI dependency `work.require_owner` :173 -> `Owner(owner_id, generation, created_at)` (`fa/user_work/models.py:~75`); 401 `no_owner` when absent/stale |
| Generation / rotation | `POST /api/work/owner/rotate` :288; `PostgresWorkStore.rotate_key` `fa/user_work/postgres.py:~95` bumps `generation` only when `sign_out_other_devices`; new key hash replaces old (old key stops working) |
| Create / link / unlink / delete | `POST /api/work/owner` :263 (409 if already linked), `/owner/link` :274, `/owner/unlink` :299, `DELETE /owner` :320 (confirm phrase `"delete all my saved research"`, `api/work_schemas.py:15`) |
| CSRF | `api/session.py:146 require_csrf`: header `X-Requested-With: filings-analyst` (:31-32), else 403 `csrf`. Applied via `WRITE=[Depends(session.require_csrf)]` (`api/routes/work.py:87`, `api/routes/alerts.py:33`). GETs have no CSRF check |
| Write budgets | `_write_budget` work.py:191 (per session, `session.require_write_budget`), `owner_write_budget` :241 (60 writes / 60 s per owner, `OWNER_WRITE_LIMIT` :47) |
| Rate limits | link: 5/min per session + 30/h per address (:41-42, `_check_link_budget` :229); owner creation: `WORK_OWNER_CREATIONS_PER_ADDRESS_PER_HOUR` default 5 (`fa/config.py:161`), process-wide `WORK_OWNER_CREATIONS_PER_HOUR` default 300 (:159), `_check_owner_creation_budget` :235; `client_address` :214 trusts `Fly-Client-IP` only when `FLY_APP_NAME` set. Limiters are in-process `RateLimiter` (`api/limits.py`), reset by `work.reset_limits()` :207 |
| Work-DB connection | `fa/config.py:153-155` `work_database_url`, `work_store_enabled` (env `WORK_DATABASE_URL`, `WORK_STORE_ENABLED`, config.py:254-255). `work._build_store` :121: store enabled iff `WORK_STORE_ENABLED` set, else only in demo mode; demo -> `MemoryWorkStore`; else `PostgresWorkStore(WORK_DATABASE_URL or DATABASE_URL)`. `require_store` :147 (503 `work_store_disabled`). Tests inject via `work.configure_store(store)` :132 |
| Pools | Work store: lazy `psycopg_pool` min1/max4, `fa/user_work/postgres.py:~73`. Alerts store: separate pool per URL, `api/routes/alerts.py:54 _pooled_connect` (min0/max4). Two pools, same database |
| Redaction | `api/redaction.py:18-23` scrubs `fa1_...` keys and `fa_owner` cookie values from logs |
| Owner has no identity | `docs/workflows/PHASE-7-SPEC.md:35`: no personal data; phase 9 "can bind owners to real identities". No name, email or display label exists on `work_owners` |

## B. Work store

Modules: `fa/user_work/models.py` (dataclasses, errors, validation), `store.py` (Protocol :22, `MemoryWorkStore` :79, quota :42), `postgres.py` (`PostgresWorkStore`), `exports.py`, `export_lint.py`, `thesis.py`, `transfer.py`, `schema.py`.
Table: `sql/work/017_user_work.sql` (`work_owners`, `work_records` PK `(owner_id, record_id)`; record_id is text `^[A-Za-z0-9:_-]{1,160}$`, so records are NOT globally unique).

Store methods (Protocol, store.py:22-35, ALL take `owner_id` first): `create_owner`, `owner`, `owner_by_key_hash`, `rotate_key`, `delete_owner`, `usage`, `put_record`, `get_record`, `list_records`, `records_in_lineages`.
- Create: `put_record` postgres.py:~120: locks owner row `for update`, same id+same bytes -> `existing` (200), same id different bytes -> `RecordConflict` 409, else quota check then insert. `meta.is_head` and `withdrawn` are computed in SQL (`_META_COLUMNS` postgres.py:27-34) by scanning the same owner's records for parent/tombstone links.
- Readback sha256: `body_sha256` column plus CHECK `= sha256(convert_to(body,'UTF8'))` (017:36); returned as hex in `RecordMetaOut.sha256`; web re-hashes with `sha256Hex` (`web/src/api/work.ts:146`).
- Owner deletion: `PostgresWorkStore.delete_owner` postgres.py:~105: `set_config('fa.work_purge','on',true)`, delete records, delete owner; alert tables cascade (018/019 triggers allow it only under the flag). Memory mode additionally calls `_delete_memory_alert_data` work.py:306.
- Triggers: `work_records_immutable()` 017:46-60 (UPDATE always rejected; DELETE/TRUNCATE only under `fa.work_purge`).

Routes (`api/routes/work.py`, prefix `/api/work`, class `NoStoreRoute` :57):

| Method path | Handler (line) | Request -> response schema (`api/work_schemas.py`) | Extra deps |
|---|---|---|---|
| GET /owner | owner_status :249 | -> `OwnerStatusOut` | none (works unlinked) |
| POST /owner | create_owner :263 | -> `RecoveryKeyOut` 201 | CSRF + session budget |
| POST /owner/link | link_owner :274 | `LinkIn` -> 204 | CSRF + link budgets |
| POST /owner/rotate | rotate_owner_key :288 | `RotateIn` -> `RecoveryKeyOut` | owner |
| POST /owner/unlink | unlink_owner :299 | 204 | CSRF |
| DELETE /owner | delete_owner :320 | `DeleteOwnerIn` -> `DeleteOwnerOut` | owner |
| POST /records | save_record :347 (registered :359 with `LargeBodyRoute`) | `RecordIn` -> `RecordSavedOut` 201/200 | owner write budget |
| GET /records | list_records :385 | query kind/subject/lineage_id/include_withdrawn/limit/cursor -> `RecordListOut` | owner |
| GET /records/{id} | read_record :404 | -> `RecordOut` (meta + exact `body`) | owner |
| POST /records/{id}/withdraw | withdraw_record :419 | -> `RecordSavedOut` (writes a tombstone record, id = uuid5 of owner:record) | owner write budget |
| GET /records/{id}/export | export_record :479 | query format md/html/csv, audience private/client, include, attachments -> file | owner |
| GET /export/investigations | export_investigations :499 | `ids` (<=50) -> JSON backup envelope | owner |
| POST /thesis/grade | grade_thesis :556 | `ThesisGradeIn` -> `ThesisGradeOut`; `save_as` writes a `thesis_grade` record | owner only when `save_as` |

Bounds: record body <= `WORK_RECORD_MAX_CHARS` 4,000,000 chars (`fa/config.py:155`); owner <= 20,000 records / 200,000,000 chars (:156-157); request body 16 MiB for POST /records only (`RECORD_REQUEST_MAX_BYTES` work.py:41), 64 KB elsewhere; list limit 1..200 default 50 (`MAX_LIST_LIMIT` :48); parent_ids <= 1000; schema_version 1..1000; export ids <= 50, `ids` <= 8200 chars; cursor <= 400 chars; JSON depth 64 and no NaN/duplicate keys (`models.py parse_body`).
Error mapping: `WorkError` subclasses carry `status`/`code` (`models.py:~33-62`): InvalidRecord 422, RecordNotFound 404 (also for another owner's id: queries are always `owner_id = %s and record_id = %s`, so existence is never revealed; docstring work.py:1-8), OwnerNotFound 401, RecordConflict 409, RecordTooLarge/QuotaExceeded 413. No code path returns 403 for foreign data; the only 403 is CSRF. Envelope `{"detail":{"error":{code,message}}}` via `_error` work.py:92. Rate limit 429.

## C. Alerts

Migrations: `sql/work/018_alerts.sql`, `019_alert_audit_immutable.sql`.

| Table | Columns of note | Owner scoping | Immutability |
|---|---|---|---|
| `watchlists` | PK `(owner_id, watchlist_id)`, name, tickers[] <=200, version | cascade from work_owners | none (updated in place, versioned) |
| `alert_rules` | `rule_id` PK, `owner_id`, ticker, cik, kind (filing, 8k_items, guidance_disclosure, figure_revised, thesis_check_changed), params jsonb, status active/paused/withdrawn, effective_from, version | cascade; index `(owner_id, created_at)` | 019: DELETE/TRUNCATE only under `fa.work_purge`; status changes are in-place UPDATEs |
| `alert_rule_changes` | `change_id`, owner_id, rule_id, action, before, after | cascade | 018 + 019: UPDATE always rejected; DELETE/TRUNCATE only under purge flag (function `alert_rule_changes_append_only` redefined in 019) |
| `discovered_filings` | accession PK, seq, cik, ciks[], form, items | none (global) | none |
| `alert_events` | `event_id`, `owner_id`, `rule_id`, `dedupe_key`, title/body/explanation, `shown_at`, `shown_channel` (web/os), `read_at`, `run_id`; unique `(rule_id, dedupe_key)`; check `(shown_at is null) = (shown_channel is null)` | cascade; index `(owner_id, created_at desc, event_id)` | NONE: events are mutable (shown/read updated in place) and have no delete trigger |
| `alert_runs`, `alert_cursors` | evaluator bookkeeping; `alert_runs.owner_rules` jsonb (active rules per owner) | global | none |
| `work_owner_payers` | owner_id, payer_hash, day | cascade | none |

019 also adds `work_owners` DELETE/TRUNCATE triggers (:62-76): owners leave only under `fa.work_purge`.

Event creation (one event row per rule, so per owner):
- `fa/alerts/evaluator.py:120 active_rules()` selects `rule_id, owner_id, ...` from `alert_rules where status='active'`; :134-145 `_INSERT_EVENT` is `insert into alert_events (owner_id, rule_id, ...) select r.owner_id, r.rule_id ... from alert_rules r where r.rule_id=... and r.status='active' on conflict (rule_id, dedupe_key) do nothing`; `insert_events` :147 loops drafts. Draft builders: `fa/alerts/rules.py` (`Rule` :122 has `owner_id`; `match_filing` :184, `filing_event` :240, `revision_event` :378), `evaluate_discovered` evaluator.py:169, `evaluate_revisions` :305.
- Thesis rules: `fa/alerts/thesis.py:86 regrade` and :151 `evaluate_thesis_rules` read the owner's own `thesis_version` and `thesis_grade` records through the work store (`_newest` :66 -> `store.list_records(owner, ...)`, `uuid.UUID(rule.owner_id)` :97) and write a new `thesis_grade` record for the same owner (:186-190).
- Run entry: `python -m fa.alerts run --once|--poll` (`fa/alerts/__main__.py`, own connection to `WORK_DATABASE_URL` :80); `run_once` evaluator.py:392, `_finish_run` :353 attributes cost by active rules per owner (`owner_rules`).
- No inbox-delivery table exists: the inbox is the `alert_events` rows themselves filtered by `owner_id`.

Inbox read: `api/routes/alerts.py:110 GET /api/alerts/inbox?status=unseen|unread|all&limit<=200&cursor` -> `store.inbox(owner_id, ...)`; SQL `fa/alerts/store.py:484` `where owner_id = %s [and shown_at is null | read_at is null] ... order by created_at desc, event_id desc`. Cursor `(created_at,event_id)` base64 (store.py:76-92).
`shown` recorded: `POST /api/alerts/events/{id}/shown {channel: web|os}` routes/alerts.py:120 -> `PostgresAlertStore.mark_shown` store.py:507 (`shown_at = coalesce(shown_at, now())`, channel keeps the first; `where event_id=%s and owner_id=%s`, no row -> `NotFound` 404). `read` :127 -> `mark_read` store.py:520. Web posts `web` via `createShownRecorder` (`web/src/features/alerts/server.ts:147`), desktop proxy posts `os` (`rust/fa-desktop-proxy/src/notifier.rs:27,149`).

Every `owner_id` filter (these are the places a second principal must be added): store.py `_rule` (153, memory), list_rules 167/372, create_rule count 175/384, `_locked_rule` 364, rule_changes 431-436, watchlists 441-481 (advisory lock keyed on owner), inbox 487, mark_shown 514, mark_read 524; memory twins at store.py:261-298; `delete_owner` memory 300; routes pass `str(owner.owner_id)` (`alerts.py:82 _owner_id`). Evaluator reads `owner_id` at evaluator.py:122-125, :135-138, :354-355.

Space-level rule fan-out would hook in at: (1) `evaluator._INSERT_EVENT` (:134), the single insert point; a rule with a `space_id` would insert one `alert_events` row per current member (join a membership table, `status = active`, role allows alerts), each with `owner_id = member`, keeping `unique (rule_id, dedupe_key)` valid only if the key includes the member (currently one event per rule per dedupe_key, so unique must become `(rule_id, owner_id, dedupe_key)` or events get a separate delivery table); (2) `active_rules` (:120) and `Rule` (rules.py:122) for the extra field; (3) `_finish_run` cost attribution (:354); (4) `thesis.py` (:97) which assumes the rule owner owns the thesis records; (5) `alert_rules`/`alert_rule_changes` audit that records only `owner_id`. Revocation stopping delivery needs the member check inside the same insert statement (as `r.status='active'` is checked there today) so a revoked member never gets a row.

## D. Exports and thesis grades

- Rendering: server only. `api/routes/work.py:454 _render_export` dispatches to `fa/user_work/exports.py`: `investigation_memo` :352 (audience `private`|`client`, `DEFAULT_INCLUDE` :33; client omits judgment and private notes), `cited_answer` :389, `render_markdown` :429, `render_html` :457, CSV rows `version_rows` :627 / `answer_rows` :608 / `pin_rows` :601 / `render_csv` :640.
- Lint: `fa/user_work/export_lint.py` (`lint_markdown` :87, `lint_html` :162, `lint_csv` :181); result is sent as response header `X-Export-Lint` (work.py:470 `_lint_header`, :493). Lint never blocks; it reports `pass|fail`.
- Source of data: the server reads the stored bytes with `store.get_record(owner_id, record_id)` (work.py:487-489), so exports come from the work store, not from the browser. Web triggers them with `fetchExport` (`web/src/api/work.ts:129`) from `web/src/features/account/ExportButtons.tsx`. Export filename uses `record_id`. Only the owner can export a record today.
- Thesis grade: `POST /thesis/grade` (work.py:556) grades against `company_metrics.metrics_view`, optionally saves as `thesis_grade` record whose `parent_ids` = the thesis version and `lineage_id` = the thesis lineage (`_save_grade` :541). Evaluator-saved grades use the same shape.

## E. Caching boundaries

- `Cache-Control: no-store` on every work and alerts success response: `NoStoreRoute` (work.py:57-68), and alerts router uses `route_class=work.NoStoreRoute` (`api/routes/alerts.py:32`); errors via `_error` work.py:92 and alerts `_errors` alerts.py:87-92 carry `NO_STORE`; exports add it in headers (work.py:491). Tested in `tests/test_alerts_api.py:82,86` and `tests/test_user_work_api.py:86`.
- `api/cache.py` is a per-process TTL cache decorator (`cached(ttl, maxsize)`, :16) keyed by function args only; no work or alerts route or service uses it (usages are in `api/services/console.py`, `financials.py`, `market.py`, `charts.py`, calendar services). Any new service that takes an owner or space id must not be wrapped in `@cached` unless the id is in the key and the TTL is zero-risk for revocation.
- Other `Cache-Control` producers: `api/routes/status.py:29` (public, max-age), `symbols.py:24`, `economic_releases.py:49,68` (private, no-store). None for work/alerts.
- Desktop proxy allowlist: `rust/fa-desktop-proxy/src/routes.rs`. `GET_ROUTES` table :27+ classifies every GET in `web/openapi.json` as `Cache`, `Never(reason)` or `OfflineOnly`; work/alerts entries are `Never` (:30-66: `/api/alerts/inbox`, `/rules`, `/rules/{rule_id}/changes`, `/watchlists`, `/watchlists/{watchlist_id}`, `/api/work/owner`, `/records`, `/records/{record_id}`, `/records/{record_id}/export`, `/export/investigations`). `NEVER_PREFIXES` :124-131 (`/api/answers`, `/api/keys`, `/api/work`, `/api/alerts`, `/api/console`, `/api/health`) override the table, so any new `/api/work/...` or `/api/alerts/...` path is excluded automatically. A new top-level prefix (for example `/api/teams`, `/api/spaces`) is NOT covered by the prefix list: it needs its own `NEVER_PREFIXES` entry and `GET_ROUTES` rows (the table is generated against openapi.json; a test in `rust/fa-desktop-proxy/tests/routes.rs` and the module tests :240-278 fail or default on unclassified routes: verify behavior of unclassified paths before adding). Cache logic also honors `no-store`/`private` response headers (`cache.rs:68-80`).
- `rust/fa-desktop-proxy/src/cookies.rs:12` tracks `fa_session` and `fa_owner` in memory for the notifier (`notifier.rs`, polls `/api/alerts/inbox?status=unseen`). A new second cookie would not be forwarded to the notifier unless added to `TRACKED`.
- `rust/fa-gateway`: no work/alerts-specific code found (grep clean); the spec D8.4 asked to classify uncached if an allowlist exists; none found in `src/` by name.

## F. Search and generation

grep for `work_records|work_owners|alert_rules|alert_events|alert_inbox` across `fa/`, `api/`, `rust/` found only:
`api/routes/work.py` (a comment), `fa/user_work/postgres.py`, `fa/alerts/{store,evaluator,__main__,cost,slo}.py`. Nothing in retrievers, `fa/pipeline.py`, `fa/graph.py`, `agent_graph.py`, answers routes or any Rust crate reads work records or alert data. The only coupling from answers to the account: `api/routes/answers.py:7,50` calls `alerts.link_answer_payer` (`api/routes/alerts.py:258`), which writes `work_owner_payers` (owner id + hashed payer + day, capped per owner per day) for cost attribution; it does not read saved work. Saved work enters generation only if the browser sends it in the question. Net: sharing a record to a space cannot leak into search or answers server-side today.

## G. Web

- Owner/account: `web/src/features/account/ownerStore.ts` (zustand `useOwnerStore`, `ensureOwner`, `accountReady`), `AccountPanel.tsx:39` (create/join by key, rotate, unlink, delete; mounted from `features/research/InvestigationIndex.tsx:6,18`), `ExportButtons.tsx`, `account.css`. Sync/restore: `features/research/accountSync.ts` (`AccountCopyState` :18, verified/unconfirmed/none/pending), `accountRestore.ts`, `AccountCopyStatus.tsx`, `InvestigationTransferPanel.tsx`; terminal: `web/src/terminal/layoutAccount.ts`, `LayoutAccountControls.tsx`; `terminal/windows/NOTE.tsx` + `thesis.ts` (thesis checklists).
- API client: `web/src/api/client.ts` (`api<T>`, `ApiError`, `CSRF_HEADERS = {"X-Requested-With": "filings-analyst"}` :40, `postJson`); `web/src/api/work.ts` (`workPaths` :28-39, getOwner/createOwner/linkOwner/rotateOwnerKey/unlinkOwner/deleteOwner/saveRecord/getRecord/withdrawRecord/listRecords/listAllRecords/fetchInvestigationEnvelope/gradeThesis/fetchExport/sha256Hex); `web/src/api/alerts.ts` (`alertPaths` :27-41, fetchInbox/recordShown/markEventRead/rules/watchlists). Types: `web/src/api/types.ts` generated by `make types` = `python -m api.openapi > web/openapi.json && npm run types` (Makefile:45-46); a new route needs `web/openapi.json` regenerated, which also feeds the desktop proxy route table.
- Alerts: `web/src/features/alerts/server.ts` (query keys, `INBOX_POLL_MS=60000`, `useServerInbox`, `createShownRecorder`, rule drafts, `useThesisChecklists`), `ServerAlerts.tsx` (shared views), `AlertsPane.tsx` (classic pane), `terminal/windows/ALRT.tsx`, `QM.tsx:177` (unread count).
- Terminal window registry (where a team/space window goes): (1) `web/src/terminal/catalog.ts:5-8` add the code to `FUNCTION_CODES`, `FUNCTIONS` entry (~:31-51, e.g. `ALRT: fn("ALRT", "Alerts", ..., 8, 8, {aliases, global: true, single: true, slice: "S8.5"})`; the `slice` union at :23 must accept a new slice value); (2) `web/src/terminal/registry.tsx:5-30` import component and add to `WINDOW_COMPONENTS: Record<FnCode, ComponentType>` (typed total, a missing entry fails tsc); (3) `terminal/dock/context.ts:90` per-code suggested questions map; parser/aliases in `parser.ts`. Window files live in `web/src/terminal/windows/`.
- Tests: vitest `web/tests/`: `account-panel`, `account-sync`, `account-restore`, `account-exports`, `alerts` , `alerts-server`, `alerts-persistence`, `alerts-thesis-picker`, `terminal-layout`, `terminal-windows-b-note`, `terminal-windows-b-qm`, `work-envelope-fixture`. Playwright (`web/e2e/`, run with `make e2e`): `research-account.spec.ts`, `server-alerts.spec.ts`, `alerts.spec.ts`, `research-workspaces.spec.ts`, `investigation-recovery.spec.ts`, `research-reading-view.spec.ts`; real-data work journey in `web/e2e-work/` via `web/playwright.work.config.ts` (needs API on :8533 with `WORK_STORE_ENABLED=1` and migrated work DB).

## H. Tests

Python files: `tests/test_user_work_{api,store,exports,owner_keys,thesis,transfer}.py`, `tests/test_work_abuse_limits.py`, `tests/test_alerts_{api,store,rules,items,delivery,discovery,poll,schema_layout}.py`; integration (`tests/integration/`): `test_user_work_store_database.py`, `test_user_work_api_database.py`, `test_alerts_{api,evaluator,poll_recovery,reports,thesis}_database.py`, `test_alert_audit_immutable_database.py`, shared helper `test_alerts_support.py` (no tests of its own), plus `test_database_migrations.py`.
Database: integration tests read `TEST_DATABASE_URL` (skip when unset; fail unless the db name is `filings_analyst_test`): `tests/integration/test_alerts_support.py:21,36-40`, `test_user_work_store_database.py:20-29`. Each alert test creates a throwaway schema `s8_alerts_<hex>` via `create_alert_schema` (:~48), applies `sql/work/*.sql` in it, and drops it. Disposable DB: container `fa-s3-workdb` on 127.0.0.1:5434, `postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test` (confirmed running; I did not touch it beyond pytest). Marker `integration` in `pyproject.toml:22`.
Fixtures that create owners (memory store): `tests/test_user_work_api.py:36-60` (autouse `work.configure_store(MemoryWorkStore)`, module `app`, `client(app)` fixture :51, owner created by `browser.post("/api/work/owner", headers=CSRF)` :56; `CSRF={"X-Requested-With":"filings-analyst"}`); `tests/test_alerts_api.py:19-50` (autouse swaps work and alerts stores, `owner_client(app)` :39, `owner_of(browser)` :45, `create_rule` :50); Postgres: `tests/integration/test_user_work_api_database.py:26` `app` fixture, alert DB fixtures in `test_alerts_support.py`.

Commands:
```
make test-unit                  # pytest tests --ignore=tests/integration -q
make test-integration           # pytest tests/integration -q   (needs TEST_DATABASE_URL)
export TEST_DATABASE_URL='postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test'
".venv/bin/python" -m pytest tests/test_user_work_*.py tests/test_work_abuse_limits.py tests/test_alerts_*.py \
  tests/integration/test_user_work_*_database.py tests/integration/test_alert*_database.py \
  tests/integration/test_alerts_support.py -q -p no:cacheprovider
```
Run result (work + alerts subset above, with TEST_DATABASE_URL set): **488 passed, 0 failed, 0 skipped in 11.83 s** (13.5 s wall). Log: `$TMPDIR/s9-pytest.log` = `/var/folders/19/853vgcq95vj26mqr7dl4knr80000gp/T/s9-pytest.log`. Harmless noise at exit: `PythonFinalizationError: cannot join thread at interpreter shutdown` from `psycopg_pool ConnectionPool.__del__` (pool not closed in tests).

## I. Docs (one-line summaries)

Phase 7, `docs/workflows/PHASE-7-SPEC.md`:
- :23-35 D7.1 owner = recovery key (hash only), signed `fa_owner` cookie `<uuid>.<generation>.<hmac>` context `fa_owner:v1`, link/rotate, no-store, redaction; :35 says phase 9 may bind identities and that phase 7 does NOT establish authorship, team access or reviewer approval.
- :36-46 D7.2 owner endpoints; :45 delete removes owner, records, rules, watchlists and alert events in one transaction.
- :47-54 D7.3 immutable records, exact text, trigger rules, kinds; :55-66 D7.4 record endpoints; :67-74 D7.5 memory + Postgres stores and the disposable test DB (:73); :75-80 D7.6 local-first client sync; :81-89 D7.7 server thesis grading; :90-100 D7.8 server exports, audiences, lint; :102-112 acceptance checks W1-W6.
Phase 8, `docs/monitoring/PHASE-8-SPEC.md`:
- :52-63 D8.1 tables, owner-scoped, `ON DELETE CASCADE`; :64-73 D8.2 discovery; :74-91 D8.3 rule kinds and evaluator (events `ON CONFLICT DO NOTHING`, paused/withdrawn never fire); :92-99 D8.4 inbox endpoints (404 across owners, nothing edge-cached); :101 D8.5 web; :107 D8.6 SLOs; :124 D8.7 cost per user; :41-49 scope limits (delivery = in-app inbox and desktop OS notifications only, no email/push); :133+ acceptance checks (M1 at :137 includes deletion with the owner).
Other: `docs/PRIVACY.md:98-131` research-account disclosure (what is stored, withdrawal does not remove, deletion scope, rotation); `docs/DECISIONS-v1.2.md` and `docs/handoffs/SESSION-4-HANDOFF.md` mention `fa_owner`; `docs/workflows/S7-SERVER-REPORT.md`, `docs/monitoring/S8-SERVER-REPORT.md`, `S8-WEB-REPORT.md` and `docs/handoffs/S3-SECURITY-REVIEW.md` (finding 4 led to 019).

## J. Migration runner

`scripts/migrate.py` (46 lines): no flag -> `fa.db.apply_schema()` applies top-level `sql/*.sql` to `DATABASE_URL` (`fa/db.py:163-203`); `--work` -> `_apply_work()` (:~22) connects to `WORK_DATABASE_URL or DATABASE_URL` and calls `fa.user_work.schema.apply_work_schema` (`fa/user_work/schema.py:~26-48`). Discovery: `WORK_SQL_DIR = sql/work`, `work_migrations()` = `sorted(*.sql)` by file name, so `sql/work/020_<name>.sql` is picked up automatically. Ledger: shared `schema_migrations(name, checksum)`; the name is the bare file name; each file runs in one transaction followed by an insert and commit; an already-recorded file with a different sha256 raises `MigrationDriftError` (never edit 017-019). Also `python -m fa.alerts migrate` applies the same set (`fa/alerts/__main__.py:36`). Work migrations are deliberately outside the corpus ledger so corpus health (`fa.operations`) does not require them (`tests/test_alerts_schema_layout.py`). Migrations must be idempotent in style (`create ... if not exists`, `create or replace`, `drop trigger if exists`).

## Risks for cross-owner sharing (places that assume one owner per record)

1. Identity: `work_owners` has no display name, email or per-member label; a reviewer or author trail would show only a uuid. Rotation of the recovery key or `generation` bump signs out devices, but a team member's membership hangs on `owner_id` alone; deleting an owner (`delete_owner`) purges all of that owner's records, which would also destroy shared versions and the review trail others rely on (and the immutability triggers only allow that under the purge flag). Needs a decision: shared snapshots copied into the space vs references.
2. `work_records` PK is `(owner_id, record_id)` and every Protocol method takes `owner_id` first; there is no read path by record id alone. `is_head`, `withdrawn`, parent links and quotas are computed per owner (postgres.py `_META_COLUMNS`, `usage`). A recipient reading an exact saved version needs a new keyed lookup by `(owner_id, record_id)` plus a grant check, and must never run the per-owner head/tombstone logic across owners (a sharer's later withdrawal or newer version must not change what the recipient sees: share pins the exact sha256).
3. `GET /records/{id}` and exports key on the caller's owner id and answer 404 otherwise (by design). Share access needs one explicit authorization function; avoid weakening 404-for-foreign into 403 (existence disclosure) for non-members. Exports (`export_record`) render `private` audience by default and include author judgment/private notes: a shared export for a viewer must force `audience=client` or role-gate sections.
4. Alerts: `alert_events.unique(rule_id, dedupe_key)` and `_INSERT_EVENT` assume rule owner = event owner = reader. Space rules need per-member rows or a delivery table; revocation must be enforced inside the insert and inbox select (not only at the route), since the evaluator is a separate process (`python -m fa.alerts`) without the web session. Events are mutable and not append-only (no trigger), so "shown" and "read" per member must not overwrite a single row. `alert_runs.owner_rules`, the cost report and `work_owner_payers` attribute cost to rule owners.
5. Thesis rules (`fa/alerts/thesis.py:97,186`) read and write `thesis_version`/`thesis_grade` as the rule owner; a space thesis rule would write grades into one member's account without their consent.
6. Cookies and CSRF: only one principal cookie (`fa_owner`); roles would be derived server-side from membership, not from a cookie. Per-owner write budget keys on `owner_id` only; a space needs its own budget so a viewer-heavy space cannot bypass it. Invitations need a new unguessable-token flow with the same redaction as `fa1_` keys (`api/redaction.py:18-23`) and no-store.
7. Immutability triggers (017, 019) block UPDATE and out-of-purge DELETE on records, rules audit and owners. A revocation or approval trail must be new append-only tables with their own triggers; revocation should be a new row (status), not a delete. The purge flag path (`fa.work_purge`) will need to decide what happens to rows owned by others that reference the deleted owner (FK `on delete cascade` from `work_owners` would erase other members' trail entries).
8. Caching: new routes under `/api/work` or `/api/alerts` are auto-excluded in the desktop proxy; a new prefix is not (`NEVER_PREFIXES` routes.rs:124). The proxy's cookie jar tracks only `fa_session` and `fa_owner`. `web/openapi.json` must be regenerated (`make types`) because the proxy classification and `types.ts` derive from it.
9. Memory vs Postgres parity: every new store capability needs both `MemoryWorkStore`/`MemoryAlertStore` and Postgres implementations, plus `_delete_memory_alert_data` (work.py:306) style cleanup, because demo mode uses memory and the tests run both.
10. Pools: work store and alerts store use separate pools on the same DB; a cross-store operation (share a record and create alert fan-out) is not one transaction today.
11. Quotas: `owner_max_records`/`owner_max_chars` count only the owner's own rows; a copy-on-share design doubles storage against the sharer's quota unless a separate space quota exists.
