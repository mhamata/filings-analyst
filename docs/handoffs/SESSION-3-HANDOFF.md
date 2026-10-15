# Session 3 handoff (from Session 2 and its continuation 2B)

Written 2026-10-15 by the Session 2B main loop ([protocol](../AUTONOMOUS-BUILD-SESSIONS.md)). Session 2 owned phases **3 Terminal UI in the real app**, **4 Coverage and sources** and **5 Rust parsing, diff and search**. Session 3 owns phases **6 Tauri 2 desktop and web release**, **7 Research workflows and durable work** and **8 Monitoring and alerts**.

The slice-by-slice log is [SESSION-2-PROGRESS.md](SESSION-2-PROGRESS.md). The worker briefs are [SESSION-2-BRIEF.md](SESSION-2-BRIEF.md) and [SESSION-2B-BRIEF.md](SESSION-2B-BRIEF.md). The previous handoffs are [SESSION-2-HANDOFF.md](SESSION-2-HANDOFF.md) and [SESSION-2B-HANDOFF.md](SESSION-2B-HANDOFF.md).

## 1. Phases Session 2 owned

| # | Phase | Status | Evidence |
|---|---|---|---|
| 3 | Terminal UI in the real app | **Complete except gate G5** (A8/A9 on real paid answers) | [Spec](../terminal/PHASE-3-SPEC.md), [acceptance](../terminal/S3.5-ACCEPTANCE.md), [S3.6](../terminal/S3.6-REPORT.md), [S5.3w](../rust/S5.3W-REPORT.md). All 18 windows run on real endpoints. Playwright 212/212 in both projects, zero serious or critical axe findings, keyboard journey, local-corpus spec. Classic stays the default at `/`; the terminal is at `/terminal` (D1, still open) |
| 4 | Coverage and source completeness | **Complete except gate G3** (C5, provider access). G4 (ingestion retry) is open but not an exit item | [Spec](../coverage/PHASE-4-SPEC.md). C1 [universe](../coverage/UNIVERSE-2026-10-15.md); C2/C3 [matrix](../coverage/COVERAGE-MATRIX-2026-10-15.md); C4 [period/TTM inventory](../coverage/PERIOD-TTM-INVENTORY-2026-10-15.md) (both republished after S4.9); C6 goldens and shadow in every report. Slices S4.1–S4.9 ([S4.9](../coverage/S4.9-REPORT.md)) and S4.6 coverage in the product ([report](../coverage/S4.6-REPORT.md)) |
| 5 | Rust parsing, filing diff and search | **Complete except gate G6** (R10 production shadow cycle). R9's typed input tables were not built, since the app's call pattern gets no speed from them, and `rust-core-speed` awaits a quiet-machine rerun | [Spec](../rust/PHASE-5-SPEC.md). R1 [S5.0](../rust/S5.0-REPORT.md); R2/R3 [S5.1](../rust/S5.1-REPORT.md); R4 [S5.3](../rust/S5.3-REPORT.md); R5 [S5.4](../rust/S5.4-REPORT.md) + [S5.6](../rust/S5.6-REPORT.md); R6 go ([S5.6](../rust/S5.6-REPORT.md)); R7 [S5.8](../rust/S5.8-REPORT.md); R8 [S5.9](../rust/S5.9-REPORT.md); R9 [S5.P](../rust/S5.P-REPORT.md) and the [benchmark](../rust/CALC-BENCHMARK-2026-10-15-S5P.md); R10 prepared ([S5.10](../rust/S5.10-REPORT.md), G6) |

Key results:

- **S4.9.** 8-K rows are admitted only as the issuer's own restatements. GPN Q4 2024 revenue is withheld with a note and never reads 1,347M. AMCR shows no Berry Global columns. KMB, COHR, D, GE and CVS recasts are restored. The main-loop audit of 335 admitted 8-K filings found no other entity's statements.
- **S4.6.** `GET /api/companies/{ticker}/coverage` is read-only, never fetches from SEC, and has a cached p95 of 4.7 ms. DES, CF and the classic view show the company's coverage with reasons and as-of dates.
- **S5.6.** HTML to text on html5ever is exact on tier M 381/381 and on all 776 bodies under Python 3.14.6 and 3.12.10. The fiscal label is exact.
- **S5.9.** The tantivy shadow index over the 20 issuers has tie-aware recall@10 and MRR of 1.000 on 312 queries, 0 filter violations, and p95 1.42 ms.
- **S5.10.** `FA_INGEST=python|rust|shadow` covers all seven ported stages: 0 of 2,001 tier M calls differ through the binding, and shadow never writes Rust output. The production image builds `fa_ingest_native` (inactive by default).
- **S5.P/S5.P2.** Through the binding, Rust is now 1.19–1.33× Python on TTM and `analyze` under both 3.14.6 and 3.12.10 (it was 0.1–0.4×). That was measured at load 3.4–4.3; the quiet rerun is pending.

