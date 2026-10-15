# Session 3 security and data-safety review (2026-10-15)

Scope: the Phase 7 research account (`api/routes/work.py`, `fa/user_work/*`,
`sql/work/017_user_work.sql`), the Phase 8 alerts and status routes
(`api/routes/alerts.py`, `fa/alerts/store.py`, `sql/work/018_alerts.sql`,
`api/routes/status.py`) and `rust/fa-desktop-proxy`, on `build/session-3` at f96940f.
This was a review only. No source file was edited and nothing was committed.

The throwaway probes are in the session scratchpad, not the repository:
`scratchpad/review/test_probe.py` (pytest on the real app with the memory store,
`APP_MODE=demo`), `scratchpad/review/probe.sql` (run on the disposable 5434 server in
a `review_scratch` schema inside one transaction, rolled back, so the schema no longer exists)
and `scratchpad/review/urlprobe` (the `url` 2.5.8 crate that reqwest uses).

Status labels: CONFIRMED means reproduced. PLAUSIBLE means the code path was read but not run.
REFUTED means the suspected defect is not present.

## Findings by severity

### 1. MEDIUM-HIGH: unlimited research accounts, and the write limit is bypassed by dropping `fa_session` (CONFIRMED)

- Code: `api/routes/work.py:183-187` (`_write_budget`), `:224-231` (`create_owner`); `api/session.py:95-108`
  (`session_id_for` mints a new session for a cookie-less request) and `:244-247` (`require_write_budget` keyed by session).
- Scenario: a client that never returns `fa_session` gets a fresh session, and so a fresh 30-per-minute write
  budget, on every request. `POST /api/work/owner` has no per-address limit, so an attacker can create any number of
  owners. Each owner may store 20,000 records and 200,000,000 characters (`Limits`), and each write may carry 16 MiB. The
  same bypass applies to `POST /records` when a valid `fa_owner` is sent without `fa_session`. It also applies to every
  alerts write, so `MAX_RULES_PER_OWNER` times unlimited owners gives an unlimited number of active rules for the evaluator.
  `WORK_DATABASE_URL` defaults to the corpus database (Supabase Micro), so the target is the shared production disk.
- Evidence: `test_owner_creation_bypasses_write_budget_without_session_cookie` sent 60 cookie-less POSTs and got 60
  `201`s and 60 owners. `test_record_writes_bypass_budget_by_dropping_session` sent 40 record writes on one owner
  cookie with fresh sessions and got 40 `201`s. The control `test_same_session_is_limited` shows the limit does work
  within one session.
- Fix: add a per-address limiter (the `link_address_limiter` pattern) to owner creation and to all work and alert
  writes. Key the owner routes' write budget on `owner_id`, not the session. Add a global daily cap on owner creation and a
  global stored-characters ceiling. Consider a separate `WORK_DATABASE_URL` in production so work writes cannot fill the
  corpus disk.

### 2. MEDIUM: the answer payer link spawns a thread per request before validation and records unbounded rows (thread CONFIRMED, DB growth PLAUSIBLE)

- Code: `api/routes/alerts.py:249-268` (`link_answer_payer`), `:212-246` (`_record_payer`); `api/routes/answers.py:32`.
- Scenario: the dependency runs after the router's CSRF check but before body validation, readiness and quota. Any
  POST that carries a non-empty `fa_owner` value, valid or not, starts a new daemon thread. Nothing bounds these threads.
  With a valid owner cookie, each thread reads from the 4-connection work pool (`store.owner`) and inserts a
  `work_owner_payers` row keyed by `hash(session:conversation_id)`. The conversation id comes from the attacker's request,
  so every request can create a new row (`_linked` dedupes only exact repeats). This also records links for answers that
  were rejected and never ran.
- Evidence: `test_payer_link_runs_for_rejected_answer` sent a body that failed validation (`question: ""`). The response
  was `422`, but `_record_payer` was still called with the attacker-chosen `conversation_id`.
