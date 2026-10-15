# Filings Analyst: build phases, and the Rust phase 1 handoff

> Repo copy, committed 2026-10-14. Files this document calls "this folder" (prototype source `terminal-v2-src/`, screenshots, local HTML copies) live in `/Users/zazu/Desktop/Filings-Analyst-Design-Review-2026-10-14/`, which is not under version control.

Written 2026-10-14 by Claude (Opus 5.5), at the end of a session that reached about 400k context.
Inputs: `docs/goal-progress.json` (15 goal items), `HANDOFF-terminal-v3-modern-rust.md` (this folder), and the user's decision of 2026-10-14 to use **Rust Option A**: Rust core, Tauri 2 shell, and a TypeScript/React UI that also ships as a web app.

This file is a plan. No phase below is implemented unless the status column says so. Status words follow AGENTS.md: planned, implemented, verified, deployed.

## Current state (what exists)

- **Production app.** React over FastAPI at https://filings-analyst.fly.dev/: SEC EDGAR RAG with pgvector on Supabase and LangGraph with OpenAI. The corpus covers 501 companies and 1.83M chunks.
  - The cutover (React/FastAPI Phase 5) was last recorded as pending in memory. **Verify it before phase 2.**
- **Goal items.**
  - Complete: 1 (earnings and economic preparation cycle) and 2 (original economic sources).
  - Active: 3 (coverage), 4 (correctness) and 13 (benchmark and client evaluation).
  - Partial: 5, 6, 7, 8, 10 and 11.
  - Planned: 9, 12, 14 and 15.
- **Terminal design.**
  - The v3 prototype (fictional data, scripted AI) is published at https://claude.ai/artifact/H9i2N1XG2QNgFasatnCRqX.
  - Source: `terminal-v2-src/`. It is a design target and is not wired to the real app.

## All phases to build the whole app

These phases use the strangler pattern: each one keeps the previously verified behaviour running until the replacement proves parity.

Correctness defects (items 3 and 4) take priority whenever they are found. Evaluation preparation (item 13) runs alongside from phase 0. It is not left to the end.

| # | Phase | Client outcome | Goal items | Exit evidence |
|---|---|---|---|---|
| 0 | Baseline and guardrails | Today's verified behaviour cannot silently regress | 4, 11, 13 | Cutover confirmed in production. Golden outputs captured from the Python calculations. Benchmark tasks, client journeys and manual baselines written down. |
| 1 | **Rust calculation core** (`fa-core`) | Numbers are identical everywhere and computed fast | 4 | Fiscal calendar, periods/TTM, surprise, margins, EV bridge and DSO match Python golden outputs 100%. PyO3 binding with a `FA_CORE=python\|rust\|shadow` flag. Shadow mode shows zero mismatches on the benchmark. WASM build of the same crate. |
| 2 | Rust gateway (axum + tokio) in front of FastAPI | Fast, dependable quotes, filings, events and streaming answers | 10, 11 | Gateway serves sessions, rate limits, quotes, filings, events and SSE passthrough. `docs/CONTRACT-answers-v1.md` unchanged. p95 latency measured before and after. Blue-green deploy with rollback (deploy needs your approval). |
| 3 | Terminal UI in the real app | The v3 terminal experience on real data | 5, 6 | v3 tokens and components ported to React: window manager, link groups, pages, command palette and AI dock wired to real answers. Earnings and economic calendars kept (AGENTS.md scope). The prototype's acceptance checks pass on real data, plus accessibility and 390px checks. |
| 4 | Coverage and source completeness | Every company, source and period the client needs is present and dated | 3, 4 | Coverage measured against a declared universe. Gaps listed, not hidden. Consensus/estimates and prices provider access approved (external dependency). Period and TTM inventory verified. |
| 5 | Rust parsing, filing diff and search | Faster ingestion and exact what-changed views | 3, 5 | XBRL and filing parser, 10-Q/10-K diff, tantivy search index and local cache (SQLite or DuckDB) match Python ingest outputs on a golden corpus. Python ingest retired path by path. |
| 6 | Tauri 2 desktop and web release | One UI on desktop (funds) and browser (individuals) | 5, 11 | Signed, auto-updating desktop build with local cache and OS notifications. The web app ships the same UI. Install and update tested on macOS and Windows. |
| 7 | Research workflows and durable work | Investigate, challenge a thesis, and keep the work | 6, 7, 8 | Self-grading thesis checklists, saved workspaces, server-side notes and history, and exports (memo, table, cited answer) on real data. Every claim keeps its citation and date. |
| 8 | Monitoring and alerts | Learn about 8-Ks, guidance changes and revisions when they happen | 10, 11 | Persistent watchlists and alert rules. Delivery measured (filing accepted → alert shown). Status page and SLOs. Cost per user tracked. |
| 9 | Collaboration and permissions | Teams review and share research safely | 9, 12 | Roles, sharing, review and approval trails. Organisational knowledge and integrations are added only where client evidence justifies them. |
| 10 | Evaluation, pricing and launch | Proof that it is correct, useful and cheaper in effort | 13, 14, 15 | Representative benchmark passed. Real-client usability sessions. Measured reduction in research effort and cost. Dated competitive evaluation (for example against AlphaSense) before any superiority claim. |
| 11 | Native UI (conditional) | Only if needed | none | Run only if profiling shows the webview is the bottleneck. Otherwise skip. |

