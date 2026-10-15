# Session 2 handoff (from Session 1)

Written 2026-10-15 by Session 1 of the autonomous build ([protocol](../AUTONOMOUS-BUILD-SESSIONS.md)). Session 1 owned phases 0, 1 and 2 of [the build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Session 2 owns phases **3 Terminal UI in the real app**, **4 Coverage and sources** and **5 Rust parsing, diff and search**. Detailed slice log: [SESSION-1-PROGRESS.md](SESSION-1-PROGRESS.md).

## 1. Phases this session owned

| Phase | Status | Evidence |
|---|---|---|
| 0 Baseline and guardrails | **complete** (timed manual runs need a human; the exit clause asks for baselines written down, which the protocol does without numbers) | [Production cutover check](../baseline/PRODUCTION-CUTOVER-CHECK-2026-10-15.md) (read-only, 2026-10-15T01:46Z); 3,465 Python golden cases in 52 groups, [GOLDEN-CAPTURE.md](../rust/GOLDEN-CAPTURE.md), `tests/test_calc_golden.py`; `eval/benchmark_tasks_v1.jsonl` (100 tasks, 20 issuers, 30/40/30, all draft); [client journeys](../baseline/CLIENT-JOURNEYS-v1.md) (7, six are drafts); [manual-baseline protocol](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md) and blank template; `eval/golden_manifest.json` hash pins |
| 1 Rust calculation core | **complete on its exit evidence; the speed half of the client outcome is not met** | [Golden parity report](../rust/GOLDEN-PARITY-REPORT.md): every group bit-exact natively, under wasm32-wasip1 and on Linux CI, cagr tolerance never used; `FA_CORE=python\|rust\|shadow` suite runs identical (5,843 passed, 18 skipped each; logs `docs/rust/logs/s1.3-pytest-*.log`); corpus shadow over 501 companies, 1,833,292 calls, 0 mismatches (`docs/rust/logs/s1.4-shadow-corpus.log`); Python 3.12.10 smoke (`s1.4-py312-*.log`); [speed benchmark](../rust/CALC-BENCHMARK-2026-10-15.md): native TTM 3.1x faster, native analyze 1.18x slower, binding 2-3x slower. Earnings surprise not ported (no Python implementation; PENDING-APPROVALS Q1) |
| 2 Rust gateway | **complete except gate G2** (production blue-green deploy) | `rust/fa-gateway` (182 tests incl. all 16 SSE invariants); 138 API contract cases identical in process, direct and through the gateway; contract file sha256 unchanged (`cde8006b…`); [latency before/after](../rust/GATEWAY-LATENCY-2026-10-15.md) (+0.1 ms p50, +0.13 ms p95 per read at c=1, one host); [deploy runbook](../rust/GATEWAY-DEPLOY-RUNBOOK.md) and `deploy/gateway/` (unapplied) |

CI: the `rust` and `python-shadow` jobs (commit b62d623) run on every push. First run: `python-shadow` green on Python 3.12.10 (the extension loads, zero shadow mismatches); fa-core goldens green on Linux natively and in wasm; one gateway test lost a log line to a tracing interest-cache race, fixed in 492af9e; the run on 492af9e is green on all six jobs (`test`, `web`, `e2e`, `image`, `rust`, `python-shadow`).

## 2. What changed

36 commits on `build/session-1`, all fast-forwarded to `codex/full-workspace` (newest first; `git log --oneline 43b8238..27fcf60`):

27fcf60 goal progress phase 1 · 65b1121 parity report · d752e22 speed benchmark · a9aaea9 corpus shadow + 3.12 smoke · 492af9e gateway test log-capture race · b62d623 CI rust + python-shadow jobs · 9d0c952 FA_CORE switch and PyO3 binding · a86d4dc, 0606de7 phase 2 records · 239d8aa full-gateway latency · e3c1608 gateway deploy approval request · 20a0a47 first release with edge cache off · 3f5c079 gateway sessions, limits, caches · 893a32f **security fix**: non-ASCII session signature no longer answers 500 · 32eb50c progress · 1c25d7e analytics/review/bridge port · cc0ca40 gated deploy preparation · 6677427 disk gate closed · bda73f0 gateway latency · 18dfca9 contract tests by base URL · f6e09f9 gateway proxy core · 68639f6, 5cfc426 progress and disk gate · 949db30 tier-1 port · ffc94a3 phase 0 records · 47e7415 goldens · b4fb262 capture script · 884ecea EV/EBITDA extracted to `fa/valuation.py` · 081d4b1 journeys + protocol · cddf791 dataset hash manifest · cdf483c benchmark tasks v1 · 6a41bab, f959a5c, 9c9faff specs and inventories · c7463f6 cutover check · adde3df agent definitions.

**Deployed: nothing.** Production still runs release v68, image `filings-analyst:community-pass-20260911-465fa7b`. This branch carries undeployed Python commits (including the TTM window repair 61a0e39 from before this session and 893a32f), so a bare `fly deploy` from the repository root would ship them.

## 3. Open defects and restrictions

- **Six companies produce no derived facts** (APA, DTE, SYF, TFC, VMRK, XEL): empty income periods, and APA's periods use an old label format the analysis cannot parse. Python and Rust agree. Recorded under goal item 3; undiagnosed per company. Belongs to phase 4.
- **Rust is not yet faster end to end.** About 70% of native time is allocation and copying in the dynamic value model (`PyValue`/`PyDict`); the binding converts arguments object by object. Do not set `FA_CORE=rust` in production; `shadow` is safe. Natural fix in phase 5: typed structs in `fa-core`, and statement building in Rust so tables never cross the boundary. Goal item 4 milestone `rust-core-speed` is open.
- **39 reproduced Python quirks** are listed in [CANDIDATE-FIXES.md](../rust/CANDIDATE-FIXES.md) (e.g. ROA and Beneish divisions by zero failing a whole analysis, two day-count conventions). None fixed; each fix needs a Python change, regenerated goldens and the matching Rust change in one commit.
- **Edge cache freshness:** stacked on Python's caches a quote could reach 150 s instead of 120 s, so the gateway's first release ships `GATEWAY_CACHE=off`. Enabling it needs Python to expose its remaining freshness.
- **Shutdown ordering:** uvicorn 95 s plus the 90 s drain can reach 185 s against Fly's 120 s `kill_timeout` (pre-existing; part of gate G2's decisions).
- **CPython `sum()` differs between 3.12.10 (production) and 3.14.6 (local venv)** when ints follow floats; `fa-core` models both (`SumSemantics`), and goldens were byte-identical under 3.12.13 and 3.14.6.
- **Docs drift** (not fixed): DEPLOY.md and PRODUCTION.md still say blue-green although `fly.toml` uses `rolling`; PRODUCTION.md says `REQUIRE_USER_KEY=1` while `fly.toml` sets `0` (intentional since the Oct 3 grading release). PRODUCTION.md cutover measurements remain "to be recorded".