- REFUTED parts of the same question:
  - It cannot fail the answer, because every exception is swallowed.
  - The only work in the request path is `request.json()` (already cached) plus starting a thread.
  - The BYOK key is only hashed by `_usage_identity`, and the logs carry only the exception type name.
  - The owner is checked against the generation in the cookie of the same request, so it cannot be the wrong owner.
- Fix: record the link only after the answer is admitted, from the answer service once the spend reservation succeeds.
  Run it on a bounded executor (one worker, bounded queue, drop when full). Rate-limit it per owner and per day.

### 3. MEDIUM-LOW: the public `/api/status` recomputes once per concurrent request, not once per 30 s (CONFIRMED)

- Code: `api/routes/status.py:152-165`. The lock is released between the freshness check and `build_status()`.
  `_corpus_connect`, `_work_connect` and `operations.freshness_snapshot` open unpooled connections.
- Scenario: when the cache expires, N concurrent unauthenticated requests each run the full snapshot, which opens about
  4 or more new Postgres connections each. The docstring says this "cannot turn into a database load", and this case
  contradicts it.
- Evidence: in `test_status_snapshot_computed_concurrently`, 8 concurrent GETs called `build_status` 8 times.
- Fix: single-flight the refresh with a dedicated compute lock, or serve the stale snapshot while one refresh runs. Cap
  the time each probe connection may take.

### 4. LOW-MEDIUM: the alert-rule audit is not append-only against cascade or TRUNCATE (CONFIRMED on 5434)

- Code: `sql/work/018_alerts.sql:53-71`. The `pg_trigger_depth() > 1` exemption allows the delete, `alert_rules` has no
  trigger, and `alert_rule_changes` has no TRUNCATE trigger.
- Evidence from `probe.sql` (rolled back):
  - A direct `DELETE FROM alert_rule_changes` is rejected.
  - `DELETE FROM alert_rules WHERE rule_id = …` succeeds and removes all of that rule's audit rows.
  - `TRUNCATE alert_rule_changes` succeeds.
  - `DELETE FROM work_owners` for an owner with no `work_records` succeeds without `fa.work_purge` and wipes that owner's audit.
  - By contrast, `work_records` holds: UPDATE, DELETE, a cascade delete from `work_owners`, and `TRUNCATE work_owners CASCADE`
    are all rejected.
- Exposure: no application path deletes `alert_rules` today, so this needs database write access or a future code path.
  The guarantee is still weaker than "append-only".
- Fix: require `fa.work_purge = on` for the cascade path as well (drop the depth exemption). Add BEFORE DELETE triggers on
  `alert_rules` and `work_owners` that require the flag, and BEFORE TRUNCATE triggers on `alert_rules` and
  `alert_rule_changes`. Revoke TRUNCATE from the application role.

### 5. LOW: the `/owner/link` rate limit can be bypassed off Fly (CONFIRMED in-process)

- Code: `api/routes/work.py:196-205`.
- Scenario: the 5-per-minute limit is per session, and dropping `fa_session` defeats it (see finding 1). The 30-per-hour
  per-address limit trusts a client-supplied `Fly-Client-IP`. That header is only trustworthy behind Fly's edge. In local
  development, a self-hosted server, or a desktop proxy pointed at `http://127.0.0.1:8531`, the header is attacker-controlled.
- Evidence: `test_link_session_limit_bypassed_address_limit_spoofable` made 40 wrong-key attempts with fresh sessions and
  rotating `Fly-Client-IP`. All 40 returned `401` and none returned `429`.
- Impact: keys carry 256 bits, so brute force stays infeasible. The W2 acceptance item "hits the rate limit" is defeated
  off Fly. Behind Fly, the 30-per-hour address limit holds.
- Fix: trust `Fly-Client-IP` only when `FLY_APP_NAME` is set, and otherwise use the socket peer.

### 6. LOW (data safety): an idempotent retry ignores metadata, and a planted tombstone id makes withdraw a silent no-op (CONFIRMED)

