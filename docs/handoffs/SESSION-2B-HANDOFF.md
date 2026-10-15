# Session 2B handoff (Session 2 continues in a fresh session)

Written 2026-10-15 by the Session 2 main loop, at the user's request, after three builders were stopped mid-slice when the previous process ended. Session 2 owns phases **3 Terminal UI in the real app**, **4 Coverage and sources** and **5 Rust parsing, diff and search** ([protocol](../AUTONOMOUS-BUILD-SESSIONS.md)).

Phase 3 is done except a gate. Phases 4 and 5 are not done yet, so the next session is **Session 2B**: it finishes them and then writes `SESSION-3-HANDOFF.md`. The slice-by-slice log is [SESSION-2-PROGRESS.md](SESSION-2-PROGRESS.md), and the shared worker brief is [SESSION-2-BRIEF.md](SESSION-2-BRIEF.md).

## 0. Phases still to build

| # | Phase | State on 2026-10-15 | What is left |
|---|---|---|---|
| 3 | Terminal UI in the real app | **Complete except gate G5** | A8/A9 on real paid answers (G5). Decide when `/terminal` replaces classic as the default at `/` (D1). Small open items in §3 |
| 4 | Coverage and source completeness | **Partial** | Verify and report S4.9. Republish the matrix and inventory. S4.6 (coverage visible in the product). Gates G3 (provider access, exit item C5) and G4 (ingestion retry) |
| 5 | Rust parsing, filing diff and search | **Partial** | Finish S5.6–5.7 (HTML gate and fiscal label) and S5.9 (tantivy shadow), both uncommitted. S5.P typed structs and speed (R9, closes `rust-core-speed`). Live PyO3 path and CI for the ingest/diff bindings. R10 path-by-path retirement needs a production gate (G6, to prepare) |
| 6 | Tauri 2 desktop and web release | Not started (Session 3) | Needs phase 3 (done). Code-signing identities are an external dependency |
| 7 | Research workflows and durable work | Not started (Session 3) | Needs 3 |
| 8 | Monitoring and alerts | Not started (Session 3) | Needs 3 |
| 9 | Collaboration and permissions | Not started (Session 4) | Needs 7 |
| 10 | Evaluation, pricing and launch | Not started (Session 4); prep exists from phase 0 | Needs 7 and 8; real clients and a competitor account are external |
| 11 | Native UI (conditional) | Not started (Session 4) | Only if profiling shows the webview is the bottleneck |

## 1. Phases this session owned, with evidence

### Phase 3: complete except gate G5

- Spec: [PHASE-3-SPEC.md](../terminal/PHASE-3-SPEC.md), with decisions D1–D12 and acceptance A1–A15.
- Slices:
  - S3.1 foundation ([report](../terminal/S3.1-REPORT.md)).
  - S3.2 and S3.3 windows ([A](../terminal/S3.2-REPORT.md), [B](../terminal/S3.3-REPORT.md)).
  - S3.4 AI dock ([report](../terminal/S3.4-REPORT.md)).
  - S3.5 acceptance ([acceptance](../terminal/S3.5-ACCEPTANCE.md)).
  - S3.6 review fixes ([report](../terminal/S3.6-REPORT.md), [review](../terminal/A12-REVIEW.md)).
  - S5.3w diff scopes in the web ([report](../rust/S5.3W-REPORT.md)).
- Evidence:
  - All 18 windows run on real endpoints, with honest "not available" states.
  - The full Playwright suite passes 206/206 in both projects.
  - axe reports zero serious or critical findings, with no rule disabled.
  - A keyboard-only journey passes.
  - The local-corpus spec (`web/playwright.corpus.config.ts`, `web/e2e-corpus/`) passes 7/7 on NFLX, AVGO, MDT and XEL. It runs on read-only DB sessions, and `/api/answers` refuses with a 409 so nothing is spent.
  - Vitest: 2,650 passed.
  - Screenshots are in [screenshots/](../terminal/screenshots/).
- Not deployed. Classic stays the default at `/`, with the terminal at `/terminal`.

### Phase 4: partial