## 4. Pending approvals

See [PENDING-APPROVALS.md](PENDING-APPROVALS.md): Q1 earnings-surprise rule and data source; Q2 which "EV bridge"; Q3 journey drafts, protocol defaults, private notes in exports; **G2 gateway production deploy** (with its four decisions and the later log→enforce decision); human items (timed manual runs, cutover measurements needing `fly ssh`, branch protection). Gate G1 (disk space) is resolved.

## 5. Next step for Session 2, and facts not to rediscover

**Start:** load token-conservation, read [AUTONOMOUS-BUILD-SESSIONS.md](../AUTONOMOUS-BUILD-SESSIONS.md), this file, `AGENTS.md`, and `docs/DECISIONS-v1.2.md` before touching calculations. Then phase 3: read [HANDOFF-terminal-v3-modern-rust.md](../HANDOFF-terminal-v3-modern-rust.md) and the phase-3 row of the build phases table; write the client outcome and acceptance evidence first. Phase 4 runs alongside (start with the six no-fact companies and a declared coverage universe; provider access is an external dependency). Phase 5 needs phase 1 (done) and should carry the performance item above.

**Facts:**
- **Work in a worktree.** Session 1 opened in the main checkout, where `git switch -c` carried someone else's uncommitted doc changes (DECISIONS, checklist, HANDOFF-full-workspace, goal-progress.json, plus untracked docs). Session 1 switched the main checkout back to `codex/full-workspace` untouched and worked in `.claude/worktrees/build-session-1`. Do the same (`git worktree add .claude/worktrees/build-session-2 build/session-2` after creating the branch from `origin/codex/full-workspace`). The main checkout's uncommitted `docs/goal-progress.json` will need a merge with this branch's version; that is the user's call.
- **Goal-progress view:** `python3 scripts/render_goal_progress.py` regenerates the checklist and writes the interactive view to the shared path in `fragmentPath` (`~/.codex/visualizations/2026/09/08/.../filings-analyst-checklist.html`), the same file the main checkout renders to. Add entries with a small script (the CLI only appends activity and verifies existing milestones).
- **Python:** use `../../../.venv/bin/python` from a worktree under `.claude/worktrees/` (Python 3.14.6; production is 3.12.10). The main venv has `maturin` 1.15 and the `fa_core_native` extension installed (`maturin develop --release -m rust/fa-core-py/Cargo.toml` with `CARGO_TARGET_DIR=rust/target-py`); rebuild it after changing `fa-core`.
- **Rust:** `~/.cargo/bin` is not on PATH (`PATH="$HOME/.cargo/bin:$PATH"`); Rust 1.99, targets wasm32-wasip1 and wasm32-unknown-unknown, wasmtime 49 (Homebrew). Dev/test profiles are lean (no debug info, no incremental). Use separate `CARGO_TARGET_DIR`s for parallel workers (`target`, `target-gateway`, `target-py`).
- **Local full-corpus copy:** Docker container `filings-analyst-db` (OrbStack) on 127.0.0.1:5433, database `postgres`, 501 companies, 12,725,113 facts, max filed 2026-09-08; `DATABASE_URL` in the main checkout's `.env` (never print it). Starting OrbStack also auto-starts `capstone-research-*` and `amazon-fba-db-1` from other projects; stop them again.
- **Disk:** the Mac's data volume was full; after the approved Docker prune it had ~6–7 GB free. Check `df -h /System/Volumes/Data` before large builds.
- **Workers:** project agent definitions `.claude/agents/fa-scout.md` and `fa-builder.md` exist (they load at session start only); otherwise use `general-purpose` with an explicit `model`.
- **Tests:** unit suite ≈ 5,843 passed, 18 skipped in each FA_CORE mode (≈ 90 s locally). `make check` includes the dataset hash manifest; `tests/test_calc_golden.py` fails on any calculation change (regenerate deliberately with `scripts/capture_calc_golden.py --corpus`, DB running). API contract by base URL: `scripts/run_api_contract.py`.
- **CI:** jobs `test`, `web`, `e2e`, `image`, `rust`, `python-shadow` run on every push to `codex/full-workspace`; check the run for your last push before handing off.

## 6. Goal-progress timestamp

The checklist shows `updatedAt` **2026-10-15T03:57:44Z** (items 3, 4, 10, 11 and 13 updated by this session).