- Code: `fa/user_work/postgres.py:142-145` and `fa/user_work/store.py:131-134` compare only the bytes.
  `api/routes/work.py:357-369` (withdraw) trusts that the tombstone id holds a tombstone.
- Evidence:
  - `test_existing_ignores_metadata`: the same id and body, sent with a different `kind`, `subject`, `lineage_id`,
    `parent_ids` and `schema_version`, returns `200 {"status":"existing"}`. The stored record keeps the original metadata,
    so the client believes metadata was saved that was not.
  - `test_preplanted_tombstone_id_makes_withdraw_a_noop`: a `note_version` saved under the deterministic tombstone id
    makes `POST /withdraw` return `200`, but the record still shows `withdrawn: false`.
  - A client can also POST `kind: "tombstone"` directly, with any `parent_ids`, including other tombstones.
- Impact: all of this stays within the owner's own account (no cross-owner effect). It is a correctness and trust defect
  in the exact-record promise.
- Fix: compare every metadata field in the existing-record check and return `409` on any difference. In withdraw, verify
  that the returned record has `kind == "tombstone"` and `parent_ids == (record_id,)`. Reject client-supplied tombstones,
  or validate their body and parents.

### 7. LOW: the desktop cache classifies the raw path while the upstream routes a normalized and decoded path (CONFIRMED pieces)

- Code: `rust/fa-desktop-proxy/src/forward.rs:72` (`format!("{upstream}{path_and_query}")`) and `:98-106`;
  `src/routes.rs` (`decision_for` on the raw path).
- Scenario: the proxy matches `/api/documents/%2e%2e/work%2Fowner` against `/api/documents/{ticker}/{accession}` and
  classifies it as `Cache`. reqwest's URL parser normalizes `%2e%2e` to `..`, so the request becomes `/api/work%2Fowner`.
  uvicorn unquotes `%2F` (`h11_impl`/`httptools_impl` call `unquote`), and Starlette then serves `/api/work/owner` with the
  webview's cookies. Any owner- or session-bound GET can be reached under a "cacheable" key this way. Today only the
  upstream `Cache-Control: no-store` (the `NoStoreRoute`) keeps such responses out of the SQLite cache. The
  `NEVER_PREFIXES` defence does not hold on its own.
- Evidence: `urlprobe` printed `/api/documents/%2e%2e/work%2Fowner -> /api/work%2Fowner`. The uvicorn 0.52.4 source
  showed `unquote` on both HTTP implementations.
