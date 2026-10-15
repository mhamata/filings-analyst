# Final report: the autonomous build, phases 0–11

Written 2026-10-15 by the Session 4 main loop. It closes the session chain in [AUTONOMOUS-BUILD-SESSIONS.md](../AUTONOMOUS-BUILD-SESSIONS.md). Session 4 owned phases **9 Collaboration and permissions**, **10 Evaluation, pricing and launch** and **11 Native UI (conditional)**. Slice log: [SESSION-4-PROGRESS.md](SESSION-4-PROGRESS.md). Worker brief: [SESSION-4-BRIEF.md](SESSION-4-BRIEF.md).

**In one paragraph.** Every phase that can be finished on this Mac is finished and verified. What is left needs you: production changes, spend, accounts, people, or a decision. **Nothing has been deployed.** Production still runs release v68. All work is on `codex/full-workspace` (CI green), which was never merged to `main`. The gates and questions are in [PENDING-APPROVALS.md](PENDING-APPROVALS.md); §6 below orders them.

## 1. All phases

| # | Phase | Status | What it waits on | Evidence |
|---|---|---|---|---|
| 0 | Baseline and guardrails | Complete | Timed manual baselines need people (G16) | [Session 2 handoff §1](SESSION-2-HANDOFF.md) |
| 1 | Rust calculation core | Complete on its exit evidence. The speed half of the outcome is not shown | Quiet-machine benchmark rerun (load must be below 2) | [Golden parity](../rust/GOLDEN-PARITY-REPORT.md) |
| 2 | Rust gateway | Complete except gate | G2 | [Session 2 handoff §1](SESSION-2-HANDOFF.md) |
| 3 | Terminal UI in the real app | Complete except gate | G5 | [Session 3 handoff §1](SESSION-3-HANDOFF.md) |
| 4 | Coverage and sources | Complete except gate | G3 (G4 is open but not an exit item) | [Session 3 handoff §1](SESSION-3-HANDOFF.md) |
| 5 | Rust parsing, diff and search | Complete except gate | G6 | [Session 3 handoff §1](SESSION-3-HANDOFF.md) |
| 6 | Tauri desktop and web release | Complete except gate | G7 | [Session 4 handoff §1](SESSION-4-HANDOFF.md) |
| 7 | Research workflows and durable work | Complete except gate | G8 | [Session 4 handoff §1](SESSION-4-HANDOFF.md) |
| 8 | Monitoring and alerts | **Complete except gates.** M4 is finalized: 12 of 12 live 8-K alerts shown, accepted → shown at most 2.85 min (§2) | G8, G9, G10 | [S8.4 live delivery](../monitoring/S8.4-LIVE-DELIVERY.md) |
| 9 | Collaboration and permissions | **Complete except gates** | G8 (now including migrations 020–021), G11 | §2 |
| 10 | Evaluation, pricing and launch | **Prepared, not accepted.** Every exit item needs people, spend or accounts | G12–G18, G4 | §2 |
| 11 | Native UI (conditional) | **Skipped by its rule.** The webview is not the bottleneck; numbers recorded | none | §2 |

## 2. Session 4 phases

### Phase 8 carry-over: live delivery (M4)

The measurement window ran 18:21:23Z–22:22:00Z (4 h 01 min) against live SEC data on this Mac, with 501 rules ([S8.4 §4](../monitoring/S8.4-LIVE-DELIVERY.md)).
- **Events.** 12 8-K events, every one measured from SEC acceptance to shown in the web inbox.
- **Accepted → created.** p50 0.97 min, p95 2.41 min, against an SLO of 10 min.
- **Created → shown.** p95 0.65 min, against an SLO of 2 min.
- **Accepted → shown.** At most 2.85 min.
- **Runs.** 240 alert runs, none with errors.
- **Milestone.** `live-delivery-measured` is verified.
- **Scope.** This is a small local sample, not a production SLO record (G8, G9).
- **Cleanup.** The container `fa-s3-m4db` was removed afterwards.

### Phase 9: collaboration and permissions — complete except gates G8 and G11

What a team can now do, verified locally:
- An analyst shares one exact saved version (investigation, thesis, note, answer or pin) into a team space.
- A reviewer comments on it, then approves or requests changes. The decision names the reviewer, the time and the version's SHA-256.
- A newer version starts unreviewed. Approval never carries over to edited content.
- An admin invites with single-use codes, changes roles and revokes access. A revoked member loses the space, its trail and its alerts at once.

