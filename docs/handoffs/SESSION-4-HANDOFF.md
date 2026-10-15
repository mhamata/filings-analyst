# Session 4 handoff (from Session 3)

Written 2026-10-15 by the Session 3 main loop ([protocol](../AUTONOMOUS-BUILD-SESSIONS.md)). Session 3 owned phases **6 Tauri 2 desktop and web release**, **7 Research workflows and durable work** and **8 Monitoring and alerts**. Session 4 owns phases **9 Collaboration and permissions**, **10 Evaluation, pricing and launch** and **11 Native UI (conditional)**.

The slice-by-slice log is [SESSION-3-PROGRESS.md](SESSION-3-PROGRESS.md). The shared worker brief is [SESSION-3-BRIEF.md](SESSION-3-BRIEF.md). The binding decisions are in the dated entry "October 15, 2026 — desktop shell, research account and server alerts" at the end of `docs/DECISIONS-v1.2.md`.

## 1. Phases Session 3 owned

| # | Phase | Status | Evidence |
|---|---|---|---|
| 6 | Tauri 2 desktop and web release | **Complete except gate G7** (signing identities, production updater key, public update feed) | [Spec](../desktop/PHASE-6-SPEC.md), [builder report](../desktop/S6-BUILDER-REPORT.md), [install and update](../desktop/S6.3-REPORT.md), [Windows CI logs](../desktop/logs/), [security fixes](../desktop/S6-SECURITY-FIXES.md). E1–E8 pass, detailed below |
| 7 | Research workflows and durable work | **Complete except gate G8** (apply the `sql/work` migrations to production and set `WORK_STORE_ENABLED=1`) | [Spec](../workflows/PHASE-7-SPEC.md), [server report](../workflows/S7-SERVER-REPORT.md), [web report](../workflows/S7-WEB-REPORT.md), [acceptance W1–W6](../workflows/S7-ACCEPTANCE.md), [thesis grades on real data](../workflows/S7.4-THESIS-REPORT.md) |
| 8 | Monitoring and alerts | **Complete except gates G8–G10, and the full M4 window.** The live measurement had run 1 h 41 min of the required 2 h when this was written; it continues to about 22:22Z. M1–M3, M5 and M6 pass | [Spec](../monitoring/PHASE-8-SPEC.md), [server report](../monitoring/S8-SERVER-REPORT.md), [web report](../monitoring/S8-WEB-REPORT.md), [replay](../monitoring/S8.3-REPLAY-REPORT.md), [SLOs](../monitoring/SLO.md), [live measurement](../monitoring/S8.4-LIVE-DELIVERY.md) |

**Phase 6 (E1–E8):**
- The desktop app is a Tauri 2 shell around `rust/fa-desktop-proxy`, a loopback proxy. It serves the same `web/dist` and forwards `/api` to the hosted service.
- **Cache.** An allowlisted offline cache in SQLite. `/api/runtime` is stored only as an offline fallback.
- **Same UI (E3).** The demo Playwright suite passes 212/212 through the proxy.
- **macOS arm64.** Install, load, signed update 0.1.0 → 0.1.1 with relaunch, tampered-signature rejection, and an offline relaunch serving saved pages.
- **Windows.** CI run 38782920227 passed 13 of 13 checks: silent NSIS install, load, notify, update and tamper rejection.
- **cl100k (E8).** No `fa-ingest` in the desktop tree, so the cl100k ranks question (Q14) does not block this build.
- **Security fixes after review.** Decoded-path classification, cross-site refusal, and same-origin-only cookie learning (46 proxy tests).

**Phase 7 (W1–W6):**
- **Research account.** A recovery-key account: only `sha256(key)` is stored; the `fa_owner` cookie has its own HMAC context and a generation.
- **Records.** Immutable work records hold the exact JSON text. A trigger rejects updates and unflagged deletes.
- **Browser sync.** Local-first, with SHA-256 confirmation. Restore goes through the existing preview.
- **Thesis grading.** A server grader with 86-case parity against the browser grader.
- **Exports.** Memo (private and client), table CSV and cited answer, with a claim and CSV lint.
- **Real-data journey.** Gold.com on the read-only corpus: all six exports lint clean.

