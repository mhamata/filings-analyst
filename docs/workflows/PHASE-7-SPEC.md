# Phase 7 spec: research workflows and durable work

Written 2026-10-15 by the Session 3 main loop from [the inventory](PHASE-7-INVENTORY.md) and row 7 of [the build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Shared worker facts: [SESSION-3-BRIEF](../handoffs/SESSION-3-BRIEF.md). Binding decisions: DECISIONS-v1.2 lines 561–695 (investigations, recovery) and §10 (sessions, CSRF).

## Client outcome

An analyst investigates a company, records a thesis as checks that grade themselves against filed figures, and saves dated versions. Those versions survive a cleared browser and open on another device. The analyst exports a memo, a table and a cited answer from one saved version, and every sourced claim in them carries its citation and date. Their own judgment stays labelled as theirs. Today all of this lives in one browser's `localStorage`, so it is lost when site data is cleared or the analyst changes device.

## Exit evidence (row 7) and how each part is shown

| Row 7 requirement | Acceptance | Status at spec time |
|---|---|---|
| Self-grading thesis checklists | W4 | browser-only grader exists (`web/src/terminal/windows/thesis.ts`) |
| Saved workspaces | W3 (terminal layouts and investigations saved to the account and restored) | browser-only |
| Server-side notes and history | W1, W2, W3 | none |
| Exports (memo, table, cited answer) on real data | W5, W6 | browser Markdown/CSV only, not checked claim by claim |
| Every claim keeps its citation and date | W5 export lint at 100% on real-data exports | not measured |

Phase 7 is complete when W1–W6 pass. Production use needs gate G8 (apply the migration to Supabase production), so the phase can at best be **complete except gate G8**. A freshly generated paid answer for the cited-answer export would be G5. W6 uses a recorded saved answer when one exists.

## Decisions (to be recorded in DECISIONS-v1.2 as a dated entry when verified)

**D7.1 A research account identified by a recovery key, not by the browser session.**
- `fa_session` cookies are per browser, last 30 days and vanish with cleared site data, so they cannot carry durable work.
- An *owner* is created explicitly. The server returns a recovery key once:
  - `fa1_` plus lowercase unpadded base32 of 32 bytes from `secrets.token_bytes`.
  - The server stores only `sha256(key)`, which is unique and indexed. A fast hash is adequate for 256 random bits.
- The browser holds a signed `fa_owner` cookie:
  - The value is `<owner_uuid>.<generation>.<hmac>`. The HMAC is computed with `SESSION_SECRET` under the distinct context label `fa_owner:v1`, so a session signature can never validate as an owner cookie.
  - Attributes: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` per `SESSION_COOKIE_SECURE`, Max-Age 400 days.
- Linking another browser or device: the user enters the key. The server looks up the hash and sets the cookie.
- Rotating: the user gets a new key, and may also choose "sign out other devices", which increments `generation`. Cookies with an older generation then fail.
- Keys and owner cookies never appear in URLs or logs. Add a redaction pattern for `fa1_` to `api/redaction.py`. Every owner response sets `Cache-Control: no-store`.
- This is an account without personal data. Phase 9 can bind owners to real identities. It does not establish authorship authentication, team access or reviewer approval.

**D7.2 Owner endpoints** (all POSTs need the existing `X-Requested-With` header and pass the write limiter):

| Endpoint | Behaviour |
|---|---|
| `GET /api/work/owner` | `{linked, created_at, record_count, stored_chars}`, never the key |
| `POST /api/work/owner` | Create an owner and set the cookie. Return `{recovery_key}` once. `409` if a valid owner cookie is already present |
| `POST /api/work/owner/link` `{recovery_key}` | `204` and set the cookie. A wrong key returns a generic `401`. Dedicated limit: 5 attempts per minute per session and 30 per hour per client address |
| `POST /api/work/owner/rotate` `{sign_out_other_devices}` | Requires the owner. Returns the new key once and reissues this device's cookie |
| `POST /api/work/owner/unlink` | Clear the cookie on this device |
| `DELETE /api/work/owner` `{confirm: "delete all my saved research"}` | Requires the owner. Removes the owner and all of its records, rules, watchlists and alert events in one transaction. The user's own explicit request; documented in PRIVACY.md |

**D7.3 Immutable records with exact readback.**
- Schema: an additive migration `sql/017_user_work.sql`.
- `work_owners` columns: `owner_id uuid pk`, `key_hash bytea unique`, `generation int`, `created_at`, `last_seen_at`.
- `work_records` columns: `owner_id`, `record_id uuid`, `kind`, `subject` (ticker or null), `lineage_id uuid`, `parent_ids uuid[]`, `schema_version int`, `client_created_at timestamptz`, `created_at timestamptz default now()`, `body text`, `body_sha256 bytea`, `body_chars int`. Primary key `(owner_id, record_id)`.
- **Body.** The exact JSON text the client stored, kept as `text` and not `jsonb`, so the bytes are preserved. Validate that it parses as JSON.
- **Immutability.** A trigger rejects every `UPDATE`. `DELETE` is allowed only inside the owner-deletion transaction, which sets `fa.work_purge = on` locally.
- **Kinds.** `investigation_version`, `note_version`, `thesis_version`, `thesis_grade`, `workspace_layout`, `answer_snapshot`, `pin_snapshot`, `tombstone`.

**D7.4 Record endpoints:**

| Endpoint | Behaviour |
|---|---|
| `POST /api/work/records` | Body `{record_id, kind, subject, lineage_id, parent_ids, schema_version, client_created_at, body}`, where `body` is the exact JSON **string**. Returns `{record_id, sha256, chars, created_at, status: "created"\|"existing"}`. The same id with the same bytes is idempotent (`existing`). The same id with different bytes returns `409` and never overwrites. Bounds: 4,000,000 characters per record (the existing investigation bound), and per-owner quotas of 20,000 records and 200,000,000 characters (`413`). For `investigation_version`, the body's `id` must equal `record_id` and its `investigationId` must equal `lineage_id` |
| `GET /api/work/records?kind&subject&lineage_id&include_withdrawn&limit&cursor` | Metadata only, newest first. `is_head` is true when no record of the owner names it as a parent |
| `GET /api/work/records/{record_id}` | Metadata, the exact `body` string and `sha256` |
| `POST /api/work/records/{record_id}/withdraw` | Writes a `tombstone` record that names it. Withdrawn records are hidden unless `include_withdrawn` is set. Nothing is rewritten |
| `GET /api/work/export/investigations?ids=` | The version-1 investigation transfer envelope that `parseInvestigationBackup` in `web/src/features/research/investigationTransfer.ts` accepts. It holds every saved update of the selected investigations, so the existing restore preview and explicit restore are reused unchanged. A shared fixture is produced by pytest and parsed by vitest |

Another owner's record returns `404`, never `403`, so existence is not revealed. No owner means `401`.

**D7.5 Stores.**
- `fa/user_work/` with a `WorkStore` protocol and two implementations:
  - `PostgresWorkStore` on `WORK_DATABASE_URL`, which defaults to `DATABASE_URL`. A separate URL keeps user work off the read-only corpus locally and lets production place it later.
  - `MemoryWorkStore` for `APP_MODE=demo`. It is not durable, and the UI says so.
- `WORK_STORE_ENABLED`: on in demo; in live, on only when set. Deploying this code before G8 then exposes nothing broken.
- `scripts/migrate.py` must be able to apply 017 to the work database.
- One contract test suite runs against both implementations. Postgres is used when `TEST_DATABASE_URL` is set: CI already has it, and the local disposable database is `postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test` in container `fa-s3-workdb`.

**D7.6 Client sync keeps local-first guarantees.**
- **Explicit Save.** Saving an investigation update first does the existing local save and readback. Then it mirrors the exact stored JSON string to the server. It compares the returned `sha256` with its own SHA-256 of those bytes, using WebCrypto. The states shown are "Saved on this device" plus "Saved to your research account (verified)", "Account copy not confirmed — Retry", or "Not saved to an account". A server failure never blocks or alters the local save. A retry is idempotent.
- **Notes, thesis checklists, terminal layouts and saved answers.** Saved to the account as dated versions on explicit actions: "Save note version", "Save checklist", "Save layout as…", and saving an answer.
- **Restore from account.** Fetches the transfer envelope and opens the existing restore preview. Restoring stays an explicit action.
- Drafts stay local.

**D7.7 Thesis checklists grade themselves on the server.**
- `POST /api/work/thesis/grade` with `{ticker, checks: [{id, metric, comparator, threshold, unit}]}` returns `{graded_at, ticker, results: [{id, verdict: "met"|"missed"|"cannot_grade", value, unit, period_label, period_end, accession, form, filed_at, evidence_id, reason}]}`.
- It reads the same company-metrics service the terminal shows, so it adds no new financial calculation.
- Verdicts must equal the browser `gradeCheck` for the same inputs. One shared JSON fixture is run by vitest and pytest.
- Consensus, guidance and call-commentary checks stay `cannot_grade` and name the missing source (G3).
- A grading run can be saved as an immutable `thesis_grade` record linked to its `thesis_version`. That gives a dated grade history.
- A checklist can name an `investigation_id`.
- Phase 8 re-grades saved checklists when new filings arrive.

**D7.8 Exports from one saved version** (server-side, reproducible from stored bytes):
- **Route.** `GET /api/work/records/{id}/export?format=md|html|csv&audience=private|client&include=<sections>`.
- **Memo** (md and html) from an `investigation_version`.
  - The header names the version id, its saved date and "Prepared from saved version …".
  - A *sourced claim* is any line that states a figure, an excerpt or an answer sentence. Each one carries `[S#]` markers. Each `[S#]` resolves to a source entry with the issuer, form, accession or publisher, the document date (filed or published), the period where relevant, the link, and the date captured into the investigation.
  - The author's own text (working view, assumptions, open questions, reconsideration conditions, supporting or opposing classifications) is printed under "Author's judgment" and is never presented as a sourced claim.
- **Client audience.** Excludes the author's-judgment sections and private notes unless `include` names them. The default is question, selected attachments and sources.
- **Table** (`csv`, UTF-8 with BOM). One row per figure in the version's pins and table snapshots. Columns: `label, value, unit, period, period_end, concept, issuer, form, accession, filed, evidence_id, captured_at`.
- **Cited answer** (md) from an `answer_snapshot`. The answer text keeps its citation markers, followed by sources with dates.
- **Export lint.** `fa/user_work/export_lint.py` checks that every sourced-claim line has at least one marker, that every marker resolves to a source with a document date and a captured date, and that there are no orphan sources. Tests and the W6 run use it.
- No XLSX: it would add a runtime dependency, and the CSV opens in spreadsheet tools.

## Acceptance checks

| Id | Check |
|---|---|
| W1 | Store contract on both backends: exact-bytes readback (`sha256` and body equality); idempotent retry; `409` on different bytes; the trigger rejects `UPDATE` and an unflagged `DELETE`; bounds and quotas (`413`); owner isolation (`404`); withdraw tombstones; owner deletion purges everything in one transaction |
| W2 | Owner: the key is returned once; link sets the cookie; a wrong key gives `401` and hits the rate limit; a tampered or wrong-context cookie is rejected; rotate with sign-out invalidates old-generation cookies; unlink; `no-store` headers; the key never appears in captured logs |
| W3 | Web (demo API, Playwright): saving an update mirrors to the account and shows verified; an interrupted server save shows unconfirmed and the retry is idempotent; a fresh browser context links with the key, restores through the preview, and gets byte-identical versions; a terminal layout saved and restored; a note version saved and listed |
| W4 | Thesis: server/browser grader parity on the shared fixture; grade history saved; real-data grading for Ford (F) and A-Mark/Gold.com from the local corpus, each result with an evidence id, period and filing date |
| W5 | Exports: private and client memo, table CSV, cited answer; the client export omits the author's-judgment sections and private notes; lint passes at 100% |
| W6 | Real-data journey (HF-9/HF-10, Gold.com): local live API on the read-only corpus with the work store on the disposable database. Create the investigation from real filing evidence, save V1 and V2 to the account, open a new browser context, link, restore, export all three formats, and lint. Report in `docs/workflows/S7-ACCEPTANCE.md` |

## Out of scope here

- Team sharing, roles and review (phase 9).
- Email or other outbound delivery.
- XLSX and PDF files (the browser print path remains).
- Changing how investigations are normalised in the browser.
