# Phase 7 server report: research account, records, thesis grading, exports

Recorded 2026-10-15 by the Phase 7 server builder on `build/session-3`.
Scope: the server side of [PHASE-7-SPEC](PHASE-7-SPEC.md) (D7.1–D7.5, D7.7,
D7.8; W1, W2, server parts of W4 and W5). Implemented and tested locally on
the disposable database; **not deployed**. Production needs gate G8.

## Status

| Check | Status | Evidence |
|---|---|---|
| W1 store contract (both backends) | **Verified** | One contract class (`tests/test_user_work_store.py::StoreContract`) runs on the memory store (25 tests) and on Postgres (`tests/integration/test_user_work_store_database.py`, 32 tests incl. trigger tests). Exact bytes and SHA-256, idempotent retry, 409 on different bytes, trigger rejects UPDATE / unflagged DELETE / TRUNCATE / deleting an owner without the flag, digest check constraint, bounds and quotas (413), owner isolation (404), tombstones, purge in one transaction |
| W2 owner | **Verified** | `tests/test_user_work_api.py` (47 tests) and `tests/test_user_work_owner_keys.py`: key returned once, link sets the cookie, generic 401, 5/min per session and per-address limits (429), tampered and wrong-context cookies rejected, a session cookie never validates as an owner cookie, rotate with sign-out invalidates old-generation cookies and the old key, unlink, `no-store`, CSRF on every POST/DELETE, caplog test shows keys and cookies never reach logs |
| W4 server parts | **Verified (with a readiness workaround)** | Parity: 86 shared cases in vitest and pytest. Grade history saved. Real data for F and GOLD: [S7.4-THESIS-REPORT](S7.4-THESIS-REPORT.md) |
| W5 server parts | **Verified on real-shaped fixtures** | `tests/test_user_work_exports.py` (memo md/html private and client, CSV, cited answer; client omits judgment and notes; lint 100%); API returns `X-Export-Lint: pass`. Fixtures are records the browser code itself wrote from the retained Ford / Gold.com answer and Gold.com filing citations |
| W3, W6 | Not in this slice | Web builder; W6 is blocked by the open issue below |

## Open issue (blocking W6, and a deploy hazard before G8)

