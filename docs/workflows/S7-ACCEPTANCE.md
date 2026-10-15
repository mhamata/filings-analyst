# Phase 7 acceptance: W3 (demo) and W6 (real data)

Recorded 2026-10-15 by the Phase 7 web builder on `build/session-3`. Local
runs only; nothing deployed. Production use still needs gate G8 (work-store
migration on Supabase production). W1, W2, W4 and W5 are in
[S7-SERVER-REPORT](S7-SERVER-REPORT.md); the web side is described in
[S7-WEB-REPORT](S7-WEB-REPORT.md).

| Check | Status | Evidence |
|---|---|---|
| W3 web on the demo API (memory store, labelled "Not durable") | **Verified** | `web/e2e/research-account.spec.ts`, 2 tests, passed in the full demo suite (220 passed) |
| W6 real-data journey, Gold.com (GOLD, CIK 1591588) | **Verified** (rerun 2026-10-15T18:44Z after the CSV fix db901b7) | `web/e2e-work/gold-account-journey.spec.ts`, 2 passed; memo, client memo, HTML and cited answer lint 100%; both CSV tables pass the row lint (37/37 rows with accession, filed date and captured date; X-Export-Lint `pass; rows=37; errors=0`) |

## W3: demo API

Command (from `web/`, after `npm run build`):

```bash
PYTHON="/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" npx playwright test e2e/research-account.spec.ts
```

What the spec shows, step by step:

1. **Save update → verified.** A research account is created from the
   Investigations index ("Research account" disclosure; the key is shown once).
   Saving an investigation update first completes the existing local save and
   readback, then the exact stored string is sent to `POST /api/work/records`;
   the status reads "Saved on this device" and "Saved to your research account
   (verified)" once the server's `sha256` equals a WebCrypto SHA-256 of the
   same bytes.
2. **Interrupted save → not confirmed → retry → verified.** With
   `page.route` aborting the POST, the second update is still saved locally
   ("Update 2" shown) and the status reads "Account copy not confirmed —
   Retry". After the route is removed, "Retry account save" sends the same
   bytes again (server answers 200/201) and the status turns verified.
3. **New context restores byte-identical.** A second browser context with no
   storage and no cookies links with the recovery key, uses "Restore from
   research account" (server envelope → the existing strict parser → the
   existing restore preview: "1 investigations · 2 records"), restores, and the
   restored versions serialise to exactly the original stored strings. The
   account bodies (`GET /api/work/records/{id}`) equal the originals too.
