# Session 3 progress log

Slice-by-slice record for phases 6, 7 and 8 ([protocol](../AUTONOMOUS-BUILD-SESSIONS.md), [brief](SESSION-3-BRIEF.md)). Re-read after any context summary.

## 2026-10-15

- **Start.** Branch `build/session-3` from `origin/codex/full-workspace` @ 9c5ec9f in worktree `heuristic-elion-94bd48`.
- **Scouting.** Three `sonnet`/`medium` inventories: [phase 6](../desktop/PHASE-6-INVENTORY.md), [phase 7](../workflows/PHASE-7-INVENTORY.md), [phase 8](../monitoring/PHASE-8-INVENTORY.md).
- **Specs.** [Phase 6](../desktop/PHASE-6-SPEC.md) written.
- **Carry-over.** The quiet-machine benchmark rerun (`rust-core-speed`) needs a 1-minute load under 2. At 13:23 local the idle load was 2.5 (mostly the Claude desktop app), so it is deferred.
- **Specs.** [Phase 7](../workflows/PHASE-7-SPEC.md) (recovery-key research account, immutable exact-bytes records, server thesis grader, exports with a claim lint) and [phase 8](../monitoring/PHASE-8-SPEC.md) (discovery ledger from the EDGAR current feed and submissions, cursor evaluator, inbox, status and SLOs, cost report) written. Gates G7–G10 and Q14 added to [PENDING-APPROVALS](PENDING-APPROVALS.md).
- **Builders launched (opus/high).**
  - Phase 6: proxy, Tauri app, E1–E8.
  - Phase 7: server (store, owner, records, grader, exports).
  - Phase 8: server (discovery, evaluator, replay, status, cost). It waits for `docs/workflows/S7-SERVER-REPORT.md` before touching `api/main.py`.
  - Web builders for phases 7 and 8 follow once the server contracts land. The main loop regenerates `web/src/api/types.ts` once before them.
- **Disposable work DB.** Docker container `fa-s3-workdb` (pgvector 0.8.1, pg16) on 127.0.0.1:5434, database `filings_analyst_test`, user `filings`, local-only password `filings_local_only`. Remove it at session end.
- **Pushed.** ec0c575 to `build/session-3` and `codex/full-workspace`.
- **Phase 7 server verified** (builder report [S7-SERVER-REPORT](../workflows/S7-SERVER-REPORT.md)): W1, W2, W4 and W5 on the server side. The main loop reviewed the owner keys, cookie signing, link limits, record conflict and purge paths, and the immutability trigger.
- **Decision.** Work migrations moved to `sql/work/` (f95caf4). The corpus ledger and health check no longer expect them, so a deploy before G8 stays healthy. They are applied with `scripts/migrate.py --work`.
- **Phase 8 server verified** ([S8-SERVER-REPORT](../monitoring/S8-SERVER-REPORT.md), [replay](../monitoring/S8.3-REPLAY-REPORT.md)): M1, M2, M3, M5 (server part) and M6. The main loop reviewed the answer-route payer link: a best-effort daemon-thread dependency, with `fa/pipeline.py` untouched.
- **Phase 6** ([builder report](../desktop/S6-BUILDER-REPORT.md)):
  - Passing: E1–E3, E4 on macOS, E5 apart from the offline relaunch, E7 up to the plugin call, and E8.
  - D6.4 amended (ddf7bb7): `/api/runtime` is served only as an offline fallback.
  - The builder is resumed on that and on the first Windows CI run.
- **API types** regenerated once (f8f4790). Web builders for phases 7 and 8 are running.
- **M4 live run started** at 2026-10-15T18:05:12Z:
  - Database `fa_m4_live` in `fa-s3-workdb`, with 501 `filing` rules on 8-K, 10-Q and 10-K.
  - The poller runs as a background task and logs to the session scratchpad `m4/poll.log`.
  - The recovery key for the seeded account is in the scratchpad `m4/seed.json`. It is a local test value; do not commit it.
  - The headless inbox is opened once the phase 8 web builder lands.
- **Goal progress** updated (315a4b4) with new milestones for items 5–8, 10 and 11.
- **Incident 18:20:36Z.** Docker containers `filings-analyst-db` (corpus) and `fa-s3-workdb` received a fast shutdown (exit 0, not out of memory). The cause was not found, and this session did not issue it. The first live poller died with them (`AdminShutdown`, then a lost connection in `run_once`'s rollback). This exposed a defect: the poll loop does not survive a database restart. The alerts builder is resumed to fix it. Both containers were restarted with `docker start`.
- **M4 restarted** at 2026-10-15T18:21:23Z on an isolated container `fa-s3-m4db` (127.0.0.1:5435, database `fa_m4_live`), so integration tests on 5434 cannot touch it.
  - The poller runs under a shell restart loop that logs `SUPERVISOR` lines in `m4/poll.log`.
  - A local live API runs on 127.0.0.1:8540. It uses `WEB_DIST` = a frozen copy of `web/dist` in `m4/dist` and `CACHE_DIR` = scratchpad.
  - A headless Chromium (`m4/inbox.cjs`) is linked to the seeded account with `ALRT` open for 4 hours (until about 22:22Z). It logs `shown` posts to `m4/inbox.log` and screenshots to `m4/shots/`.
  - Stop early by creating `m4/STOP`.
- **Phase 8 web verified** ([S8-WEB-REPORT](../monitoring/S8-WEB-REPORT.md)):
  - The classic pane, the `ALRT` window and `/status`.
  - vitest 2816 passed; the new e2e spec passed 6/6 with axe clean.
  - Full demo e2e: 219/220, with one failure caused by a concurrent `web/dist` rebuild; the spec passes alone.
- **Open from phase 8 web:**
  - The inbox shows the newest 50, so a burst of more than 50 between polls could hide older unseen events.
  - `ALRT` is reachable only by command, not on a default page.
  - The thesis rule's id is typed by hand.
- **Phase 6: complete except gate G7.** E1–E8 pass ([builder report](../desktop/S6-BUILDER-REPORT.md), [install/update](../desktop/S6.3-REPORT.md)).
  - Offline relaunch fixed (f3096b5).
  - Windows CI run 38782920227 at 0e76c18: 13 of 13 checks.
  - CI green at 0e76c18, which is published to `codex/full-workspace`. `build/session-3` is at 4be595c.
  - The macOS banner and the in-window offline banner are listed as human checks.
- **Fixes landed:**
  - Poller reconnect, with backoff and failed-run records (f8658fe).
  - Inbox reads every unseen alert before the newest page (7426c22..9b0f5e4).
- **Phase 7: complete except gate G8.** W1–W6 pass ([acceptance](../workflows/S7-ACCEPTANCE.md), [web report](../workflows/S7-WEB-REPORT.md)).
  - The W6 CSV defect (derived rows without sources) is fixed in db901b7, with a CSV lint. The rerun is clean.
  - The main loop reviewed `accountSync.ts`: it only reads local storage, sends the exact string and compares SHA-256; a 409 shows as unconfirmed and nothing is overwritten.
  - Dated decision entry added to DECISIONS-v1.2 (5fd31de).
  - Pushed 727a87a to `build/session-3`.
- **Security review launched** (one opus/high reviewer, read-only) over the account, alerts and proxy surfaces. Its report goes to `docs/handoffs/S3-SECURITY-REVIEW.md`.
