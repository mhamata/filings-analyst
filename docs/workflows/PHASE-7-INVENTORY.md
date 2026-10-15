# Phase 7 inventory (scout, 2026-10-15, read-only; no source edited)

Paths relative to the worktree root. Line numbers are from this worktree at 9c5ec9f. "Not checked" marks things I did not open.

## 1. Browser-local investigations (web/src/features/research)

Storage is `localStorage` only. Keys (prefix + UUID):
- `fa-investigation-draft-v1:` (investigationStore.ts:18) mutable draft, one per investigation.
- `fa-investigation-update-v1:` (investigationStore.ts:19) immutable dated version ("update").
- `fa-investigation-restore-v1:` (investigationTransfer.ts:64) restore batch journal.
- Older research store (store.ts:9-12): `fa-research-v1`, `fa-research-note-v2:` (notes, limit 50,000 chars, :13), `fa-research-pin-v2:`, `fa-research-answer-v1:` (saved answers).
- Other personal keys: `fa-economic-source-assets-v1`, `fa-economic-source-restore-receipts-v1`, `fa-economic-source-save-intents-v1`, `fa-calendar-saved-v1`, `fa-alert-rule-v1:`, `fa-headline-bookmark-v1:`, `fa-terminal-thesis-v1`, `fa-terminal-v1`, `fa-settings-v1`, `fa-web-v1`.

Schema versions: `schemaVersion: 1 | 2 | 3` on draft and version (investigationModels.ts:25, 35). 3 only when `calendarPreparations` is present (:115-117). Draft envelope `InvestigationDraft` (:34-42: id, investigationId, ticker, updatedAt, baseVersionIds, content). Version envelope `InvestigationVersion` (:24-33: id, investigationId, ticker, createdAt, parentVersionIds, generation, content). `InvestigationContent` (:14-23): title, question, workingView, assumptions, openQuestions, reviewTriggers (the reconsideration conditions), attachments (pin / answer / economic / calendar snapshots, :7-13), calendarPreparations. Bounds (:60-63): text 50,000, title 300, 64 attachments, record 4,000,000 bytes. Strict key whitelists in normalize*Draft/Version (:121, :131).

Store (investigationStore.ts, 552 lines): `createInvestigationStore(storage)` (:146), singleton `useInvestigationStore` (:549). Actions (:47-64): createInvestigation, resumeDraft, reviseVersion, updateDraft, attachSnapshot, removeAttachment, saveUpdate (readback-confirmed, returns `SaveResult`), combineDraft (merge heads), discardDraft, hydrate, retryPersistence, previewSourceSave / commitSourceSave / confirmSourceSave, previewRestore / restoreBackup. Save state is `"saved" | "unsaved" | "unconfirmed"` (investigationModels.ts:43). Cross-tab sync via `storage` event (:551).

Recovery / portability: investigationTransfer.ts (306 lines): `createInvestigationBackup` (:181), `parseInvestigationBackup` (:230), `downloadInvestigationBackup` (:247), `normalizeInvestigationBackup` (:128), `investigationAncestryProblems` (:160), `restoreRows` (:280), limits 25 MB / 10,000 records (:62-63). UI: InvestigationTransferPanel.tsx. Economic-source save recovery: economicSourceSaveJournal.ts, economicSourceSaveRecovery.ts, economicSourceRecovery.ts, economicSourceRestoreReceipts.ts, economicSourcePortable.ts, EconomicSourceSaveRecoveryPanel.tsx, useEconomicSourceSave.ts.

Markdown export: investigationExport.ts `investigationMarkdown(record, state)` (:44), `downloadInvestigation` (:69; Blob in the browser, `text/markdown`).

UI: InvestigationsSection, InvestigationEditor, InvestigationIndex, InvestigationVersionHistory, InvestigationAttachment, ResearchPane (62 lines), investigationSearch.ts, investigationNavigation.ts.

