# Session 2 progress (phases 3, 4, 5)

Updated after every slice so an auto-summary loses nothing. Protocol: [autonomous build sessions](../AUTONOMOUS-BUILD-SESSIONS.md). Shared worker brief: [SESSION-2-BRIEF.md](SESSION-2-BRIEF.md). Started 2026-10-15 from [SESSION-2-HANDOFF.md](SESSION-2-HANDOFF.md).

## Setup (2026-10-15)

- Worktree `.claude/worktrees/build-session-2`, branch `build/session-2` from `origin/codex/full-workspace` @ 1009539. `web/node_modules` installed (`npm ci`).
- Local corpus DB `filings-analyst-db` running on 127.0.0.1:5433. Disk: 7.5 GB free at start.
- CI on 1009539 was in progress at session start; d7a3af6 and earlier are green.
- Four `sonnet`/`medium` scouts launched: web app inventory, prototype inventory, six no-fact companies, ingest inventory.

## Phase 3: Terminal UI in the real app

Status: **planned**, S3.1 in progress. Inventories: [web app](../terminal/WEB-APP-INVENTORY.md) (vitest 2266/2266 green on a scratch copy), [prototype](../terminal/PROTOTYPE-INVENTORY.md). Client outcome, acceptance A1–A15, decisions D1–D12 and slices S3.1–S3.5: [PHASE-3-SPEC.md](../terminal/PHASE-3-SPEC.md) (ffe7418).

- **S3.1 verified on the demo API** (52fd04b..0194f33, pushed in fde0694): [report](../terminal/S3.1-REPORT.md). `/terminal` route, v3 tokens and Geist, shell, window manager (snap, swap, resize, no overlaps, tile, undo), link groups and warning, parser and palette, narrow mode. Vitest 2390 passed; terminal e2e smoke 8/8; classic keys/keyboard/mobile-header specs unchanged. Main loop accepted the narrow D3 exception (`FA Q ADJ`, `G 1Y` stay functions; `$FA` forces the ticker).
- **S3.2 implemented** ([report](../terminal/S3.2-REPORT.md)): DES, FA, G, CF, N, CAL, ECO on real endpoints; `openCitationInTerminal` in `windows/openSource.ts`; `useActiveTicker()`; per-window calendar view state. 39 tests.
- **S3.3 implemented** ([report](../terminal/S3.3-REPORT.md)): PROF, VAL, KPI, OWN, ERN, GUID, EVT, QM, NOTE, EE, TR with explicit not-available states; EVT state from calendar, 8-K 2.02 releases and filings (accepted thresholds: release current 45 days, print within 14 days takes over). 91 tests; full vitest 2,561 passed.
- **S3.4 implemented** ([report](../terminal/S3.4-REPORT.md)): AI dock on the chat store and `askStream()`, coverage block, refusal cards, follow/lock context, filing scope, citations into CF, Ctrl/Cmd+J, 390px sheet. 41 tests. Accepted choices: window AI button unlocks a locked dock; "Switch to T" moves the focused group; Ingest links to classic.
- S3.5 acceptance (build, full Playwright, terminal acceptance specs, axe, local-corpus run, screenshots): `opus`/`high` builder running.

## Phase 4: Coverage and source completeness

Status: **planned**, S4.1 and S4.5 in progress. [Diagnosis of the six no-fact companies](../coverage/NO-FACT-COMPANIES-2026-10-15.md): the income table supplies the analysis axis even when empty; causes are missing utility/REIT revenue concepts (DTE, XEL, VMRK), no total-revenue concept at banks (SYF, TFC), and revenue absent from the source (APA). The "not tagged by the filer" note is false for all six (correctness defect, open). Spec: [PHASE-4-SPEC.md](../coverage/PHASE-4-SPEC.md). Questions Q4–Q8 recorded with conservative readings.

