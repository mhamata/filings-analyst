# Phase 7 web report: research account sync, owner UI, server grading, exports

Recorded 2026-10-15 by the Phase 7 web builder on `build/session-3`. Scope:
the web side of [PHASE-7-SPEC](PHASE-7-SPEC.md) (D7.1/D7.2 owner UI, D7.6
client sync, D7.7 in NOTE, D7.8 export buttons, layouts and note versions)
and acceptance W3 and W6. Built on the server described in
[S7-SERVER-REPORT](S7-SERVER-REPORT.md). Implemented and verified locally;
**not deployed** (production needs gate G8).

## Status

| Item | Status | Evidence |
|---|---|---|
| D7.6 sync of saved investigation updates | **Verified** | vitest `tests/account-sync.test.ts` (9); Playwright W3 |
| D7.1/D7.2 owner panel | **Verified** | vitest `tests/account-panel.test.tsx` (7); W3 and W6 create and link |
| Restore from account | **Verified** | W3 and W6: new context, existing preview, byte-identical |
| D7.7 NOTE server grading, saved checklist and grade history | **Verified** (demo) | vitest `tests/note-server-grading.test.tsx` (3); W3 step 5. Real-data grades are in [S7.4-THESIS-REPORT](S7.4-THESIS-REPORT.md) |
| D7.8 export buttons | **Verified**, CSV defect open | vitest `tests/account-exports.test.tsx` (4); W6 exports |
| Layouts and note versions in the account | **Verified** (demo) | W3 step 4 and 5 |
| W3 | **Verified** | [S7-ACCEPTANCE](S7-ACCEPTANCE.md#w3-demo-api) |
| W6 | **Verified except the CSV derived-row dates** (open issue 1) | [S7-ACCEPTANCE](S7-ACCEPTANCE.md#w6-goldcom-on-the-read-only-local-corpus) |

Phase 7 overall: W1–W5 verified by the server slice, W3 and W6 verified
here, with one open correctness defect in the CSV export (below). Phase 7 is
therefore **not yet complete**: the table export must carry a date on every
derived row before row 7's "every claim keeps its citation and date" holds
for all three formats. Gate G8 remains.

## What was built

- `web/src/api/work.ts`: client for `/api/work` on the shared `api`,
  `postJson` and `CSRF_HEADERS` (client.ts unchanged). Adds a 204 write helper,
  the envelope fetch as exact text, exports as exact bytes plus the
  `X-Export-Lint` header, cursor-following listing, and `sha256Hex` (WebCrypto).
- `web/src/features/account/`: `ownerStore.ts` (owner state from
  `GET /owner`, never persisted), `AccountPanel.tsx` (create; key shown once
  with copy, download and "I have stored the key"; link with a password-type
  field, key only in the POST body; rotate with "Sign out other devices";
  unlink; delete behind the typed phrase; "Not durable." on the demo store),
  `ExportButtons.tsx`, `account.css`.
- `web/src/features/research/accountSync.ts` and `AccountCopyStatus.tsx`: after
  `saveUpdate` returns `saved` (local save and readback done), the exact
  `localStorage` string is posted; states "Saved on this device" plus
  "Saved to your research account (verified)", "Account copy not confirmed —
  Retry" or "Not saved to an account". Failures change only this state;
  retries resend the same bytes (server `existing`). Opening a saved update
  later checks the account copy read-only (SHA-256 and body equality). A
  restored update (held in its restore journal) is checked with the bytes the
  store holds for it. Saved answers: "Save to research account" mirrors the
  answer snapshot (the store's `{version, id, answer}` wrapper is unwrapped,
  serialised exactly as the store wrote it) and offers the cited-answer and
  table exports.
- `InvestigationTransferPanel.tsx`: "Restore from research account" (shown
  once linked) loads `GET /export/investigations` for every account
  investigation (≤ 50) into the same strict parser and reviewed preview.
- `InvestigationIndex.tsx`: a "Research account" disclosure that contacts the
  server only once opened. This keeps the backup and restore panel free of
  network requests, which existing tests require (`economicSourceTransferPanel`,
  `economicSourceBackupDisclosure`).
- `web/src/terminal/windows/NOTE.tsx` and `thesis.ts`: server grading when the
  server has a work store (`serverChecks`, `gradeFromServer`, stale replies
  ignored by a grading key), browser `gradeCheck` as the fallback with a
  note; "Save checklist" (a `thesis_version` with parent = previous head, then
  `POST /thesis/grade` with `save_as`), "Grade history" (tallies from the five
  latest saved grades), "Save note version" and "Note versions"; the account
  panel in a disclosure mounted only when opened.
- `web/src/terminal/layoutAccount.ts` and `LayoutAccountControls.tsx`: "Save
  layout to account" stores `{format, name, savedAt, terminal: {state, version: 0}}`
  (the same envelope `fa-terminal-v1` holds); "Restore layout: <name>"
  validates with `validTerminalPrefs` (all five fields required) and restores
  through the terminal store, so the local format and persistence path are
  unchanged.
- Tests: `web/tests/account-{sync,panel,exports}.test.ts(x)`,
  `web/tests/note-server-grading.test.tsx`, `web/e2e/research-account.spec.ts`
  (W3), `web/e2e-work/gold-account-journey.spec.ts` with
  `web/playwright.work.config.ts` (W6, outside the default demo suite).

Not edited: `web/src/api/client.ts`, `web/src/api/types.ts`, `catalog.ts`,
`Terminal.tsx`, `main.tsx`, `features/alerts/`, `features/desktop/`, `store.ts`.

## Test runs (2026-10-15)

| Suite | Result | Log |
|---|---|---|
| `npm run lint` (tsc) | clean | `/tmp/claude-502/s7w-final/lint.log` |
| `npx vitest run` (whole suite) | 150 files, 2821 passed | `/tmp/claude-502/s7w-final/vitest.log` |
| Demo Playwright, whole suite | 220 passed (2.4 min) | `/tmp/claude-502/s7w-final/e2e.log` |
| W6 `npx playwright test -c playwright.work.config.ts` | 2 passed | [logs/s7-w6-playwright.log](logs/s7-w6-playwright.log) |
| W6 offline export lint | memo md/html, client memo, cited answer: pass at 100%; CSVs: 3 rows without `filed` | [logs/s7-w6-export-lint.log](logs/s7-w6-export-lint.log) |

`docs/terminal/screenshots/terminal-dock.png` was restored with `git checkout`
after the demo suite.

## Open issues

1. **CSV derived rows have no filing date** (`fa/user_work/exports.py`,
   server slice). Evidence `F945`, `F1041`, `F698` in both W6 CSVs have
   `form=derived` with empty `accession` and `filed`. Fix in the CSV rows (use
   the latest input filing, labelled as such, as the memo does) and add a CSV
   check to the lint. Material correctness item: keep W5/W6 open for the table
   format until fixed.
2. **Concurrent builds share `web/dist` and `web/test-results`.** One of my
   builds silently failed (`tsc -b`) on another builder's in-progress
   `catalog.ts` change, so a Playwright run tested a stale `dist`. Later runs
   rebuilt cleanly. Rebuild immediately before acceptance runs.
3. **Live readiness right after start** can report `unavailable` for the first
   request while readiness is computed; the W6 spec polls for `healthy`.
   Not a W6 blocker; worth knowing for smoke checks after a deploy.
4. **Restore from account is capped at 50 investigations** (the server's
   `ids` limit); above that the UI asks for a file backup. A paged restore can
   follow if accounts grow.
5. The account panel is reachable from the Investigations index and the
   terminal NOTE window; a dedicated settings entry would need
   `Terminal.tsx`/`main.tsx`, owned by another builder.
6. `docs/goal-progress.json` and the checklist were not regenerated by this
   worker; the main loop owns them.

## 2026-10-15 follow-up: restore from account beyond 50 investigations

Open issue 4 is **closed** by `a4f72b8` (implemented and verified in vitest and the demo e2e; not deployed).

- "Restore from research account" follows the `GET /api/work/records?kind=investigation_version` cursor to the end, with a safety cap of 10,000 saved updates. If the cap is hit, the panel says so and names a backup file for the older investigations.
- The envelope is requested in batches of at most 50 ids and 8,200 characters (`MAX_EXPORT_INVESTIGATIONS` and the `ids` `max_length` in `api/routes/work.py`). Each batch passes the strict `parseInvestigationBackup`. The batches are joined into one version-1 envelope, which goes through the unchanged parse, preview and restore path. One batch is passed through byte for byte.
- If the joined copy would exceed 25 MB or 10,000 updates, the remaining investigations are left out and the panel gives their count.
- Code: `web/src/features/research/accountRestore.ts`. Test: `web/tests/account-restore.test.tsx` (mocked 130-investigation owner: 130 listed, export requests of 50/50/30, all 130 updates restored, cap message).
- `e2e/research-account.spec.ts` was not extended (51+ saved investigations through the UI is not cheap); it passed 2/2 unchanged.