Tests (web/tests): investigation-store.test.ts, investigation-acceptance.test.ts, investigation-index.test.tsx, investigations-section.test.tsx, investigation-transfer.test.ts, investigation-transfer-acceptance.test.ts, investigation-transfer-ui.test.tsx, economic-investigation-acceptance.test.ts, economic-investigation-ui.test.tsx, economicSource*.test.ts(x) (models, portable, recovery, save journal, restore receipts, save actions, panels), calendar-preparation*.test.ts(x), research-store.test.ts, research-export.test.ts, research-pane.test.tsx, research-reading-view.test.tsx, saved-pin-index.test.tsx. E2E (web/e2e): investigations.spec.ts, investigation-recovery.spec.ts, economic-investigations.spec.ts, economicSource*.spec.ts, research-workspaces.spec.ts, research-interactions.spec.ts, research-reading-view.spec.ts, calendar-preparation.spec.ts, cross-company-pins.spec.ts.

## 2. Server side

- api/workspace_schemas.py (119 lines): Pydantic read models for filing documents only (FilingIdentity, DocumentOut, DocumentFindOut, FilingSearchOut). Not user work.
- api/watchlist_schemas.py (69 lines): WatchlistQuote/Row/Out, WatchlistFiling, WatchlistFeedOut. Routes (api/routes/watchlist.py): `GET /api/watchlist?tickers=` and `GET /api/watchlist/feed?tickers=`. The ticker list is supplied by the browser per request; nothing is stored. Only GETs.
- api/session.py (247 lines): signed `fa_session` cookie (random 128-bit id + HMAC with `SESSION_SECRET`, 30-day max age, :23-33). `Identity(session_id, user_id=None, plan="free")` (:46); docstring says accounts later replace `current_identity` (:142). CSRF header `X-Requested-With: filings-analyst` (:146). QuotaStore, FreeRetryStore, QueryOwnership (:153-241) are in-process TTLCaches, lost on deploy. Write limiter 30/min/session (:244).
- Server persistence of user work today: NONE. No route stores notes, workspaces, pins, saved answers, investigations or watchlists. The only per-user server state is (a) the LangGraph Postgres checkpointer for chat threads (fa/pipeline.py:142-152, thread id derived from session:conversation id), (b) `queries` / `ratings` (feedback), `session_usage`, `rule_events`, caches. No SQLite file found. Users are anonymous: cookie session only, no accounts, `user_id` always None.
- Keys: sent per request and never stored (DECISIONS §10). Any new store must key on `Identity.session_id` (anonymous, lost if cookie cleared or 30 days pass) until accounts exist. That is a real durability limit for "keep the work".

sql/ migrations (all idempotent `create table if not exists` style):
| file | summary |
|---|---|
| 001_schema.sql | companies, filings, documents, chunks, facts, pr_facts, queries, ratings |
| 002_indexes.sql | HNSW vector and FTS indexes |
| 003_operations_and_provenance.sql | schema_migrations, corpus_versions, ingestion_jobs, watcher_runs, operation_events, session_usage, provenance views |
| 004_ingestion_retry_policy.sql | retryable flag, max_attempts |
| 005_answer_runtime_limits.sql | cross-session usage access path |
| 006_job_queue_constraints.sql | lease/terminal-state checks |
| 007_privacy_retention.sql | content_redacted_at on queries |
| 008_ingestion_integrity.sql | company_tickers, row guardrails |
| 009_standalone_response_cache.sql | response_cache for public standalone answers |
| 010_freshness_telemetry.sql | SEC acceptance timestamp |
| 011_feedback_detail.sql | categorical and free-text feedback |
| 012_runtime_integrity_and_indexes.sql | conversation continuity triggers, hot-path indexes |
| 013_retryable_skipped_earnings.sql | recovery index for skipped earnings exhibits |
| 014_unique_live_filing_recovery.sql | bound recovery reactivation |
| 015_rule_events.sql | verifier decisions per query |
| 015_web_background_context.sql | enrichment_cache, newsroom trust (two files numbered 015) |
| optional/016_ingestion_recovery_runs.sql | ingestion_recovery_runs |

