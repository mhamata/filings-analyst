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

- **Phase 10 preparation done** ([report](../evaluation/S10-PREP-REPORT.md), commits cc44f99–4ee6025). Graded-tasks-v1 is frozen: 108 tasks on 48 corpus issuers (34 individual, 42 institutional, 32 advisor), with SHA-256 values verified by the main loop. Protocols, cost model and launch readiness are written. The no-spend run is all green. External items are gates G12–G18 (cbd1714). CI has no ruff step, and ruff is not installed in the venv.
- **Phase 9 server done** ([report](../collaboration/S9-SERVER-REPORT.md), commits 33df962, ab035ae, 4ddd2eb, 6d9c7d9, 09fdfb2, d7f70ad, eeeb1c0).
  - Tests at build time: 129 spaces API tests (105 role-matrix cases), 19 Postgres tests, unit 6847 passed, integration 115 passed, desktop proxy 47 passed.
  - The main loop reviewed:
    - migration 020: triggers, the replaced unique index (018 named it `alert_events_rule_id_dedupe_key_key`), and the nullable `owner_id` with its one-principal check;
    - `gate()`: the space row is locked, then active membership is re-checked inside the transaction;
    - the evaluator's fan-out insert;
    - the inbox, shown and read visibility filter (membership period must be active);
    - `remove_owner` inside `delete_owner`;
    - export audience forcing.
  - No defect found. Spec amended (a7eedd3): T8 now reads as stale review; alerts from an earlier membership stay hidden after a rejoin.
- **Launched (opus/high, background):** the phase 9 web builder (D9.10, T10) and an independent security review of the sharing surface (T11). The full unit and integration suites are being re-run by the main loop.

- **Phase 9 web done** ([report](../collaboration/S9-WEB-REPORT.md), commits 0fe66db–feedfcf).
  - T10: the two-account e2e passes 3/3 (classic panel and terminal `TEAM`), axe clean.
  - Vitest 2,865 passed; demo Playwright 223 passed.
  - The main loop opened the `TEAM` window in the in-app browser (demo server on 8592): space list, short ids, the unverified-names notice, share, members and invites all render.
- **Security review (T11)** ([review](../collaboration/S9-SECURITY-REVIEW.md), f57857e): no cross-space disclosure. Findings: 2 medium (F1 outsiders draining the per-space budget, F2 no per-owner cap across spaces), 8 low, 6 info. A fix builder (opus/high) is working on F1–F10.
- **CI green** at 39ab478 (CI and desktop workflows), published to `codex/full-workspace`.
- **Phase 11 decided: skip** ([profile](../desktop/PHASE-11-PROFILE.md), rule committed in 92b9c43 before measuring, data 20:46–21:25Z).
  - WKWebView against Chromium: p95 interaction 72 ms vs 44 ms (under 100 ms); worst frame 29 ms (under 33 ms); peak content RSS 751 MB vs 560 MB (under 1 GB).
  - Playwright WebKit shows the same profile, so the gap belongs to the engine, not the shell.
  - New desktop item: in 3 of 5 webview runs the first frame was about 1.2 s late at cold start; time to a rendered terminal was unchanged.

## Next

1. Finalize M4 at 22:23Z, then mark `live-delivery-measured` and remove `fa-s3-m4db`.
2. When the suites pass, fast-forward `codex/full-workspace` and check CI.
3. Read the security review, fix findings (builder), delta review.
4. Read the web report; verify T10.
6. Write FINAL-REPORT.md.