Dependencies:
- 0 → 1 → 2 → 3.
- 4 runs in parallel from 1 onward.
- 5 needs 1.
- 6 needs 3.
- 7 and 8 need 3 and continue through 6.
- 9 needs 7.
- 10 needs 7 and 8, but its preparation starts in 0.

## Rust phase 1: starting brief for the fresh session

**Client outcome.** Calculations such as fiscal periods, TTM, surprise and EV give identical results in the API, the future desktop app and the browser. They become fast enough to recompute live, and the verified Python behaviour is never lost.

**Scope (in).**
- A Rust crate, `fa-core`, covering the deterministic calculation functions in:
  - `fa/fiscal.py`, `fa/fiscal_identity.py`, `fa/facts.py`, `fa/earnings.py` and `fa/analytics.py`.
  - Confirm the exact function list in step 1.
- PyO3 bindings built with maturin.
- A Python switch: `FA_CORE=python|rust|shadow`, defaulting to `python`.
- Golden tests.
- A WASM build target. It only has to build and pass the same golden tests; no UI uses it yet.

**Scope (out).** The gateway, UI, parser, search, any deploy and any provider spend.

**Steps.**
1. **Inventory.**
   - List every public calculation function in those files, its call sites and its existing tests.
   - Note float vs `Decimal` use and rounding rules.
   - A `sonnet`/`medium` scout can do this and write `docs/rust/fa-core-inventory.md`.
2. **Rules.** Read `docs/DECISIONS-v1.2.md` for fiscal-period, TTM and calculation rules before writing Rust. Record any ambiguity as a question for the user; don't guess.
3. **Golden outputs.**
   - Write a Python script that runs each function over real inputs (existing tests, fixtures and a sample of DB rows, read-only) and writes JSON golden files.
   - Include edge cases: 52/53-week years, fiscal-year changes, missing quarters, restatements, and near-zero estimates (suppressed surprise).
4. **Crate.**
   - Create `rust/fa-core` (workspace at `rust/`).
   - Use `rust_decimal` wherever Python uses `Decimal`, so results match exactly.
   - Tests load the golden JSON and require exact equality, or the documented tolerance only where Python uses float.
5. **Binding.** Build it with maturin and add the `FA_CORE` switch. `shadow` computes both, returns the Python result and logs any mismatch.
6. **Verify.**
   - The full existing Python test suite passes with `FA_CORE=python`, `rust` and `shadow`.
   - Shadow mode shows zero mismatches on the benchmark tasks.
   - Rust golden tests pass natively and under `wasm32`.
7. **Record.**
   - Add the slice to `docs/goal-progress.json` under item 4 with client, task, obstacle, expected benefit, acceptance evidence and limits.
   - Status: implemented or verified, not deployed.
   - Regenerate `docs/GOAL-COMPLETION-CHECKLIST.md` and its interactive view.

**Acceptance evidence.**
- Golden parity report (cases, passes, any tolerance used and why).
- Test logs for all three `FA_CORE` modes.
- WASM test log.
- A benchmark showing the speed-up for TTM over the full corpus.

**Guardrails (CLAUDE.md and AGENTS.md).**
- Read `pyproject.toml`/`requirements.txt` first, and check `cargo --version` (rustup may need installing; ask first).
- The repo is on branch `codex/full-workspace` with **uncommitted doc changes that are not Claude's**. Do not stash or discard them. Ask before creating a branch.
- Commit in small conventional commits (`feat:`/`test:`/`chore:`) ending with the Co-Authored-By line.
- Ask before any large or irreversible change, any deploy, and any new dependency in the production image.
- Token discipline: workers on `sonnet`/`opus` with explicit model and effort, one shared brief, and the main loop under 300k.