4. **Layout saved and restored.** In the terminal NOTE window ("Research account
   and saved layouts"), "Save layout to account" stores the current
   `fa-terminal-v1` state; after the density is changed, "Restore layout: Prep
   desk" returns the local `fa-terminal-v1` state to exactly the saved state.
5. **Note version saved and listed; checklist graded and saved.** "Save note
   version" stores a dated `note_version` (listed under "Note versions");
   "Save checklist" stores a `thesis_version` and a server `thesis_grade`
   (listed under "Grade history"); the window shows "Graded on the server at …".

Screenshots: [verified](screenshots/s7-w3-verified.png), [restored in a new context](screenshots/s7-w3-restored.png).

## W6: Gold.com on the read-only local corpus

### Environment

- API: `uvicorn api.main:app --port 8533` serving the built `web/dist`,
  `APP_MODE=live`, `OPENAI_API_KEY=` (empty), `WEB_ENRICH=0`,
  `ALLOW_PUBLIC_INGEST=0`, `WATCHER_ENABLED=0`, a random `SESSION_SECRET`.
- Corpus: `DATABASE_URL` from the main checkout's `.env`, loaded by a small
  launcher without printing it, with `options=-c default_transaction_read_only=on`
  appended, so every corpus transaction was read-only.
- Work store: `WORK_STORE_ENABLED=1`,
  `WORK_DATABASE_URL=postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test`
  (container `fa-s3-workdb`), after `python scripts/migrate.py --work`
  ("Database schema is current").
- Readiness: `/api/runtime` reported `LIVE · XBRL`, `availability: healthy`,
  `live_ready: true`. **No readiness workaround was needed**: the work
  migrations now live in `sql/work/` (commit 5853bf7), so the corpus ledger
  check no longer expects 017/018. (The first request right after start can
  report `unavailable` while readiness is computed; the spec polls for
  `healthy`.)
- Spend: `POST /api/answers` returned 409 (no key). No answer was generated
  (gate G5 untouched); the cited answer is the retained snapshot
  `tests/fixtures/user_work/answer-snapshot.json`.

### Commands

```bash
# from the worktree root; the launcher sets the environment above
python scripts/migrate.py --work
python -m uvicorn api.main:app --host 127.0.0.1 --port 8533 &
cd web && npm run build && npx playwright test -c playwright.work.config.ts
python -I docs/workflows/logs/s7-w6-lint.py docs/workflows   # run with the repo root on sys.path
```

The server was started and stopped inside the same shell command as the run.

### Rerun after the CSV fix (2026-10-15T18:44:41Z – 18:44:45Z)

The first run (18:25:56Z) found open issue 1 below. After the server fix
(commit db901b7: derived table rows carry their inputs' filings, and the CSV is
linted row by row), the Phase 7 server builder reran the same spec unchanged,
with the same environment, except that the web app was built into the
scratchpad (`vite build --outDir <scratchpad>/dist`, served through `WEB_DIST`)
so the shared `web/dist` was not rebuilt, and the launcher passed the
read-only option as `options=-c%20default_transaction_read_only%3Don`. The
tables and files below are from the rerun; the first run's files are in git
history (commit d56db5d).

### Results (rerun 2026-10-15T18:44:41Z – 18:44:45Z)

| Step | Result | Evidence id |
|---|---|---|
| Real filing evidence | Two sentences pinned from GOLD's 10-K, accession `0001193125-25-200462`, filed 2025-09-11 (`is_synthetic: false`) | `pin-29dc7c8d-99ad-4c14-ab63-a87489a57f87`, `pin-dc7c6ed2-0434-4b55-bd5d-fad63a799ce9` |
| Investigation (HF-9) | "Gold.com earnings quality (W6)" with the two pins and the retained answer attached | `investigation-20fdecfb-17d5-4f1a-813b-a3a90bd6b20f` |
| V1 saved and verified | "Saved to your research account (verified)" | `update-78dc6204-9b6f-4c9d-891f-b890fcec3bc6` |
| V2 saved and verified (HF-10) | Adds the author's working view | `update-a9dea8e3-9d62-4111-b8ab-9df31177f19d` |
| New context: link, restore | Preview "1 investigations · 2 records", "2 records added"; restored strings equal the originals byte for byte | `restoredByteIdentical: true` in [s7-w6-run.json](s7-w6-run.json) |
| Restored V2 account status | Verified in the new context (account bytes equal the restored bytes) | screenshot below |
| Retained answer saved to the account | Verified | `answer-0b0f6a2e-5d1c-4c1e-9a7b-000000000001` |

Exports (files in [s7-w6-exports/](s7-w6-exports/), headers from the live responses):

| Export | File | X-Export-Lint | Offline lint |
|---|---|---|---|
| Memo, private (md) | `update-a9dea8e3-….md` | `pass; claims=8; sources=39; errors=0` | pass, 8/8 claim lines carry markers (100%), 14 markers |
| Memo, client (md) | `client-update-a9dea8e3-….md` | `pass; claims=8; sources=39; errors=0` | pass, 100%; no "Author's judgment" or "Private notes" section and no working-view text |
| Memo, private (html) | `update-a9dea8e3-….html` | `pass; claims=8; sources=39; errors=0` | pass, 100% |
| Table (csv) | `update-a9dea8e3-….csv` | `pass; rows=37; errors=0` | pass: BOM and CRLF; 37 rows, each with an accession, filed date and captured date; derived rows `F945`, `F1041`, `F698` now carry their inputs' accessions (for example F945: `0001193125-26-215252; 0001193125-26-041321`), the latest input filed date (2026-05-11), a `derivation` column and a `source_note` |
| Cited answer (md) | `answer-0b0f6a2e-….md` | `pass; claims=4; sources=37; errors=0` | pass, 4/4 claim lines (100%), 10 markers |
| Answer table (csv) | `answer-0b0f6a2e-….csv` | `pass; rows=37; errors=0` | pass, same 37 rows |

Logs: [Playwright](logs/s7-w6-playwright.log), [offline lint](logs/s7-w6-export-lint.log), lint script [s7-w6-lint.py](logs/s7-w6-lint.py).
Screenshots: [V2 verified](screenshots/s7-w6-v2-verified.png), [restore preview in the new context](screenshots/s7-w6-restore-preview.png), [restored V2 with exports](screenshots/s7-w6-restored-exports.png).

### Open issues found by W6

1. **Resolved by db901b7 (rerun above).** CSV derived rows lacked a filing date (server export,
   `fa/user_work/exports.py`, outside this slice). Three rows with
   `form=derived` (evidence `F945` net cash from operations, `F1041` capital
   expenditures, `F698` net income) have empty `accession` and `filed`. The
   memo resolves the same values through their formula inputs and passes the
   lint, but the CSV does not apply "a derived value without its own date uses
   its latest input filing, labelled so". Row 7 says every claim keeps its
   citation and date, so W5/W6 for the table format stays open until the CSV
   carries the latest input filing (labelled) for derived rows and the lint
   (or a CSV check) enforces it.
2. **The investigation table repeats the answer table.** The two GOLD pins are
   text excerpts without values, so the investigation CSV's rows all come from
   the attached answer (identical bytes to the answer CSV). Expected by the
   D7.8 rules; noted so the identical hashes are not mistaken for a bug.