- Spec: [PHASE-4-SPEC.md](../coverage/PHASE-4-SPEC.md), acceptance C1–C6.
- Done and verified:
  - S4.1: honest notes and the axis fallback; the six zero-fact companies get 91–201 figures each.
  - S4.2: utility revenue for DTE and XEL.
  - S4.3/S4.4:
    - C1 [universe](../coverage/UNIVERSE-2026-10-15.md).
    - C2/C3 [coverage matrix](../coverage/COVERAGE-MATRIX-2026-10-15.md), 45,591 cells classed.
    - C4 [period/TTM inventory](../coverage/PERIOD-TTM-INVENTORY-2026-10-15.md).
  - S4.5: [provider options](../coverage/PROVIDER-OPTIONS-2026-10-15.md), which became gate G3.
  - S4.7: 12 wrong fiscal names and 20 non-reconciling Q4 TTMs withheld.
  - S4.8: 2,508 statement cells from proxy and other non-periodic forms removed; later TTMs with an unreconciled Q4 withheld.
  - Reports: [S4.1](../coverage/S4.1-REPORT.md), [S4.2](../coverage/S4.2-REPORT.md), [S4.3](../coverage/S4.3-REPORT.md), [S4.7](../coverage/S4.7-REPORT.md), [S4.8](../coverage/S4.8-REPORT.md).
- **S4.9: committed but not verified.**
  - Commits: 72a0b9e admits 8-K restatements of the issuer's own periods; 21e284f withholds a derived Q4 when the year was restated after its quarters.
  - Checked by the main loop at handoff: `scripts/capture_calc_golden.py --check` gives 37 groups, 3,480 cases, 0 differ. 351 focused tests pass (calc golden, restated Q4, periodic forms, TTM reconciliation, statements, analytics).
  - Not yet run:
    - corpus shadow;
    - Rust golden tests (fa-core changed in `periods.rs` and `report.rs`) natively and in wasm;
    - `FA_CORE=rust` golden pytest;
    - the full suite in three modes;
    - the GPN, AMCR, KMB and COHR outcome checks;
    - the republished matrix and inventory;
    - the report.

### Phase 5: partial

- Spec: [PHASE-5-SPEC.md](../rust/PHASE-5-SPEC.md), acceptance R1–R10; scope readings are in PENDING-APPROVALS Q9.
- Done and verified:

  | Req | Slice | Result |
  |---|---|---|
  | R1 | S5.0 ingest goldens ([report](../rust/S5.0-REPORT.md), [drift](../rust/INGEST-DRIFT-2026-10-15.md)) | Goldens captured |
  | R2, R3 | S5.1–5.2 facts, filing records, exhibit pick ([report](../rust/S5.1-REPORT.md)) | Exact on all 501 companyfacts files (12,725,113 rows), 206,214 filing records and 10,266 exhibit picks; 2.4–4.9× faster |
  | R4 | S5.3 heading diff ([report](../rust/S5.3-REPORT.md)) | Exact on 1,933 of 1,933 corpus comparisons; extended to 10-K Item 7 and 10-Q Part II Item 1A; `FA_DIFF` flag |
  | R5 (part) | S5.4–5.5 split and chunking ([report](../rust/S5.4-REPORT.md)) | Byte-identical on 776 documents (128,654 chunks); minimal cl100k BPE; ~10× faster |
  | R7 | S5.8 cache verifier and SQLite manifest ([report](../rust/S5.8-REPORT.md)) | 29,652 of 29,652 real entries agree with Python |

- **S5.6–5.7, interrupted.**
  - 8dad5d1 (html-to-text on html5ever) is committed.
  - The fiscal-label port, its tests, the parity script and the CLI are uncommitted (§2).
  - No gate decision has been recorded yet.
- **S5.9, interrupted.** Everything is uncommitted: `rust/fa-search/`, the Postgres result capture script and `tests/golden/search/`.
- Not started:
  - S5.P: typed structs in `fa-core` and a coarse binding boundary. This is R9 and closes milestone `rust-core-speed`.
  - The live PyO3 path for ingest.
  - Putting the `FA_DIFF` binding in CI.
  - R10: retire Python ingest path by path. This needs production shadow cycles, so it needs a gate.

## 2. What changed, what is pushed, what is uncommitted