**Live readiness requires every `sql/*.sql` in the database ledger.**
`fa/operations.py` (`serving_readiness_snapshot`, `health_snapshot`) expects
all files from `db.SQL_DIR.glob("*.sql")`. With `sql/017_user_work.sql` (and the
alerts builder's `sql/018_alerts.sql`) checked in, the read-only local corpus
reports `LIVE · UNAVAILABLE: missing migrations: 017_user_work.sql,
018_alerts.sql`, and so would production after a deploy but before G8. That
contradicts "deploying this code before G8 exposes nothing broken". The W4 run
patched the expectation in its measurement script only. Options for the main
loop (I did not change `fa/operations.py`, outside my scope):

1. Move work-account migrations to their own ledger directory (for example
   `sql/work/017_user_work.sql`, and 018 with it, since 018 references
   `work_owners`), applied by `scripts/migrate.py --work`, and teach readiness
   to check them only when `WORK_STORE_ENABLED` is on.
2. Keep them in `sql/` and make readiness treat the work migrations as
   required only when the work store is enabled.

Either way the spec's path `sql/017_user_work.sql` or the readiness rule
changes; this needs a decision.

## Endpoints (all under `/api/work`; every response `Cache-Control: no-store`)

Errors use the app envelope `{"error": {"code", "message"}}`. Every POST and
DELETE needs `X-Requested-With: filings-analyst` (403 `csrf`) and passes the
session write limiter (30/min, 429 `rate_limited`). No owner: 401 `no_owner`.
Another owner's record: 404 `not_found`. Store disabled: 503
`work_store_disabled` (except `GET /owner`, which answers `enabled: false`).

| Method and path | Request | Success |
|---|---|---|
| `GET /owner` | — | 200 `{enabled, durable, linked, created_at, record_count, stored_chars}` |
| `POST /owner` | — | **201** `{recovery_key}` and `Set-Cookie: fa_owner`; 409 `owner_exists` if this device is linked |
| `POST /owner/link` | `{recovery_key}` | **204** and cookie; 401 `invalid_key` (same for malformed and unknown); 429 after 5/min per session or 30/h per address (`Fly-Client-IP`, else socket peer) |
| `POST /owner/rotate` | `{sign_out_other_devices: bool}` | 200 `{recovery_key}`; this device's cookie is reissued; with sign-out, other devices get 401 |
| `POST /owner/unlink` | — | 204, cookie cleared (no owner needed) |
| `DELETE /owner` | `{confirm: "delete all my saved research"}` | 200 `{deleted_records}`; 422 `confirmation_required` |
| `POST /records` | `{record_id, kind, subject, lineage_id, parent_ids, schema_version, client_created_at, body}` | **201** created / **200** existing: `{record_id, sha256, chars, created_at, status}`; 409 `record_conflict`; 413 `record_too_large` / `quota_exceeded`; 422 `invalid_record` |
| `GET /records` | `kind, subject, lineage_id, include_withdrawn, limit (1–200, default 50), cursor` | 200 `{records: [meta], next_cursor}` newest first |
| `GET /records/{record_id}` | — | 200 meta plus `body` (the exact string) |
| `POST /records/{record_id}/withdraw` | — | 201 / 200 (idempotent) `RecordSavedOut` of the tombstone |
| `GET /records/{record_id}/export` | `format=md\|html\|csv`, `audience=private\|client`, `include=question,evidence,judgment,notes,sources`, `attachments=<attachment ids>` | 200 file with `Content-Disposition: attachment` and `X-Export-Lint: pass; claims=N; sources=N; errors=0` (md/html); 422 `unsupported_export` |
| `GET /export/investigations` | `ids=<investigation ids, comma-separated, ≤50>` | 200 `application/json` version-1 backup envelope; 404 if any id has no saved update |
| `POST /thesis/grade` | `{ticker, checks: [{id, metric, comparator, threshold, unit?}], investigation_id?, save_as?: {record_id, thesis_version_id}}` | 200 `{graded_at, ticker, investigation_id, metrics_snapshot_at, is_synthetic, results, saved}`; `save_as` needs an owner (401) and an existing `thesis_version` (404) |

### JSON contracts the web builder needs

- **Record meta** (`GET /records` items and the base of `GET /records/{id}`):
  `{record_id, kind, subject, lineage_id, parent_ids, schema_version,
  client_created_at, created_at, sha256, chars, is_head, withdrawn}`.
  `sha256` is lowercase hex of the UTF-8 body bytes, so the browser compares it
  with `crypto.subtle.digest("SHA-256", new TextEncoder().encode(body))`.
  `is_head` ignores tombstones.
- **Ids** are text, not UUIDs: the browser pattern `^[A-Za-z0-9:_-]{1,160}$`
  (`update-<uuid>`, `investigation-<uuid>`, `answer-<uuid>`). This deviates
  from D7.3's `uuid` column types on purpose; `owner_id` is a UUID.
- **Client kinds**: `investigation_version, note_version, thesis_version,
  thesis_grade, workspace_layout, answer_snapshot, pin_snapshot`. `tombstone`
  is server-written only. `subject` must match `^[A-Z0-9][A-Z0-9.-]{0,11}$`.
- **`investigation_version` checks** (beyond D7.4): the body must equal the
  stored `InvestigationVersion` with `id == record_id`, `investigationId ==
  lineage_id`, `ticker == subject`, `parentVersionIds == parent_ids`,
  `schemaVersion == schema_version`. Send exactly what
  `localStorage["fa-investigation-update-v1:<id>"]` holds.
- **Body**: must be one strict JSON value (no NaN/Infinity, no repeated keys,
  depth ≤ 64), ≤ 4,000,000 characters. Only this route accepts request bodies
  above 64 KB (up to 16 MiB).
- **Thesis checks**: `comparator` is the browser's `op` (`">="` or `"<="`).
  `unit` is optional (`"%"`, `"pp"`, `"$"`); when given it must match the
  metric. Result: `{id, metric, label, comparator, threshold, verdict
  (met|missed|cannot_grade), state (browser met|missed|na|pend), text (the
  browser's text), value, unit, period, period_label, period_end, accession,
  form, filed_at, evidence_id, reason}`. `reason` is null for met/missed.
- **Saved grade body**: the same payload plus `thesis_version_id`, stored as
  `thesis_grade` with `parent_ids: [thesis_version_id]` and
  `lineage_id` = the checklist's lineage.
- **Restore envelope**: `{format: "filings-analyst-investigations",
  schemaVersion: 1, id: "backup-<uuid>", createdAt, scope:
  "selected-investigations", records: [{kind: "version", record,
  persistenceAtExport: "saved"}], warnings}`; records sorted by id, each spliced
  from the stored bytes. Withdrawn versions are left out; a missing parent adds
  the browser's incomplete-history warning. `parseInvestigationBackup` accepts
  it unchanged (`web/tests/work-envelope-fixture.test.ts`).
- **Owner cookie**: `fa_owner=<owner uuid>.<generation>.<hmac-sha256 hex>`,
  HMAC over `fa_owner:v1\0<uuid>.<generation>` with `SESSION_SECRET`;
  HttpOnly, SameSite=Lax, Path=/, Max-Age 34,560,000, Secure per the session
  rules. The browser never reads it; use `GET /owner`.

## Exports (D7.8)

- Memo from an `investigation_version`. Header: "Prepared from saved version
  <id> · saved <createdAt> · account copy recorded <server time>". Sections:
  Research question (literal), Evidence (sourced claims), Author's judgment
  (working view, assumptions, open questions, reconsideration conditions,
  evidence classifications), Private notes (attachment notes), Sources.
  Private default: all; client default: question, evidence, sources.
- Sourced claims: one line per filed figure, formula, excerpt, answer
  paragraph or economic reading, each with `[S#]`. Each source lists issuer,
  form, accession (or publisher), document date (filed or published; a derived
  value without its own date uses its latest input filing, labelled so),
  period, link (https only), captured date with its saved snapshot id, and
  evidence id. Formula inputs are cited as `[S#]` in the source entry, so no
  source is orphaned.
- Cited answer from an `answer_snapshot`: answer paragraphs keep their
  original markers (`[D4]`); sources are keyed by those ids, followed through
  formula inputs.
- CSV: BOM, CRLF, columns `label, value, unit, period, period_end, concept,
  issuer, form, accession, filed, evidence_id, captured_at, derivation,
  source_note` (the last two added by db901b7); one row per figure
  with a value in pins, saved-answer references and economic readings;
  text cells beginning with `= + - @` are prefixed with `'`.
- Not rendered: calendar preparations (the memo says they are retained in
  the saved version) and answer `report` tables.
- Derived table rows (fix db901b7, found by W6): `accession` lists every
  input filing's accession (stored input order through derived inputs, then
  stored `derivation_sources`; joined with "; "), `filed` is the latest input
  filed date, `derivation` repeats the stored formula, inputs, `derived_from`
  and sources, and `source_note` says when the snapshot lacks inputs or a
  filing. Nothing is recomputed.