| Check ([spec](../collaboration/PHASE-9-SPEC.md)) | Result | Evidence |
|---|---|---|
| T1 Spaces, T2 role matrix | Pass. A 105-case table covers 21 endpoints × 5 callers. | [Server report](../collaboration/S9-SERVER-REPORT.md) |
| T3 Exact version, T4 immutable trail, T5 no inherited approval | Pass on the memory and Postgres stores. Direct SQL UPDATE and DELETE fail outside the purge flag. | same |
| T6 Revocation stops access and alerts | Pass, through the real evaluator insert and the inbox, shown and read queries | same |
| T7 Isolation, caches, exports, redaction | Pass. Ids from another space give 404. Every response is `no-store`, errors included (F9). The desktop proxy never caches these routes. No search or answer path reads the new tables. | same, [fix report](../collaboration/S9-FIX-REPORT.md) |
| T8 Concurrency | Pass on Postgres with threads: stale review, revocation racing a write, deadlock retry (F5) | same |
| T9 Attribution | Pass. Name and short id are shown everywhere, and "Deleted member" after account deletion. CSV exports carry provenance on every row (F10). | same |
| T10 Web | Pass. The two-account Playwright journey runs in the classic panel and in the terminal `TEAM` window, axe clean. The main loop also checked `TEAM` in the in-app browser. | [Web report](../collaboration/S9-WEB-REPORT.md) |
| T11 Security review | Done. No cross-space disclosure was found. All 2 medium and 8 low findings are fixed with regression tests. | [Review](../collaboration/S9-SECURITY-REVIEW.md), [fixes](../collaboration/S9-FIX-REPORT.md) |
| T12 Goal item 12 | Recorded: no organisational knowledge or integrations were built, for lack of client evidence | goal progress, item 12 |

Final suites on the combined code: Python unit 6888 passed, integration 125, vitest 2868, demo e2e 223. CI is green on `codex/full-workspace`. The binding decisions are the DECISIONS-v1.2 entry "October 15, 2026 — team spaces, exact-version review and revocation". PRIVACY.md describes spaces, retraction, revocation and account deletion.

### Phase 10: evaluation, pricing and launch — prepared, not accepted

Prepared ([plan](../evaluation/PHASE-10-PLAN.md), [report](../evaluation/S10-PREP-REPORT.md)):
- **Graded task set v1.** Frozen by SHA-256 manifest: 108 tasks on 48 corpus issuers, 34 individual, 42 institutional and 32 advisor. It includes fiscal irregularities, industry differences, conflicts and unanswerable questions.
- **Protocols.** Grading, usability sessions, an effort-and-cost sheet, competitive evaluation, a cost model and launch readiness.
- **No-spend run.** Every check exited 0 (2026-10-15).

Not done and not claimed:
- There is no answer key, grade, usability finding, timing, efficiency ratio or competitive result.
- No superiority claim is made.
- Launch readiness lists what is missing; **launch is not ready**.

Each external item is a gate, G12–G18.

### Phase 11: native UI — skipped by its rule

The decision rule was committed before any measurement (92b9c43). WKWebView inside the desktop app was measured against Chromium and WebKit on the heaviest terminal windows, over interleaved rounds ([profile](../desktop/PHASE-11-PROFILE.md)):

| Rule | Webview | Chromium | Holds? |
|---|---|---|---|
| p95 interaction latency > 100 ms and > 1.5× the browser | 72 ms | 44 ms | No |
| p95 frame time > 33 ms while the browser stays ≤ 16.7 ms | 29 ms worst step | 18 ms | No |
| Content memory > 2× the browser and > 1 GB | 751 MB | 560 MB | No |

Playwright WebKit shows the same profile, so the gap belongs to the engine. A native UI would not remove it.

## 3. What changed and what is deployed

- **Deployed: nothing.** No Fly change, no Supabase change, no signing, no paid calls, no messages to anyone.
- **Branches.** `build/session-4` from bff7b85. Every verified slice was fast-forwarded to `codex/full-workspace`.
- **Session 4 code commits, newest first:**

  | Slice | Commits |
  |---|---|
  | Phase 9 security fixes and CI fix | a9f9852, c00c172, 3d8cf18, 450d0c8, 0051deb, c8753f0, a880899, 9c26d53, e96d121, 8a0864e |
  | Phase 9 web | 1e7a6e7, 1771b2e, 54a5c66, 8251ca7, 0dcbec2, 428abf1, 0fe66db |
  | Phase 9 server | 09fdfb2, 6d9c7d9, 4ddd2eb, ab035ae, 33df962 |
  | Phase 10 | a81f014, cc44f99 |
  | Phase 11 | ef2ae79, 46e9bb3 |