## 2. What changed and what is deployed

- **Branch.** `build/session-2` in `.claude/worktrees/build-session-2`. It has 142 commits after fde0694, this handoff included. **`origin/codex/full-workspace` and `origin/build/session-2` both point at the commit that adds this file** (`git log -1 -- docs/handoffs/SESSION-3-HANDOFF.md`).
- **CI.** The first push (c5dd7e5) was green on all six jobs (`test`, `web`, `e2e`, `image`, `rust`, `python-shadow`). The final push's run is recorded in §6.
- **Deployed: nothing.** Production still runs release v68, image `filings-analyst:community-pass-20260911-465fa7b`. Every Python, web and image change since v68 is undeployed, including the S4.x figure changes.
- **Session 2B commits, newest first, by slice** (`git log --oneline 8b3bd78..origin/codex/full-workspace`):

  | Slice | Commits |
  |---|---|
  | Docs and progress | this handoff; c0c10b6, 59090bd, 7450ef5, e78df66, c5dd7e5, 753bc49 |
  | S5.P2 | 925409e, a487427, a2db390 |
  | G6 image | eb21448 (gateway resync), ddb4898, bb6fbd4 (FA_DIFF log JSON), 4e947d8 (`ingest-native` Dockerfile stage) |
  | S5.P | 59b0902, 38846c6, c959faa, 2cb642b, 6513784 |
  | S4.6 | 084005a, b14dc6a, e36cf20, 00032d0, 8145205 |
  | S5.10 | 0a34440, 5fa8e93, bacdb7e, c6962a2, 6ae3bd5 |
  | S5.6–5.7 | e66e55d, 1e54284, dc91611, 2d88b3b, 60333e4, ba82eb3 (lock) |
  | S5.9 | 1ec5734, d3da004, 0558b40, 7c83b2e |
  | S4.9 | e1ee54c (report), 21e284f, 72a0b9e |

## 3. Open defects and restrictions

- **Correctness (keep open until fixed):**
  - Q13: the derived-Q4 rule withholds 583 cells in 143 companies and removes 357 TTMs. That includes GPN's probably-correct 1,933M and 124 restatements under 0.1%. The conservative reading is kept.
  - Latent 8-K gap: another entity's statements with the **same** fiscal year end would be admitted. No instance exists today; the proposed guard checks Assets and Liabilities on covered dates.
  - CVS's recast `Revenues` for H1 2018 carries the full-year value. It is outside today's window, so a per-row guard is needed before older horizons open.
  - TKO FY2022 net income needs an earnings-scope review.
  - Years older than a recast (KMB FY2021) stay as filed, so year-over-year changes across them cross a presentation change, disclosed only by the restatement note.
  - BKNG annual net income is not under a catalog concept.
  - Filers that tag only `ProfitLoss` lose parent-scope ROE.
  - Acceptance forms are narrower than selection forms.
  - Dashboard series in `fa/pipeline.py` do not read the utility fallback concept.
  - 51 companies have exact-date labels (Q8).
  - Derived figures on the fallback axis have no period start.
  - Ingest defects I1–I3 ([CANDIDATE-FIXES](../rust/CANDIDATE-FIXES.md)). I2 is now measured: 75 of 98 annual reports lose the FY label because the fiscal-year-end date is nested in the period-end date, and 14 use a `dei/2021q4` namespace.
  - Special-token text makes a filing impossible to ingest.
  - 371 stale stored `frame` values.