Where a user-work store could live: the local Docker corpus Postgres (127.0.0.1:5433) is read-only for builders, so a store must be (1) a new additive migration (017+, with the numbering clash at 015 noted) tested against a scratch/disposable Postgres or SQLite, never the corpus; applying it to Supabase production is a gate. Same Postgres as the app (Supabase prod, already holds queries/ratings/checkpoints) is the natural eventual home; a separate `user_work` schema or its own small DB isolates it from the corpus. Decision needed from the main loop. Not checked: whether tests have a disposable Postgres fixture.

## 3. Exports today (all browser-side; no server export route, no XLSX, no PDF file generation)

| export | format | file |
|---|---|---|
| Investigation (versioned) | Markdown | web/src/features/research/investigationExport.ts:44,69 |
| Research memo (note + pins + saved answers) | Markdown | web/src/features/research/export.ts:133 `researchMemo`, :150 `downloadMemo`; citation text via `pinReferenceText` (:92) and answerSnapshot.ts:103 `referenceText`, :137 `answerText` |
| Investigation backup | JSON | investigationTransfer.ts:247 |
| Financial statements | CSV (BOM) | web/src/features/financials/export.ts:55 |
| Disclosure tables, narrative metrics and history | CSV | company-disclosures/export.ts:122, narrative-export.ts:53, narrative-history-export.ts:21 |
| Watchlist grid | CSV | web/src/features/grid/export.ts:31 |
| Calendar | iCal download | (calendar-export.test.ts; not opened) |
| Conversation | browser print (PDF via print dialog) | web/src/features/chat/print.ts:10 |
Terminal has no export of its own; the NOTE window uses the research store (notes) and the AI dock shows citations (dock/DockCitations.tsx). Citation ids and dates: memo, answer, and investigation Markdown carry source references (accession/filing date text built by `pinReferenceText`/`referenceText`); CLIENT-JOURNEYS says the export also carries private fields and has no client-facing brief mode (AD-9 planned). Whether every claim line carries a citation id and date was not verified line by line; tests research-export.test.ts and print-sources.test.tsx are the place to check.

## 4. Thesis checklists

- Terminal thesis checks: web/src/terminal/windows/thesis.ts. Persisted in `fa-terminal-thesis-v1` (:14), max 20 checks per issuer (:15). `CHECK_METRICS` (:21): revenue_yoy, eps_yoy, gross_margin, gross_margin_yoy, op_margin, fcf_margin, eps are graded from server company-metrics values with an evidence id; eps_vs_consensus, revenue_vs_consensus, guidance_vs_consensus, call_commentary are "cannot grade" and name the missing source (gate G3). `gradeCheck` (:74) returns met / missed / na / pend with evidenceId and period; `unitMatches` (:67); `SUGGESTED_CHECKS` (:40). UI: NOTE.tsx (`NOTEWindow` :55, AddCheck :19). Tests: web/tests/terminal-windows-b-note.test.tsx.
- Investigation `assumptions`, `openQuestions`, `reviewTriggers` (reconsideration conditions) are free text, not machine-gradable (investigationModels.ts:17-19). DECISIONS §10 lines 561-695 explicitly excludes automated challenge/monitoring.
- DECISIONS-v1.2 §9c (line 381): procedures the verifier can check, implemented in fa/review.py (analytical review: tie-outs, accruals, DSO/DIO/DPO, Beneish), plus fa/valuation.py, fa/analytics.py, fa/deltas.py (not opened). These produce recomputable cited facts in answers; they are not user-authored thesis conditions.
- Gap for phase 7: checks are browser-local, only metric thresholds, not linked to investigations, no server persistence, no history of grades over time.

## 5. History and what survives a browser restart

- Survives (localStorage, same browser/profile): investigations, notes, pins, saved answers, thesis checks, alert rules, headline bookmarks, saved calendar events, terminal layout (`fa-terminal-v1`), settings. Lost on cleared site data (DemoReset.tsx clears several) or a different browser/device; no server copy.
- Server: chat threads checkpointed in Postgres (LangGraph), keyed by session cookie + conversation id; the web chat state itself (web/src/state/chat.ts) is not a durable history list. No saved-answer or history list endpoint was found (not exhaustively checked). fa/session_memory.py is pure functions over checkpointed history (digest, merge, repeated, already_said_block) to avoid repeating sentences within a conversation; it is not a user history feature. Quota/ownership are in memory, reset on deploy.
- Query log `queries` stores questions (privacy-redacted after retention, sql/007) for grading, not for user recall.