- **Branch:** `build/session-2` in the worktree `.claude/worktrees/build-session-2`.
  - 101 commits after fde0694, ending at 21e284f, plus this handoff's commit.
  - `origin/build/session-2` holds all of them, pushed as a backup.
  - **`origin/codex/full-workspace` is still at fde0694.** Nothing after it has been through CI.
  - Push to `codex/full-workspace` only after S4.9 is verified and the integrated check in §5 passes. Then read the CI run for all jobs: `test`, `web`, `e2e`, `image`, `rust`, `python-shadow`. The new fa-ingest and fa-cache CI steps have never run on GitHub.
- **Deployed: nothing.** Production still runs release v68, image `filings-analyst:community-pass-20260911-465fa7b`.
- **Uncommitted work-in-progress** in the worktree (17 untracked files plus 4 modified tracked files). It is backed up to `.claude/worktrees/wip-session-2-2026-10-15/` (`tracked-changes.patch`, `untracked-files.tgz`).

  | Owner slice | Files |
  |---|---|
  | S5.6–5.7 | `rust/fa-ingest/src/label.rs`, `label_tree.rs`, `rust/fa-ingest/tests/golden_html_label.rs`, `rust/fa-ingest/tests/data/`, `rust/fa-ingest-cli/src/bin/fa-html-cli.rs`, `scripts/fa_ingest_html_parity.py`; its lines in `rust/fa-ingest/src/lib.rs`, `rust/fa-ingest-cli/Cargo.toml`, `rust/Cargo.lock` |
  | S5.9 | `rust/fa-search/`, `scripts/capture_search_golden.py`, `tests/golden/search/`; its member line in `rust/Cargo.toml` and its lines in `rust/Cargo.lock` |

- The main checkout (`/Users/zazu/Desktop/Projects/Stock Filing app`) still holds someone else's uncommitted doc changes. It is untouched; leave it alone.

## 3. Open defects and restrictions

- **Correctness, keep open until fixed:**
  - S4.9 unverified. Until it is, the S4.8 state may show GPN Q4 2024 revenue as 1,347M (true 1,933M), and 169 cells in 12 companies revert from 8-K recasts.
  - BKNG annual net income is not under a catalog concept, so 47 figures are absent.
  - Filers that tag only `ProfitLoss` lose parent-scope ROE.
  - Acceptance forms (10-K/10-Q family) are narrower than selection forms (adds 10-KT, 10-QT, 20-F).
  - Dashboard series in `fa/pipeline.py` do not read the utility fallback concept.
  - 51 companies have exact-date labels (Q8).
  - Derived figures on the fallback axis have no period start.
  - Ingest defects I1–I3 in [CANDIDATE-FIXES](../rust/CANDIDATE-FIXES.md): a 10-K split that stops at Item 16; FY labels on only 2 of 47 10-Ks; 23 acceptance timestamps off by the Eastern offset.
  - Special-token text makes a filing impossible to ingest.
  - 371 stale stored `frame` values.
- **Terminal (small):**
  - EVT result tiles show YoY without an evidence id.
  - Classic-only chart indicators are computed in the browser.
  - In QM, clicking an evidence badge also loads that issuer.
  - The dock cannot list unanswered question parts: the API's `presentation` has no such list.
  - The "not repeated in this 10-Q" label is inferred in the web; a server flag would be authoritative.
- **Rust:**
  - `FA_CORE=rust` must not be used in production; `shadow` is safe.
  - The licence of the vendored cl100k ranks file must be confirmed before a desktop or browser build ships it.
  - The Python 3.12 and 3.14 timestamp parsers differ on synthetic `24:00` cases; the port follows 3.14.
- Carried over from Session 1: edge-cache freshness, shutdown ordering, and drift between the deploy docs and `fly.toml` (see [SESSION-2-HANDOFF.md](SESSION-2-HANDOFF.md) §3).

## 4. Pending approvals

See [PENDING-APPROVALS.md](PENDING-APPROVALS.md):
- **Gates:**
  - G2: gateway production deploy, from Session 1.
  - **G3:** request quotes from estimates and price vendors (no spend), plus a compliance check of the Yahoo/`yfinance` quote source for paying clients.
  - **G4:** retry about 3,100 rate-limited ingestion failures and refresh 65 companies' stale facts. About $3 of embeddings, plus production writes; check Supabase Micro storage first.
  - **G5:** a five-question paid answer run, under $1, to accept the dock on real answers.