- **Coverage UI (S4.6):**
  - On Fly, companies without a cached SEC filing list show calendar cells as unassessed.
  - The demo shows "not available"; the filled UI is covered by vitest and a corpus-only spec that is not in CI.
  - CF's filing feed is empty for AAPL on the local corpus (not investigated).
  - `scripts/coverage_matrix.py`'s source-state line drops one character.
- **Terminal (small):**
  - EVT result tiles show YoY without an evidence id.
  - Classic-only chart indicators are computed in the browser.
  - In QM, an evidence-badge click also loads the issuer.
  - The dock cannot list unanswered question parts.
  - The "not repeated in this 10-Q" label is inferred in the web.
- **Rust:**
  - Do not set `FA_CORE=rust` or `FA_INGEST=rust` in production without a decision; `shadow` is safe.
  - The vendored cl100k ranks file's licence must be confirmed before a desktop or browser build ships it (**this blocks phase 6 packaging**).
  - Python 3.12 and 3.14 differ in `html.parser` on rare malformed constructs (accepted; Rust follows 3.14). The G6 cycle compares labels.
  - In `rust` mode, facts flatten and section split are conversion-bound (0.5× and 0.6×). Shadow is unaffected.
  - The watcher's `discover_filings` is not routed through `FA_INGEST`.
  - fa-search: four rare parser cases (20 chunks), filter equality checked by counts, and no full-corpus index.
- **Carried from Session 1:** edge-cache freshness, shutdown ordering, and drift between the deploy docs and `fly.toml`.

## 4. Pending approvals

See [PENDING-APPROVALS.md](PENDING-APPROVALS.md).

- **Gates:**
  - G2: gateway production deploy (the image now also carries the inactive `fa_ingest_native`).
  - G3: estimates and price provider quotes, plus the Yahoo compliance check.
  - G4: retry about 3,100 rate-limited ingestion failures (about $3) and refresh 65 companies' stale facts.
  - G5: a five-question paid answer run, under $1.
  - **G6 (new):** a production ingest cycle with `FA_INGEST=shadow FA_DIFF=shadow`, after a separately approved deploy of this branch.
- **Questions:** Q1–Q12, plus **Q13 (new):** keep withholding a restated-year Q4, or refine it with (a) quarters restated after the original year, or (b) a materiality threshold.
- **Human items:** timed manual baselines, production cutover measurements, and branch protection.

## 5. Next steps for Session 3

