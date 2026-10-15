# Session 4 progress log

Slice-by-slice record for phases 9, 10 and 11 ([protocol](../AUTONOMOUS-BUILD-SESSIONS.md), [brief](SESSION-4-BRIEF.md)). Re-read after any context summary.

## 2026-10-15

- **Start (20:20Z).** Branch `build/session-4` from `origin/codex/full-workspace` @ bff7b85 in worktree `silly-rhodes-9384db`.
- **M4 live measurement.** `fa-s3-m4db` and Session 3's poller, local API (8540) and headless inbox were still running. The window passed 2 hours at 20:21:23Z. A check at 20:22Z gave 7 events, all shown on the web, with accepted → created p95 1.13 min and accepted → shown p95 1.61 min. The run is left to its planned end. A background task writes the final report at 22:23Z for the window 18:21:23Z–22:22:00Z, and then the container is removed (S8.4 §4). Python for the report: the main checkout's `.venv` (system `python3` lacks psycopg).
- **Phase 9 inventory** ([S9-INVENTORY](../collaboration/S9-INVENTORY.md)), `sonnet`/`medium`: the work and alerts subset passed 488/488 at bff7b85.
- **Phase 9 spec** ([PHASE-9-SPEC](../collaboration/PHASE-9-SPEC.md)):
  - spaces with viewer, author, reviewer and admin roles;
  - `fai1_` invite codes stored as hashes;
  - exact-version copies into immutable `space_items`;
  - an append-only `space_events` trail with a per-space `seq`;
  - decisions bound to the SHA-256, with `seen_seq` stale-review protection;
  - revocation enforced in SQL, including the evaluator's fan-out insert;
  - D9.6 account deletion.
  - Acceptance checks T1–T12. New items: Q15 (shared items after account deletion), G11 (verified identity), and G8 extended to migrations 019 and 020.
- **Brief** [SESSION-4-BRIEF](SESSION-4-BRIEF.md). Committed 5227542 and pushed to `build/session-4`.
- **Builders launched (opus/high, background, disjoint files):**
  - phase 9 server (D9.1–D9.9, T1–T9 server side);
  - phase 10 preparation (task set v1, protocols, no-spend runs, cost model, launch readiness);
  - phase 11 webview profiling against Chromium and WebKit, with a decision rule fixed before measuring.

## Next

1. Finalize M4 at 22:23Z, then mark `live-delivery-measured` and remove `fa-s3-m4db`.
2. Review the phase 9 server hunks myself (migration 020, membership and role SQL, the evaluator insert, the deletion transaction). Then launch the phase 9 web builder.
3. Run a security review of the sharing surface (T11).
4. Read the phase 10 and 11 reports; add their external items to PENDING-APPROVALS.