- **Questions:** Q1–Q3 from Session 1; **Q4–Q12** from this session:
  - Q4: industry revenue concepts.
  - Q5: bank net revenue.
  - Q6: stale income axis.
  - Q7: revenue only in an issuer extension.
  - Q8: exact-date labels.
  - Q9: phase-5 scope readings.
  - Q10: the 10-Q comparison base.
  - Q11: withholding wrong fiscal names.
  - Q12: which filings may supply figures.

  Each records the conservative reading already taken.
- **To prepare next:** G6, a production shadow ingest cycle for R10 retirement.

## 5. Exact next steps for Session 2B

1. **Start.**
   - Load `token-conservation`.
   - Read [AUTONOMOUS-BUILD-SESSIONS.md](../AUTONOMOUS-BUILD-SESSIONS.md), this file, [SESSION-2-PROGRESS.md](SESSION-2-PROGRESS.md) and [SESSION-2-BRIEF.md](SESSION-2-BRIEF.md).
   - Read `AGENTS.md`, and `docs/DECISIONS-v1.2.md` before calculations.
   - **Reuse the existing worktree** `.claude/worktrees/build-session-2` on `build/session-2`, because the WIP lives there. Do not create a new branch from `origin/codex/full-workspace`, which lacks these 101 commits.
   - Run `git status`. It should match the uncommitted list in §2. If it does not, restore from the backup folder.
2. **Finish S4.9** with an `opus`/`high` builder. Its spec is the original S4.9 prompt, summarised in [SESSION-2-PROGRESS.md](SESSION-2-PROGRESS.md) and PENDING-APPROVALS Q12. Its commits are 72a0b9e and 21e284f.
   - Run the corpus shadow (0 mismatches).
   - Run the Rust golden tests natively and in wasm.
   - Run the `FA_CORE=rust` golden pytest.
   - Run the full Python suite in three modes.
   - Check the outcome per company: GPN Q4 2024 revenue is 1,933M or withheld, never 1,347M; AMCR shows no Berry columns; also check KMB and COHR.
   - Rerun `scripts/coverage_matrix.py` and `scripts/period_inventory.py` and republish the matrix and inventory.
   - Write `docs/coverage/S4.9-REPORT.md`.
3. **Finish S5.6–5.7** from the WIP.
   - Run html-to-text parity on tier S (native and wasm), tier M (381) and the 776 bodies.
   - Record the go/no-go gate decision with every difference class.
   - Commit the fiscal-label port and its tests.
   - Write `docs/rust/S5.6-REPORT.md`.
4. **Finish S5.9** from the WIP.
   - The tantivy index covers only the 20 issuers' chunks, under a scratch path.
   - Capture ≥100 Postgres lexical queries.
   - Measure recall@10 and MRR against them, check filter equality, and record p95 latency.
   - Write `docs/rust/S5.9-REPORT.md`.
5. **Integrated check, then push.** From the worktree root:

   ```bash
   ../../../.venv/bin/python scripts/capture_calc_golden.py --check
   ../../../.venv/bin/python scripts/capture_ingest_golden.py --check
   ```

   - Run the full pytest suite with `FA_CORE=python`, `rust` and `shadow`.
   - Run `cargo test` for `fa-core`, `fa-ingest`, `fa-cache` and `fa-search`, using `PATH="$HOME/.cargo/bin:$PATH"` and the target dirs below.
   - Under `web/`, run `npm run lint`, `npm test`, `npm run build` and the full Playwright suite.
   - Then fast-forward push to `codex/full-workspace`, and read the CI run.
6. **S4.6: coverage visible in the product.**
   - Move the per-company coverage logic from `scripts/coverage_matrix.py` into a module.
   - Add a read-only endpoint, for example `/api/companies/{t}/coverage`.
   - Show it in terminal DES and CF and in the classic company view.