- `fa/user_work/export_lint.py`: `lint_csv` requires each row to have an
  accession or a `source_note`, a filed date and a captured date
  (`X-Export-Lint: pass; rows=N; errors=0` for CSV). For md/html: claim lines need a marker, markers resolve,
  sources have document and captured dates, no orphans; HTML is reduced to the
  same lines.

## Files

New: `sql/017_user_work.sql`, `fa/user_work/{__init__,models,store,postgres,owner_keys,thesis,exports,export_lint,transfer,schema}.py`,
`api/work_schemas.py`, `api/routes/work.py`,
`tests/test_user_work_{store,thesis,transfer,exports,owner_keys,api}.py`,
`tests/integration/test_user_work_{store,api}_database.py`,
`tests/fixtures/user_work/{investigation-v1,investigation-v2,answer-snapshot,pin-snapshot}.json`,
`web/tests/{work-envelope-fixture,thesis-parity-fixture}.test.ts`,
`web/tests/fixtures/user_work/{thesis-parity,investigation-envelope,investigation-envelope.digests}.json`,
`docs/workflows/S7.4-THESIS-REPORT.md`, `docs/workflows/S7.4-thesis-grades-2026-10-15.json`, this report.
Changed: `fa/config.py` (`WORK_DATABASE_URL`, `WORK_STORE_ENABLED`,
`WORK_RECORD_MAX_CHARS`, `WORK_OWNER_MAX_RECORDS`, `WORK_OWNER_MAX_CHARS`),
`scripts/migrate.py` (`--work`), `api/main.py` (router registration),
`api/redaction.py` (`fa1_…` and owner-cookie patterns), `docs/PRIVACY.md`
(research account and deletion).

