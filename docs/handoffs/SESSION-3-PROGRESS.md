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