**Phase 8:**
- **Server.** Discovery from the EDGAR current feed and submissions into a ledger outside the corpus; a cursor evaluator; owner-scoped rules, watchlists and inbox; the terminal `ALRT` window and the classic pane; public `/status` and `/api/status`; and a cost-per-account report.
- **Replay.** 135/135 known events (0 missed, 0 duplicates), all 7 S4.9 recasts, and 93/93 events after a simulated outage.
- **Live delivery.** M4 against live SEC data on this Mac, with 501 rules, an isolated work database, a local live API and a headless `ALRT` inbox. Interim results, 18:21–20:02Z: 3 events.
  - Accepted → created: p50 0.78 min, max 1.01 min. Every event meets the ≤ 10 min SLO.
  - CAT's 8-K: accepted → shown in 1.44 min.
  - Two after-close 8-Ks (ABBV, IBKR) had been created but not yet shown at the cut-off.
  - The finalizing command is in [S8.4 §4](../monitoring/S8.4-LIVE-DELIVERY.md).

## 2. What changed and what is deployed

- **Branch.** `build/session-3` in worktree `.claude/worktrees/heuristic-elion-94bd48`, from 9c5ec9f. `origin/codex/full-workspace` is fast-forwarded to the last CI-green commit; see §6.
- **Deployed: nothing.** Production still runs release v68. Nothing was signed, migrated in production, or enabled on Fly.
- **Code commits, newest first, by slice** (`git log --oneline 9c5ec9f..origin/build/session-3`; docs commits omitted):

  | Slice | Commits |
  |---|---|
  | Security fixes | 207cb36, b898396, a9ddcac, 7c48f03, 44c151a, 8b62f70, 4c769bc |
  | Phase 7 export fix | db901b7 |
  | Phase 8 web | 7ee0dc0, 7426c22, 16a3550, 28d1c3f, 28de805, c0f63b4, 02642b0 |
  | Phase 8 server | f8658fe, cce8923, f95caf4, 5853bf7, 86c3c8c, fca9a50, 4668b67, 8bc36b6, 131008f |
  | Phase 7 web | 7de2690, a7c6599, e588652, 6615c82, 302c421, b3a003c, cab0c01, 7eac764, 6a584b4, c5dc03e |
  | Phase 7 server | c5fd0f4, d197e47, 18ee6ff, ef1bab1 |
  | Phase 6 | 017ee86, f3096b5, 5c5a53a, 20e3bd6, 2c5fe68, c33d529, b71ff46, 328279e |
  | API types | f8f4790 |

## 3. Open defects and restrictions