- **Docs.** Specs, reports, the decisions entry, PRIVACY.md, goal progress, gates G11–G18 and Q15.

## 4. Open defects and restrictions

**New in Session 4:**
- **Spaces.**
  - Display names are typed by members and not verified (G11).
  - Cross-script look-alike names, such as a Cyrillic `А`, are still accepted, so the UI always shows the short id as a separate element.
  - Shared storage can reach about 2× an owner's record cap: personal saves ignore shared copies.
  - Request review, retract and private export compare the current membership period. A rejoined sharer is treated as a new member there, which grants less access, not more.
  - Retraction hides bytes and does not erase them, as with phase 7 withdrawal.
- **Spaces web.**
  - The open space and item are not kept across a reload.
  - Lists refresh on actions only.
  - The share picker reads the first 200 account records.
  - The item view is a structured view plus the exact text; no reading-view renderer takes a raw record.
- **Desktop.** In 3 of 5 cold starts, WKWebView's first frame came about 1.2 s late. Time to a rendered terminal was unchanged.
- **Evaluation.**
  - XOM's listed registrant has no 10-K in the corpus.
  - MetLife's 2022 net income appears with three values across filings.
  - GPN's FY2024 revenue matches the S4.9 recast trap.
  - 11 graded tasks wait on G4.
- **Tooling.** `ruff` is not installed in the venv, and CI has no lint step.
- **Carry-over.** The quiet-machine rerun for `rust-core-speed` is still pending. The 1-minute load stayed above 2 all session, from macOS `mediaanalysisd` and the Claude app.

**Carried, unchanged:** the full lists are in [SESSION-4-HANDOFF.md §3](SESSION-4-HANDOFF.md) and [SESSION-3-HANDOFF.md §3](SESSION-3-HANDOFF.md). They include:
- the desktop sights that need a person;
- Q13 derived-Q4 withholding;
- the latent 8-K same-year-end gap;
- ingest defects I1–I3;
- the Rust flags: never set `FA_CORE=rust` or `FA_INGEST=rust` in production without a decision.

## 5. Pending approvals

[PENDING-APPROVALS.md](PENDING-APPROVALS.md) holds:
- gates G2–G18 (G1 resolved);
- questions Q1–Q15;
- the human items: timed baselines, desktop sights and branch protection.

Session 4 added:
- **G11:** verified member identity.
- **G12–G18:** answer key, paid product run (about $10–$46, proposed cap $60), graders, usability sessions, timed baselines, competitor access and the pricing decision.
- **Q15:** whether shared items survive account deletion.
- **G8 extended** to migrations 019–021.

## 6. What to decide next, in the order that unlocks the most

1. **G8, then G9.** Apply the work migrations and enable the research account, alerts and team spaces in production. Deploy this branch with discovery running. This is the largest unlock: phases 7, 8 and 9 are all waiting on it. Resolve the `WATCHER_ENABLED` contradiction first (G9).
2. **G12, G13, G14.** An answer key, a capped paid run and blind graders turn the frozen task set into the first benchmark result (goal item 13).
3. **G11 and Q15.** Choose how team members prove who they are, and what happens to shared research when an account is deleted.
4. **G7.** Signing identities and an update feed, so the desktop app can ship.
5. **G15, G16, G17.** Usability sessions, timed baselines and competitor access, for goal items 13–15. Then G18, pricing.
6. **The questions Q1–Q14** on calculation rules, where the conservative readings are in effect.

Nothing in the session map follows Session 4. Further autonomous work needs a new mandate. The only agent-only item left is the quiet-machine benchmark, which needs the Mac idle.

## 7. Goal progress and CI

- **Checklist.** `docs/goal-progress.json` `updatedAt` is **2026-10-15T22:24:14Z**.
- **CI.**
  - Green on all six jobs (test, web, e2e, image, rust, python-shadow) at **50d5e13**, published to `codex/full-workspace`. The desktop workflow was last green at 39ab478.
  - The run at 10c4a84 failed one e2e check. Linux Chromium drew native selects in the `TEAM` window with light system colours in the dark theme, which fails axe colour contrast. a9f9852 fixed it with explicit theme colours.
  - Commits after 50d5e13 are docs only.
- **Containers.**
  - `fa-s3-m4db` was removed after the measurement.
  - `fa-s3-workdb` (the disposable test database on 5434) is kept for future integration runs. Remove it with `docker rm -f fa-s3-workdb` when no longer wanted.