1. **Start.**
   - Load `token-conservation`, then read [AUTONOMOUS-BUILD-SESSIONS.md](../AUTONOMOUS-BUILD-SESSIONS.md), this file, `AGENTS.md`, and [PENDING-APPROVALS.md](PENDING-APPROVALS.md).
   - Read `docs/DECISIONS-v1.2.md` before touching calculations, persistence or access.
   - Create `build/session-3` from `origin/codex/full-workspace` (it now holds all of Session 2's work) **in the session's own worktree**. A session cannot write into another session's worktree: a hook blocks it.
2. **Carry-over (small).**
   - Rerun `docs/rust/logs/s5p2-bench.sh` when the 1-minute load is under 2. It needs the S5.P2 scratch corpus; if that is gone, regenerate it as [S5.P-REPORT](../rust/S5.P-REPORT.md) describes.
   - If the ordering holds, verify milestone `rust-core-speed` (goal item 4).
3. **Scout, then spec.** Three `sonnet`/`medium` scouts write inventories, with one shared brief:
   - phase 6: what desktop and web release work exists. That includes the wasm builds of fa-core and fa-ingest, the fa-cache SQLite manifest, the fa-search index, the terminal at `/terminal`, Tauri 2 prerequisites, auto-update and signing needs;
   - phase 7: saved investigations, workspaces, notes, history, thesis checklists, and memo/table/cited-answer exports (the Ford and Gold.com work);
   - phase 8: the watcher (`fa.watcher --poll`, 900 s), 8-K detection, calendars, notifications, status, SLOs, and cost tracking.

   Then write `docs/desktop/PHASE-6-SPEC.md`, `docs/workflows/PHASE-7-SPEC.md` and `docs/monitoring/PHASE-8-SPEC.md`, each with a client outcome and acceptance evidence from the [build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md) rows 6–8.
4. **Phase 6.**
   - Decide D1 (when `/terminal` becomes the default at `/`) as part of the web release, or record it as a question.
   - Code-signing identities are an external dependency (accounts gate). Build unsigned and record the gate.
   - The cl100k licence must be confirmed before shipping.
5. **Phases 7 and 8.**
   - Phase 7 builds on the phase-3 terminal and the existing investigation and export code.
   - Phase 8 builds on the watcher and the calendars. Delivery measurement (filing accepted → alert shown) needs no production change locally; anything on Fly is a gate.
6. **End.** Write `docs/handoffs/SESSION-4-HANDOFF.md`, covering phases 9–11.

## 5a. Facts not to rediscover

- **Python.**
  - `../../../.venv/bin/python` from a worktree (3.14.6). Production is 3.12.10; uv has it cached for an offline venv ([S5.0-REPORT](../rust/S5.0-REPORT.md)).
  - maturin is `../../../.venv/bin/maturin`. Rebuild `fa_core_native` after any fa-core change: `CARGO_TARGET_DIR=rust/target-py ../../../.venv/bin/maturin develop --release -m rust/fa-core-py/Cargo.toml`.
  - `fa_ingest_native` (rust/fa-ingest-py, its own lockfile) is not installed in the shared venv; CI `python-shadow` builds it.
- **Rust.**
  - Use `PATH="$HOME/.cargo/bin:$PATH"` and a separate `CARGO_TARGET_DIR` per parallel builder (`rust/target`, `rust/target-py`, `rust/target-chunk`, `rust/target-diff`, `rust/target-ingest-py`). Never use a relative target dir from inside `rust/`: that created a stray `rust/rust/`.
  - CI runs clippy `-D warnings` across the workspace.
- **Data.**
  - The local corpus is Docker `filings-analyst-db` on 127.0.0.1:5433, read-only. Run `docker start filings-analyst-db` if it exited. `DATABASE_URL` is in the main checkout's `.env`; never print it.
  - The EDGAR cache (`.cache/edgar`, 37 GB) is strictly read-only. Never create a `.lock` file in it.
- **Disk.** About 9 GB free at handoff. Stop below 3 GB, and below 5 GB before a Docker build. Remove only the images you build; never prune.
- **Web.**
  - In a fresh worktree run `npm ci`, then `npm run types` (`web/openapi.json` is gitignored).
  - Demo e2e: `cd web && PYTHON="/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" npx playwright test`.
  - The e2e run rewrites `docs/terminal/screenshots/terminal-dock.png`; restore it.
- **Goldens.**
  - Calc goldens: 37 groups, 3,480 cases.
  - Ingest goldens: 10 groups, 98 tier S cases. Tier M is local (`--tier M --corpus` once per worktree). `cache_read.json` is a non-capture case file.
- **Gateway check.** `deploy/gateway/check_gateway_deploy.py` requires `deploy/gateway/Dockerfile` to embed the root Dockerfile verbatim (apart from `AS runtime`), and its dockerignore to start with the root one. Resync both after any root change.
- **Builders.**
  - Use `opus`/`high` with explicit-path commits, never `git add -A`.
  - Give them disjoint files, and leave shared lockfiles to the main loop.
  - Tell builders not to start detached processes; two did, harmlessly.
- **Goal progress.** `python3 scripts/render_goal_progress.py --check` must agree. The interactive view is written to the shared `fragmentPath`.

## 6. Goal-progress timestamp and final CI

- The checklist shows `updatedAt` **2026-10-15T17:03:04Z**.
- CI on c5dd7e5 (the first push): green on all six jobs. Read the run for the final tip with `gh run list --branch codex/full-workspace --limit 1`. It is the first GitHub run of the `ingest-native` image stage and of the `python-shadow` job's `fa_ingest_native` build. The main loop records its result as the last line of [SESSION-2-PROGRESS.md](SESSION-2-PROGRESS.md).

## 7. Starting prompt for Session 3

> Session 3 of the autonomous build. Load the token-conservation skill, then read docs/AUTONOMOUS-BUILD-SESSIONS.md and follow it. Your phases are 6, 7 and 8 in its session map. Start from docs/handoffs/SESSION-3-HANDOFF.md. Work in this session's own worktree on a new branch build/session-3 from origin/codex/full-workspace. Work autonomously within the standing authorization and stop only at the gates listed in docs/handoffs/PENDING-APPROVALS.md.