**New in Session 3:**
- **Desktop.**
  - Two sights need a person: the macOS notification banner (the unsigned app's notification permission prompt must not be answered by an agent) and the in-window offline banner.
  - Clicking a notification does not navigate: the plugin gives no click callback on desktop.
  - The Fetch Metadata fallback (Origin or Referer) for macOS older than 13.4 is not observed in a packaged app.
  - Intel and universal macOS builds are untested.
  - The build folders `desktop/src-tauri/target` (1.2 GB) and `rust/target-proxy` (0.7 GB) are kept for rebuilds. Delete them if disk runs low.
- **Research account.**
  - Cross-device durability is verified locally only (G8).
  - Restore from account lists at most 50 investigations.
  - Exports do not yet render calendar preparations or answer report tables.
  - The first `/api/runtime` right after server start can report `unavailable`.
  - Record ids are text, not UUIDs, because the browser uses prefixed ids. This departs from the spec, as recorded.
  - Owner deletion needs only the cookie and the typed phrase, per the spec.
- **Alerts.**
  - Guidance alerts flag Items 2.02 and 7.01 without comparing guidance, because no cited, dated guidance values exist.
  - `figure_revised` fires only when a company's facts are next loaded, so it is not real-time.
  - The thesis rule calls private phase 7 grader functions, and its checklist id is typed by hand.
  - QM's alert count covers browser rules only.
  - `ALRT` is reachable by command only, not from a default page.
  - Alerts are not wired into the watcher process or `fly.toml` (G9).
  - API availability is unmeasured until an external probe exists (G10).
  - Public status shows aggregate delivery timing, which with very few users could hint at when someone looked at their inbox.
- **Operations.** At 2026-10-15 18:20:36Z the local Docker containers `filings-analyst-db` and `fa-s3-workdb` received a clean fast shutdown from an unknown source. Both were restarted. The alert poller now survives such a restart (f8658fe).
- **Carry-over.** The quiet-machine rerun of `docs/rust/logs/s5p2-bench.sh` (milestone `rust-core-speed`) is still pending. The 1-minute load stayed between 2.5 and 4.6 all session, from macOS daemons and the Claude app.

**Carried from Sessions 1 and 2, unchanged:** the full list is in [SESSION-3-HANDOFF.md §3](SESSION-3-HANDOFF.md):
- the Q13 derived-Q4 withholding;
- the latent 8-K same-year-end gap;
- the CVS H1 2018 recast;
- TKO and BKNG items;
- ingest defects I1–I3;
- the Rust flags (do not set `FA_CORE=rust` or `FA_INGEST=rust` in production without a decision);
- edge-cache freshness, shutdown ordering, and drift between the deploy docs and `fly.toml`.

## 4. Pending approvals

See [PENDING-APPROVALS.md](PENDING-APPROVALS.md).
- Gates G2–G6 are carried. G7–G10 are new: signing and the update feed; the production migration of `sql/work` plus `WORK_STORE_ENABLED`; deploy and run alerts in production, including resolving the `WATCHER_ENABLED` contradiction; and an external uptime probe.
- Questions Q1–Q13 are carried; Q14 is new (cl100k licence for any binary that embeds it).
- Human items now include the two desktop sights.

## 5. What else needs to be built

**Inside phases 6–8 (small, no gate):**
- Finalize M4 ([S8.4 §4](../monitoring/S8.4-LIVE-DELIVERY.md)): one report command after the window ends, then remove the `fa-s3-m4db` container.
- Rerun the quiet-machine benchmark for `rust-core-speed` when the 1-minute load is under 2.
- `ALRT` on a default terminal page (a layout decision).
- Notification click-through, which needs a plugin callback.
- Calendar preparations and answer report tables in exports.

**Waiting on you (gates):**
- G7: signing, the updater key and the update feed.
- G8: the production migration of `sql/work`.
- G9: deploying this branch and running alerts in production.
- G10: an uptime probe.
- Carried: G2–G6, Q1–Q14, and the human checks.

**Phase 9: collaboration and permissions** (goal items 9 and 12):
- Teams or shared spaces.
- Roles: author, reviewer, viewer.
- Sharing one exact saved version.
- Review and approval trails as immutable records.
- Revocation that also stops alert delivery.
- Organisational knowledge and integrations only where client evidence justifies them.

**Phase 10: evaluation, pricing and launch** (goal items 13–15):
- The representative benchmark.
- Real-client usability sessions.
- Measured reduction in effort and cost.
- A dated competitive evaluation before any superiority claim.
- Most of these are external: clients, a competitor account and timed manual baselines.

**Phase 11: native UI** (conditional): profile the desktop webview. Build only if it is the bottleneck; otherwise record the numbers and skip.

## 6. Next steps for Session 4

1. **Start.**
   - Load `token-conservation`, then read [AUTONOMOUS-BUILD-SESSIONS.md](../AUTONOMOUS-BUILD-SESSIONS.md), this file, `AGENTS.md` and [PENDING-APPROVALS.md](PENDING-APPROVALS.md).
   - Read the last entry of `docs/DECISIONS-v1.2.md` before touching access, sharing or persistence.
   - Create `build/session-4` from `origin/codex/full-workspace` in your own worktree.
   - If `fa-s3-m4db` still exists, finalize M4 first ([S8.4 §4](../monitoring/S8.4-LIVE-DELIVERY.md)) and verify milestone `live-delivery-measured`.
2. **Phase 9: collaboration and permissions** (goal items 9 and 12).
   - Build on the research account. An owner is today a single anonymous principal.
   - Phase 9 needs:
     - teams, or shared spaces;
     - roles (author, reviewer, viewer);
     - sharing of an exact saved version, never a mutable latest;
     - review and approval trails as immutable records;
     - revocation, which stops access and alert delivery.
   - Inviting real people and creating real accounts are gates. Build the mechanics and test them with local test owners.
   - Organisational knowledge and integrations only where client evidence justifies them (goal item 12): record that, absent evidence, they are not built.
   - Re-run a security review of the sharing surface; cross-owner access is the main risk.
3. **Phase 10: evaluation, pricing and launch** (goal items 13–15). Mostly external:
   - representative clients, usability sessions, an independent evaluation, a competitor account (spend), and timed manual baselines (a person with a timer).
   - Prepare the benchmark harness runs that need no paid spend, the task matrix and the evaluation protocol. Mark each external item blocked.
   - Never make a superiority claim without dated evidence (AGENTS.md).
4. **Phase 11: native UI (conditional).**
   - Profile the desktop webview against the browser on the terminal's heaviest windows: interaction latency, frame time and memory.
   - Skip the phase with the numbers recorded unless the webview is the bottleneck.
5. **End.** Write `docs/handoffs/FINAL-REPORT.md`.

## 6a. Facts not to rediscover

- **Databases.**
  - Corpus: Docker `filings-analyst-db` on 127.0.0.1:5433, read-only. `DATABASE_URL` is in the main checkout's `.env`; never print it.
  - Disposable test database: container `fa-s3-workdb` on 5434, database `filings_analyst_test`, user `filings`, local-only password `filings_local_only`. Integration tests may drop tables there.
  - Live-measurement database: `fa-s3-m4db` on 5435, database `fa_m4_live`. Keep it only while its report is being checked; then `docker rm -f fa-s3-m4db` (it is ours, created this session).
- **Migrations.**
  - Work-store migrations live in `sql/work/` (017 research account, 018 alerts, 019 audit immutability). They are applied with `python scripts/migrate.py --work`, to `WORK_DATABASE_URL`, which falls back to `DATABASE_URL`.
  - The corpus ledger and health check ignore them. Never edit an applied migration; add a new number.
- **Running locally.**
  - The live API on the corpus without model calls: `APP_MODE=live OPENAI_API_KEY="" WORK_STORE_ENABLED=1 WORK_DATABASE_URL=… WEB_DIST=<a frozen copy of web/dist> CACHE_DIR=<scratch>` with uvicorn.
  - Serve a frozen `WEB_DIST` copy whenever builders may rebuild `web/dist` concurrently.
  - The alerts worker is `python -m fa.alerts migrate | run --once | run --poll | seed-universe` ([server report §4](../monitoring/S8-SERVER-REPORT.md)). Set `CACHE_DIR` to a scratch directory: the main `.cache/edgar` is read-only.
- **Desktop.**
  - The proxy is `CARGO_TARGET_DIR=rust/target-proxy cargo test -p fa-desktop-proxy`. The Tauri app is in `desktop/src-tauri`, its own workspace, with `CARGO_TARGET_DIR=desktop/src-tauri/target`.
  - Ephemeral updater keys are generated per test in the scratchpad and never committed.
  - The Windows job is `.github/workflows/desktop.yml`. It runs on pushes touching `desktop/**`, `rust/fa-desktop-proxy/**` or itself.
- **Web.**
  - Regenerate types with `python -m api.openapi > web/openapi.json && cd web && npm run types`. The main loop commits `web/src/api/types.ts` once per server change, so builders do not.
  - Demo e2e is now 220 tests. Restore `docs/terminal/screenshots/terminal-dock.png` after e2e runs.
- **Builders.**
  - Give them disjoint files; tell them never to stop, restart or recreate Docker containers.
  - Isolate long live runs on their own container.

## 7. Goal-progress timestamp and final CI

- The checklist shows `updatedAt` **2026-10-15T20:02:53Z**.
- CI is green on all six jobs at 3e26771 (run 38793400927), which is published to `codex/full-workspace`. The Windows desktop job is green at 4be595c (and was at 0e76c18).
- Commits after 3e26771 are docs only (progress, reports and this handoff). They are pushed to `build/session-3` and fast-forwarded to `codex/full-workspace`.

## 8. Starting prompt for Session 4

> Session 4 of the autonomous build. Load the token-conservation skill, then read docs/AUTONOMOUS-BUILD-SESSIONS.md and follow it. Your phases are 9, 10 and 11 in its session map. Start from docs/handoffs/SESSION-4-HANDOFF.md. Work in this session's own worktree on a new branch build/session-4 from origin/codex/full-workspace. Work autonomously within the standing authorization and stop only at the gates listed in docs/handoffs/PENDING-APPROVALS.md.