- **S4.1 verified** (7b6d5ae, 8818b27, 4d083fb, dbf65c6, main-loop review + ba0fdf5): [report](../coverage/S4.1-REPORT.md). Only the six zero-fact companies change, now 91–201 derived figures each (total 260,630 → 261,472); "not tagged" no longer claims filed lines are untagged; truncation note names both end dates. The 52 original goldens are unchanged; DTE and SYF groups added. XOM regenerated on purpose (notes only; the main loop checked the structural diff). Corpus shadow: 0 mismatches over 1,847,936 calls; `verify-native` 0 of 1,002; Python suite 5,893 passed in each FA_CORE mode (1 failure belonged to another worker's uncommitted file). Open: derived facts on the fallback axis have no period start date; DD and DLTR cash-flow truncation is only partly named (covered by S4.3).
- **S4.2 verified** (edb5c73, 3ee6928, b560189 .. a8202f4; main-loop review of `fa/statements.py`, `financial_values.py`, `peer_earnings.py`): [report](../coverage/S4.2-REPORT.md). DTE 138 → 450 and XEL 201 → 535 derived figures, every revenue cell citing `RegulatedAndUnregulatedOperatingRevenue`; no other company's tables change (fallback read in a second query only when no standard revenue row exists, so Dominion keeps its exact rows and order). 20 original goldens and SYF byte-identical; DTE regenerated (164 figures unchanged, 381 added); XEL groups added. Shadow 1,849,330 calls, 0 mismatches; suite 5,943 passed. Open: dashboard series (`fa/pipeline.py` 1689/1804/1907) still read standard concepts only, so DTE/XEL dashboard revenue is empty while Financials shows it; **XEL FY2025 net income cites a DEF 14A proxy filing instead of the 10-K** (provenance defect, pre-existing, scale unknown); the concept tier depends on the 7-year look-back.
- **S4.3+S4.4 verified (C1, C2, C3, C4 produced)** ([report](../coverage/S4.3-REPORT.md), [universe](../coverage/UNIVERSE-2026-10-15.md), [matrix](../coverage/COVERAGE-MATRIX-2026-10-15.md), [period/TTM inventory](../coverage/PERIOD-TTM-INVENTORY-2026-10-15.md)): 45,591 cells — 37,174 supported, 5,689 unavailable, 1,218 conflicting, 536 unsupported, 501 unassessed, 473 stale. Largest gaps: 1,857 primary documents never indexed (rate limits) and 2,832 missing earnings-release cells; retry is gate **G4** (paid embeddings ~$3 estimate, production writes). `explain_identities` added (no output change; goldens unchanged). TTM: 25,004 checked, none break consecutiveness/completeness/span. **Two correctness defects found:** 12 proven fiscal names in 9 companies are wrong (STX FY2025 shown as FY2027; CRWD, NTAP, VEEV off by one year), and 20 fiscal-Q4 TTM figures in 16 companies disagree with the filed year (NI revenue +$4.64B, DD net income −$867M; recast and original quarters mixed).
- S4.7 (withhold contradicted fiscal names and non-reconciling Q4 TTMs, Python and Rust together): `opus`/`high` builder running.
- S4.5 provider options research: `sonnet`/`medium` scout launched → `docs/coverage/PROVIDER-OPTIONS-2026-10-15.md`.

## Phase 5: Rust parsing, filing diff and search

Status: **planned**, S5.0 in progress. [Ingest inventory](../rust/INGEST-INVENTORY.md): stored chunks cannot be goldens (current Python reproduces 4 of 10 sampled filings); the 37 GB cache holds every body, so parity runs need no network; the only diff today is the 10-K Item 1A heading overlap. Spec: [PHASE-5-SPEC.md](../rust/PHASE-5-SPEC.md) (R1–R10); scope readings in PENDING-APPROVALS Q9. Carries the open `rust-core-speed` milestone (goal item 4) as R9.

- **S5.0 verified (R1)** (d606e92 .. d91b431): [report](../rust/S5.0-REPORT.md), [drift](../rust/INGEST-DRIFT-2026-10-15.md). `scripts/capture_ingest_golden.py` (`fa-ingest-golden-v1`); tier S committed (9 groups, 88 cases, 3.4 MB), tier M manifest (2,048 digest cases over 968 sources); `--check` green under Python 3.14.6 and 3.12.10. Facts flatten equals the `facts` table for the 20 issuers; chunk drift: 193 of 381 documents exact. Three ingest defects pinned (CANDIDATE-FIXES I1–I3).
- **S5.1+S5.2 verified (R2, R3)** (fa-ingest crate + `fa-ingest-cli`, up to de08754): [report](../rust/S5.1-REPORT.md). Exact on every cached file: 501/501 companyfacts (12,725,113 rows, equal to `facts` on keys and values), 502 submissions + 861 pages (206,214 records), 10,266/10,266 exhibit picks; tier S native + wasm32-wasip1; 470,000 fuzz cases. Speed: facts 4.9× (vs 3.14) / 3.0× (vs 3.12), submissions 3.8×, exhibit pick 2.5×. 371 stale stored `frame` values in 7 issuers (data drift). Open: live binding/shadow, CI step only run locally, 3.12 vs 3.14 timestamp-parser difference on synthetic edge cases (port follows 3.14).
- S5.3 (heading diff exact port + MD&A and 10-Q extension) and S5.4+S5.5 (section split + cl100k chunking): `opus`/`high` builders running. Disk: removed `rust/target-gateway` (710 MB build cache) to stay above the 3 GB floor.

## Next step

Review S3.1, S4.1 and S5.0 reports as they land (Fable reviews the analytics and Rust parity hunks itself), push verified slices, then launch S3.2/S3.3/S3.4, S4.2/S4.3 and S5.1.