- Exposure: an attacker must control a request made from the webview, for example through XSS.
- Fix: reject with `400` any `/api` path that has dot segments or a percent-encoded `.`, `/` or `\`. Classify the exact
  path that `reqwest::Url` will send, and never store a response whose request carried `fa_owner` unless the route is `Cache`.

### 8. LOW: the proxy's notifier cookie jar learns from any caller (CONFIRMED by code)

- Code: `rust/fa-desktop-proxy/src/forward.rs:85-92` (`observe_request`) and `:219-232` (`observe_set_cookie`);
  `src/cookies.rs:63-85`.
- Scenario: the jar is global and is updated from every request's `Cookie` header and every forwarded `Set-Cookie`,
  whoever sent the request. Two paths follow:
  - A cross-site GET from the user's ordinary browser reaches the proxy, because Host is `127.0.0.1:port`. The upstream
    mints a fresh `fa_session`, which replaces the notifier's session.
  - Cookies are not port-scoped. A page served from another `localhost` or `127.0.0.1` port can set `fa_owner=<attacker
    cookie>` for the host and trigger a top-level GET to the proxy port. The notifier then polls the attacker's inbox, shows
    its alerts as OS notifications, and posts "shown" marks there.
- Exposure: the attacker needs the ephemeral port. The webview's own cookies are unaffected.
- Fix: learn cookies only from responses to webview-originated requests (for example, a per-launch secret header added
  by the Tauri shell), or only from the owner create, link and rotate responses. Ignore request `Cookie` headers.

### 9. LOW: in demo mode, deleting an account leaves its alert data in memory (CONFIRMED)

- Code: `api/routes/work.py:266-274` calls only the work store. `MemoryAlertStore.delete_owner`
  (`fa/alerts/store.py:297`) is never called.
- Evidence: in `test_demo_alert_store_survives_owner_deletion`, `DELETE /api/work/owner` returned `200`, but the owner's
  watchlist and event were still in the memory store.
- Exposure: limited to demo mode. Postgres cascades correctly, and owner ids are random UUIDs, so nothing leaks to other
  owners. The data is retained after "delete all my saved research".
- Fix: also call the alert store's `delete_owner` when it is the memory store.

### 10. LOW: a cursor without a timezone crashes the memory store with a 500 (CONFIRMED in work; PLAUSIBLE in the alerts inbox)

- Code: `api/routes/work.py:308-315` and `fa/user_work/store.py:159-160` compare a naive datetime with an aware one.
  `fa/alerts/store.py:80-88` and `:264-266` have the same pattern.
- Evidence: in `test_naive_cursor_500s_memory_store`, the cursor `["2026-01-01T00:00:00","x"]` returned `500`. Postgres
  instead accepts the naive value and reads it in the session timezone.
- Fix: reject a cursor whose datetime has no `tzinfo` with `422 invalid_cursor`.

### 11. INFO (design): rotation keeps other devices signed in by default, and deletion needs only the cookie (PLAUSIBLE risk)

- Code: `RotateIn.sign_out_other_devices = False`; `delete_owner` requires the cookie and the phrase, not the key.
- Scenario: a user rotates after a suspected key leak and leaves the box unticked. The attacker's already-linked device
  keeps a valid cookie. The behaviour matches D7.1, so this is not a code defect. Note too that whoever holds a stolen
  cookie can irreversibly delete all of the account's records.
- Fix: default to signing out other devices, or force it when the user gives "key leaked" as the reason. Consider asking
  for the recovery key before account deletion.

### 12. INFO: the public status page exposes aggregate alert timing (PLAUSIBLE)

- `alert_display` (created to first shown, p95), `alert_creation` and `pending_filings` are public. With very few owners,
  they reveal when an owner viewed the inbox. Consider reporting only the state and the target when the sample is small.

## REFUTED (checked, no defect)

| Area | Why it holds |
|---|---|
| `fa_owner` vs `fa_session` confusion | The formats differ (`uuid.gen.hmac64` vs `hex32.sig`), the owner signature carries the `fa_owner:v1\0` context label, parsing is strict (canonical UUID, no leading zeros, ASCII-only signature, `compare_digest`), and the generation is checked against the store. |
| IDOR across owners | Every work SQL statement filters `owner_id`, including the `is_head` and `withdrawn` subqueries and `records_in_lineages`. Every alerts statement filters `owner_id`: rules, `FOR UPDATE` locks, audit, watchlists, inbox, shown and read. Another owner's id returns `404`, not `403`. |
| Cursor tampering | A cursor only moves the position inside the owner's own `WHERE owner_id`. Decode errors give `422`. |
| Body size | Starlette 1.6 `RequestBodyLimitResponder` lets the nested limit replace the 64 KB limit only inside `LargeBodyRoute` (`POST /records`). Every other route keeps 64 KB. |
| Exact-bytes readback | DB CHECKs bind `body_sha256` and `body_chars` to the stored `body`. A raw NUL fails strict JSON before the DB. The returned meta comes from the stored row. |
| `set_config` scope | `is_local = true`, and both pools use `autocommit=False`, so the flag lives only for the delete transaction. |
| `work_records` immutability | UPDATE, DELETE, cascade from `work_owners` and `TRUNCATE … CASCADE` are all rejected (5434 probe). |
| Key and cookie leakage | Keys travel only in POST bodies and `no-store` responses. The validation handler does not echo input. Redaction covers `fa1_…` and owner-cookie values. No key appears in a URL. The proxy access log records method, path and status. |
| CSRF | Every POST, PUT and DELETE under work and alerts requires `X-Requested-With`. There is no CORS middleware. The desktop proxy rejects a foreign `Origin` on non-GET requests, including the preflight `OPTIONS`. |
| `shown_at` only on first write | `coalesce` in Postgres; a guarded update in memory. |
| Version conflicts | Rule edits require a matching version. A watchlist PUT with no version against an existing list returns `409`. |
| Cascade on owner deletion | `watchlists`, `alert_rules`, `alert_rule_changes`, `alert_events` and `work_owner_payers` all cascade inside the purge transaction (Postgres). |
| `/api/status` per-owner data | No owner, filing or accession identifiers, only aggregates (see the INFO note in finding 12). |
| Proxy Host check | Exact match on `127.0.0.1:port` or `localhost:port`. A missing Host is rejected. IPv6 is not bound. |
| Static path traversal | No percent-decoding, only `Component::Normal` path parts, embedded files in Tauri. |
| Request smuggling and header injection | hyper and `http` validate headers. Hop-by-hop headers and the `Connection`-named headers are stripped both ways. Host is reset by reqwest. |
| Set-Cookie rewrite | Drops only `Domain` and `Secure`, keeping `HttpOnly`, `SameSite`, `Path` and `Max-Age`. |
| Owner routes in the cache | The `/api/work` and `/api/alerts` prefixes are Never, and `no-store` blocks storage (but see finding 7). |
| Notifier cookie storage | Kept in memory only. Logs carry the alert id and the error, never the cookie. |
| HTML export | Content is escaped with `html.escape` and served as an attachment with `no-store`. |

## Not verified

- Whether production sets `SESSION_SECRET`. `fly.toml` documents it, but without it each machine signs owner cookies with
  a random secret, and devices would be silently unlinked on every deploy.
- The Postgres side of finding 2 (row growth in `work_owner_payers`), which was established by reading the code only.
- The Tauri shell's proxy wiring. Only the standalone binary and the library were read.

## Fixes (2026-10-15, Python and SQL findings)

Each fix is its own local commit on `build/session-3` (not pushed). Each regression test was run against the
pre-fix source and failed, then passed after the fix. The Rust findings (7 and 8) were fixed separately in `a9ddcac`
by the proxy builder and are not covered here.

| Finding | Commit | What changed | Regression tests |
|---|---|---|---|
| 1. Unlimited accounts, write limit bypass | `4c769bc` | `POST /api/work/owner` is limited to 5 an hour per client address and to a process-wide ceiling (`WORK_OWNER_CREATIONS_PER_HOUR`, default 300). Record saves, withdrawals, and alert rule and watchlist writes also pass a per-owner limiter (60 a minute) on top of the per-session limiter. A refused request returns `429 rate_limited` with `no-store`. | `tests/test_work_abuse_limits.py` (7 fail before the fix; the on-Fly control passes either way) |
| 5. `/owner/link` address limit spoofable off Fly | `4c769bc` | `work.client_address` trusts `Fly-Client-IP` only when `FLY_APP_NAME` is set and otherwise uses the socket peer. The link and owner-creation limits both use it. | `test_the_link_address_limit_ignores_a_spoofed_fly_client_ip_off_fly`, `test_a_spoofed_fly_client_ip_is_ignored_off_fly` |
| 2. Payer-link thread before validation, unbounded | `8b62f70` | `ask` calls `link_answer_payer` only after body validation and the readiness check pass, so a 422 never triggers it. A link already recorded today is skipped before any thread starts. At most 2 writers run at once, and a busy link is dropped with a debug log. Each owner is capped at 200 new links a day. The link is still best effort, and `fa/pipeline.py` is unchanged. | `tests/test_answer_payer_link.py` (the 422 case fails before the fix on the assertion: `['conv-attacker-1']` was recorded) |
| 3. `/api/status` stampede | `44c151a` | The snapshot rebuild is single-flight: one caller rebuilds and concurrent callers wait, then reuse the result. The alert probe borrows the alert store's pooled work connection. The corpus probes already used the corpus pool. | `tests/test_status_api.py::test_concurrent_requests_after_expiry_build_the_snapshot_once` (8 builds before the fix, 1 after), `::test_the_alert_probe_returns_its_pooled_connection` |
| 4. Rule audit not append-only against cascade or TRUNCATE | `7c48f03` | Adds the new migration `sql/work/019_alert_audit_immutable.sql`; 017 and 018 are unchanged. `alert_rule_changes` always rejects UPDATE, and rejects DELETE and TRUNCATE (direct or by cascade) unless `fa.work_purge = on`. `alert_rules` DELETE and TRUNCATE need the flag, because rules are withdrawn, never deleted. `work_owners` DELETE and TRUNCATE need the flag too, which covers an owner with no records. `PostgresWorkStore.delete_owner` already sets the flag first. `fa/user_work/schema.py` already applies every `sql/work/*.sql`. Applied to 5434 with `scripts/migrate.py --work`. | `tests/integration/test_alert_audit_immutable_database.py` (4 of the 5 erase paths succeed without 019; `truncate work_owners cascade` was already blocked by the `work_records` trigger) |
| 6. Retry ignores metadata; a planted tombstone id makes withdraw a no-op | `b898396` | Both stores compare kind, subject, lineage_id, parent_ids, schema_version and client_created_at (as an instant; a time without a zone is stored and compared as UTC) and return 409 on any difference. Withdraw returns `409 record_conflict` unless the record under the tombstone id is this record's own tombstone. | `tests/test_user_work_store.py::StoreContract::test_the_same_bytes_with_other_metadata_conflict_and_never_overwrite` (memory and Postgres), `tests/test_user_work_api.py::test_a_retry_with_the_same_body_and_other_metadata_is_a_conflict`, `::test_a_record_planted_under_the_tombstone_id_makes_withdraw_a_conflict`, `::test_withdraw_refuses_a_tombstone_id_that_holds_something_else` |
| 9. Demo deletion leaves alert data | `207cb36` | In demo mode, `DELETE /api/work/owner` also calls `MemoryAlertStore.delete_owner`. On Postgres the cascade already removes the data, and the route never opens the alert pool. | `tests/test_alerts_api.py::test_deleting_the_account_in_demo_mode_clears_its_alert_data` |
| 10. A cursor without a timezone gives a 500 | `207cb36` | Both cursor decoders (work records and the alert inbox) reject such a cursor with the existing cursor errors (`422 invalid_cursor` and `422 invalid_alert_request`), the same answer as any malformed cursor. | `tests/test_user_work_api.py::test_a_record_cursor_without_a_zone_is_a_client_error`, `tests/test_alerts_api.py::test_an_inbox_cursor_without_a_zone_is_a_client_error` |

Existing tests changed with the new contract (none was weakened):

- `tests/integration/test_alerts_evaluator_database.py::test_an_owner_deletion_removes_rules_events_and_audit` now deletes
  the owner under `fa.work_purge = on`, as the real purge path does. Since 019, a delete without the flag is rejected by
  design. The assertion is unchanged.
- `::test_the_migrate_command_applies_017_and_018_once` now expects 019 in the ledger.
- `tests/integration/test_alerts_support.py` applies every work migration after 017.
- `tests/conftest.py` resets the research-account limiters around every test.

Runs on 2026-10-15:

- Unit suite (`pytest tests --ignore=tests/integration`): 6694 passed and 56 skipped.
- Integration suite on 5434 (`filings_analyst_test`): 96 passed.

Open items:

- No global stored-characters ceiling was added.
- `WORK_DATABASE_URL` is not yet separated from the corpus database in production.
- TRUNCATE has not been revoked from the application role.
- The INFO findings 11 and 12 are unchanged.
- The `019` migration is not applied to production; that needs the production migration gate.