7. **S5.P** (R9, `rust-core-speed`): typed structs in `fa-core` and one conversion per call at the binding. Measure against `docs/rust/CALC-BENCHMARK-2026-10-15.md`.
8. **Prepare G6** (R10 retirement shadow cycle) in PENDING-APPROVALS. Optionally put the `FA_DIFF` binding in CI.
9. **Close Session 2.**
   - Update goal progress and regenerate the checklist.
   - Write `docs/handoffs/SESSION-3-HANDOFF.md` with the template, covering phases 6, 7 and 8.
   - Create the next-session chip.

## 6. Facts not to rediscover

- **Python.**
  - Use `../../../.venv/bin/python` from the worktree (3.14.6).
  - A Python 3.12.10 environment was built offline from uv's cache during S5.0 (see [S5.0-REPORT](../rust/S5.0-REPORT.md)).
  - Rebuild the `fa_core_native` extension after any `fa-core` change: `maturin develop --release -m rust/fa-core-py/Cargo.toml` with `CARGO_TARGET_DIR=rust/target-py`.
- **Rust.**
  - Prefix commands with `PATH="$HOME/.cargo/bin:$PATH"`.
  - Target dirs: `rust/target` (fa-core), `rust/target-py` (binding), `rust/target-chunk` (fa-ingest HTML/split/chunk), `rust/target-diff` (diff, cache, search).
  - `rust/target-gateway` was deleted for disk space; CI rebuilds it.
  - Disk was 18 GB free at handoff; it dipped near 2 GB during parallel builds. Check `df -h /System/Volumes/Data` and stop below 3 GB.
- **Data.**
  - Local corpus: Docker `filings-analyst-db` on 127.0.0.1:5433, read-only. `DATABASE_URL` is in the main checkout's `.env`; never print it.
  - EDGAR cache: `/Users/zazu/Desktop/Projects/Stock Filing app/.cache/edgar` (37 GB) is strictly read-only. It contains `.lock` files; never create one.
- **Web.**
  - Demo API e2e: `cd web && PYTHON="/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python" npx playwright test` (port 8531).
  - Local-corpus e2e: uvicorn on 8532 with `OPENAI_API_KEY=`, `WEB_ENRICH=0`, `ALLOW_PUBLIC_INGEST=0`, `WATCHER_ENABLED=0`, then `npx playwright test -c playwright.corpus.config.ts` (see [S3.5-ACCEPTANCE](../terminal/S3.5-ACCEPTANCE.md)).
  - `web/openapi.json` is gitignored; regenerate the types with `npm run types`.
  - A dock spec run rewrites `docs/terminal/screenshots/terminal-dock.png`; restore it unless the change is intended.
- **Goldens.**
  - Calc goldens: 37 groups. Regenerate a group only on purpose with `--groups ... --corpus`, diff it structurally, and record it in "Changes after the first capture" in [GOLDEN-CAPTURE.md](../rust/GOLDEN-CAPTURE.md).
  - Ingest goldens: `fa-ingest-golden-v1`; tier S is committed; tier M needs the cache (`--tier M --corpus` once per fresh worktree).
- **Builders.**
  - Use `opus`/`high` with explicit paths only for commits; never `git add -A`, since workers share the worktree.
  - Agents from this session cannot be resumed in a new one; start fresh builders with the WIP and the original slice specs.
  - Parallel builders stay on disjoint files. Shared files (`rust/fa-ingest/src/lib.rs`, `rust/Cargo.toml`, `rust/Cargo.lock`) collect lines from several workers: commit only your own lines.
- **Goal progress.** `python3 scripts/render_goal_progress.py --check` must agree. The interactive view is written to the shared `fragmentPath`.

## 6a. Goal-progress timestamp

The checklist shows `updatedAt` **2026-10-15T14:41:42Z** (items 3, 4 and 5 updated at this handoff).

## 7. Starting prompt for Session 2B

> Session 2B of the autonomous build: Session 2 continues. Load the token-conservation skill, then read docs/AUTONOMOUS-BUILD-SESSIONS.md and docs/handoffs/SESSION-2B-HANDOFF.md, and follow the handoff's §5 exactly. Work in the existing worktree .claude/worktrees/build-session-2 on branch build/session-2, which holds uncommitted work in progress. Finish phases 4 and 5, push only after the integrated check, then write docs/handoffs/SESSION-3-HANDOFF.md. Work autonomously within the standing authorization and stop only at the listed gates.