The shared web fixtures live under `web/tests/fixtures/` because Vite's
file-access rules deny vitest reads outside `web/`; pytest reads them there.
The browser-written fixtures were produced once by a throwaway vitest script
(deleted) that ran the real `createInvestigationStore`, `createResearchPin`
and `snapshotAnswer` on `web/tests/fixtures/peer-answer-retained.json`.

## Tests run (2026-10-15, CPython 3.14.6)

| Suite | Result | Log |
|---|---|---|
| `pytest tests --ignore=tests/integration -q -x` at c5fd0f4 | 6596 passed, 32 skipped | `/tmp/claude-502/s7/unit.log` |
| Same suite at 97768dc (after the alerts, status and desktop builders' commits) | 6623 passed, 56 skipped | `/tmp/claude-502/s7/unit-final.log` |
| `pytest tests/integration -q` (TEST_DATABASE_URL = disposable DB, all migrations applied by `scripts/migrate.py`) | 63 passed at c5fd0f4, 70 passed at 97768dc (33 are this slice's) | `/tmp/claude-502/s7/integration.log`, `integration-final.log` |
| `npx vitest run tests/work-envelope-fixture.test.ts tests/thesis-parity-fixture.test.ts` | 91 passed | `/tmp/claude-502/v1.log` |
| `npx tsc --noEmit` (web) | clean | `/tmp/claude-502/tsc.log` |

`scripts/migrate.py` and `scripts/migrate.py --work` both ran against the
disposable database; `--work` reports "Database schema is current" after the
full ledger, as the shared ledger intends.

## Other notes for review

- Owner cookie: `fa/user_work/owner_keys.py` (`OwnerCookieSigner.parse`:
  three parts, canonical UUID, generation digits without a leading zero,
  64-char ASCII signature, `hmac.compare_digest`). The route checks the
  generation against the store (`_current_owner`).
- The routes reuse two private helpers from `api/session.py`
  (`_SECRET`, `_secure_cookie`) so the owner cookie shares the session
  secret and Secure rules; a public accessor there would be tidier.
- Per-address link limit uses `Fly-Client-IP` when present. Behind Fly that
  header is set by the proxy; elsewhere a client could set it, leaving the
  per-session limit as the bound. Keys carry 256 random bits.
- `scripts/migrate.py --work` applies only `017_user_work.sql`
  (`fa/user_work/schema.py: WORK_MIGRATIONS`); if 018 moves with it, add it there.
- The tombstone id is derived (`tombstone-<uuid5(owner:record)>`), so a repeated
  withdraw returns `existing`.
- `docs/terminal/screenshots/terminal-dock.png` shows as modified in the
  worktree; this slice did not touch it.