## 6. Terminal windows (web/src/terminal)

Function codes in catalog.ts (FUNCTIONS :31; list in `FUNCTION_CODES`): DES, PROF, VAL, KPI, OWN, G, FA, ERN, EE, GUID, EVT, TR, CF, N, QM, CAL, ECO, NOTE (18; window files in web/src/terminal/windows/). Only NOTE relates to notes/thesis; there is NO INV, history, workspace or export window. Pages (catalog.ts:78-96): prep (EVT, ERN, EE, GUID, NOTE, G), live, post (includes NOTE), company, market. Layouts persist in `fa-terminal-v1`. AI dock: web/src/terminal/dock/.

## 7. Ford and Gold.com material

- Gold.com (A-Mark, CIK 1591588): docs/research-benchmark/GOLD-CLIENT-TASK-2026-09-08.md (frozen institutional question and rubric, factual working memo), GOLD-SOURCE-PACK-2026-09-08.{md,json}, GOLD-RESEARCH-EVIDENCE-2026-09-08.{md,json}. Journey HF in docs/baseline/CLIENT-JOURNEYS-v1.md uses it: HF-9 (create named investigation, line 154), HF-10 (V1/V2 save, reopen, export, verified by investigations.spec.ts, line 155), HF-11 (calendar prep), HF-12/13 planned (PM review, boundary line 160), AD-9..11 planned (client brief from one reviewed version, line 208, 213), FO-* durable decision history (line 342ff, FO-2 positions planned).
- Ford (CIK 37996): FORD-COVERAGE-VERIFICATION-2026-09-08.md (Q2 original 0000037996-26-000156 filed 2026-07-29 newer than normalized statements ending 2026-03-31), FORD-STRUCTURED-SOURCE-2026-09-08.json, ISSUER-COVERAGE-2026-09-08.{md,json}; eval/golden_analysis.jsonl mentions Ford.
- Other: HPE-CLIENT-TASK / HPE-SOURCE-PACK, PEER-EARNINGS-VERIFICATION, EARNINGS-MEANING-VERIFICATION, BASELINE-INVENTORY, eval/benchmark_tasks_v1.jsonl (+schema, benchmark_tasks.py), docs/baseline/MANUAL-BASELINE-PROTOCOL-v1.md, phase0-eval-inventory.md. Live-data replay needs approval/spend (CLIENT-JOURNEYS line 22), so phase 7 acceptance on "real data" must stay on the local read-only corpus or recorded packs.

## 8. Handoff checkpoints (docs/HANDOFF-full-workspace.md)

Last 5 `##` headings: line 3670 Checkpoint 35 (initial-source recovery, HPE readiness); 3801 Checkpoint 36 (historical recovery, twenty-issuer readiness); 3934 Checkpoint 37 (financial coverage verified; earnings meaning next); 4048 Checkpoint 38 (2026-09-08 10:02 UTC, earnings meaning, retained source versions); 4138 Checkpoint 39 (2026-09-08 10:59 UTC, peer earnings, reusable comparison records). Open items per CLIENT-JOURNEYS and DECISIONS lines 561-695: no account sync, server backup, team access, reviewer approval, authorship, persistent background monitoring; client-facing brief without private fields; readable-answer export omission defect was noted near line 3949 (check whether closed); portable restore noted near line 3967 (check).

## Suggested slicing (observations, not decisions)
1. Server store schema + API for notes/investigation versions keyed by `fa_session`, additive migration, readback-confirmed, immutable versions, tested on a disposable DB.
2. Browser sync layer that keeps localStorage as source of truth and mirrors with exact readback.
3. Thesis checks attached to an investigation, graded against Company Metrics with evidence id and period, grade history stored.
4. Export: cited-answer and table (CSV already exists) with per-claim citation id and filing date; memo with a client-brief mode excluding private fields.
5. Acceptance on Gold.com (HF-9..10) and Ford coverage notice using the recorded packs.
