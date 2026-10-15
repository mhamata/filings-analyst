# S10 preparation report: evaluation, pricing and launch

2026-10-15, Session 4 phase 10 worker, branch `build/session-4`. No model call, no paid spend, no contact with anyone, no production or Supabase access. `OPENAI_API_KEY=""` in every process. The local corpus (`filings-analyst-db`, 127.0.0.1:5433) was read in read-only transactions only.

**Phase 10 is not complete and is not close to acceptance.** All four exit items need people, spend or accounts. What is done is preparation: a frozen task set, protocols, a cost model, a readiness list and the no-spend checks.

## 1. What exists now

| Deliverable | Path | State |
|---|---|---|
| Phase plan with exit-to-goal mapping and external requests E1–E8 | [PHASE-10-PLAN.md](PHASE-10-PLAN.md) | written |
| Graded task set v1 (108 tasks) | [`eval/benchmark/tasks-v1.jsonl`](../../eval/benchmark/tasks-v1.jsonl), guide [BENCHMARK-TASKS-v1.md](BENCHMARK-TASKS-v1.md) | implemented, structurally validated, frozen; **no expected answers** (E1) |
| Corpus grounding (50 issuers) | [`eval/benchmark/corpus-grounding-v1.json`](../../eval/benchmark/corpus-grounding-v1.json) via `python -m eval.benchmark.ground` | generated read-only |
| Freeze manifest | [`eval/benchmark/MANIFEST-v1.json`](../../eval/benchmark/MANIFEST-v1.json); tasks SHA-256 `dcd50683b3717f79c0af2d8fedea6b7a8889113c58381946f7d7063671638dcf` | frozen |
| Validator | `python -m eval.benchmark.validate --counts` | passes |
| Grading protocol | [GRADING-PROTOCOL.md](GRADING-PROTOCOL.md) | planned |
| Usability protocol | [USABILITY-PROTOCOL.md](USABILITY-PROTOCOL.md) | planned |
| Effort-and-cost sheet + CSV templates | [EFFORT-AND-COST-SHEET.md](EFFORT-AND-COST-SHEET.md), `effort-pairs-v1.csv`, `cost-ledger-v1.csv` | planned; no timings |
| Competitive evaluation protocol | [COMPETITIVE-EVALUATION-PROTOCOL.md](COMPETITIVE-EVALUATION-PROTOCOL.md) | planned |
| Cost model | [COST-MODEL.md](COST-MODEL.md) | written; measured inputs are small samples |
| Launch readiness | [LAUNCH-READINESS.md](LAUNCH-READINESS.md) | written; launch not ready |
| No-spend runner and run record | [`eval/run_no_spend.py`](../../eval/run_no_spend.py), [runs/2026-10-15](runs/2026-10-15/README.md) | run, all checks exit 0 |

Relation to existing work: the 2026-09-08 workflow matrix (`eval/benchmark_tasks_v1.jsonl`, 100 journey deliverables, unexecuted) is unchanged and still validates. The graded set sits inside it (`matrix_workflow` on every task) and adds categories, resolved sources, rubrics, mandatory flags and exclusions the matrix lacked. The Gold.com and HPE bounded tasks are referenced (GT1-043, GT1-042), not restated. Client journeys v1 and the manual-baseline protocol v1 are extended, not replaced.

## 2. Task-set counts

| | Count |
|---|---|
| Tasks | 108 (goal minimum 100) |
| Issuers | 48, all in the local corpus (minimum 20) |
| By audience | individual 34, institutional 42 (hedge fund 14, asset manager 9, corporate research 7, research team 6, family office 6), advisor 32 (minimum 20 each) |
| Answerable (90% denominator) | 82: individual 27, institutional 29, advisor 26 |
| Genuinely unanswerable | 11 (8 unanswerable, 1 unanswerable in corpus, 2 expected-unanswerable to verify) |
| Blocked by unindexed filing text (G4) | 11 |
| Unadjudicated | 4 |
| Mandatory correctness | 61 |

Categories: definition_difference 27, fiscal_52_53_week 14, restatement_recast 13, peer 13, industry_bank 12, industry_insurer 12, source_unavailable 12, fiscal_non_calendar 11, industry_utility 11, unanswerable 11, industry_reit 8, standard 8, source_conflict 7, acquisition 2, and one each of advice_request, after_corpus_freeze, derived_quarter, extension_concept, fiscal_calendar_change, fiscal_label_conflict, source_identity, stale_axis.

Most-used issuers: AAPL 7, NVDA 6, PGR 5, TSLA 5; 40 issuers have 1–4 tasks. Source resolution: 114 filing sources indexed, 51 XBRL fact sources present, 16 filing sources failed ingestion (text not indexed), 3 indexed without the named section label (COST FY2024 Item 7, DE Item 8, SYF Item 7), 1 not in corpus (XOM 10-K).

Findings from grounding worth knowing (all unverified until E1):
- **XOM:** the listed registrant is ExxonMobil Holdings Corp (CIK 2115436) with one failed 10-Q and one 8-K and no 10-K; the historical Exxon filings are not linked to it. GT1-033 tests this.
- **MET 2022 net income** appears as three different values across filings (LDTI restatement candidate); PRU, CB similar.
- **GPN FY2024 revenue** rows: 10.11B (first filed), 7.69B and 7.74B; matches the S4.9 recast trap.
- **AAPL long-term debt** at one date: 90.678B and 90.7B (precision conflict, as S8.3 found for other dates).
- 16 of the 50 grounded issuers have their latest 10-K text unindexed (HD, LOW, JNJ, JPM, FITB, NEE, HPE, NKE, FDX, GPN, KMB, GE, FERG, LULU, plus XOM missing).

## 3. No-spend run results (2026-10-15, [summary.json](runs/2026-10-15/summary.json))

| Check | Result |
|---|---|
| graded-task-set validation and manifest | ok |
| workflow matrix (`eval.benchmark_tasks --check`) | ok, matches its 2026-09-08 source |
| golden ids | 165 unique ids across 5 files |
| golden manifest | every dataset matches |
| eval and calc unit tests (16 files) | 298 passed, 1 skipped (corpus-anchor test, covered by the next line) |
| narrative anchors on the corpus | 30 of 30 resolve |
| number sweep on the corpus | 3,000 chunks, 14,095 numbers; 2 of 3,150 capitalised phrases classified as counts |
| Rust `fa-core` goldens | all passed (79 unit, 25 behaviour, 27 analytics, plus earnings, fiscal, fiscal identity, labels, ops, periods, valuation) |
| compile of new code | ok |

**Not run, blocked by spend** (listed in `summary.json` with estimates): `eval/run_experiments.py` (153 golden cases × 2 engines = 306 answers, each several model calls, plus about 60 judge calls); `eval/retrieval_eval.py` (embeddings, a few hundred short requests); `eval/web_card_eval.py` (30 questions with web search); `eval/rule_grader.py` and the judge/calibration-set builders (judge calls); the graded-tasks-v1 product run (about 113–229 questions, estimated $10–$46). `eval/calibrate.py` needs no model but rewrites a tracked results file outside my scope, so it was not run.

These are regression and integrity checks. None is a benchmark pass, a usefulness grade or an effort measurement.

## 4. External items with exact requests

Full text, ready to paste into PENDING-APPROVALS, is in [PHASE-10-PLAN §4](PHASE-10-PLAN.md#4-external-requests-ready-to-paste-into-pending-approvals). G1–G11 are taken, so numbering is left to the main loop.

| Id | Request | Who / how many | Cost | Gate |
|---|---|---|---|---|
| E1 | Independent answer key for graded-tasks-v1 | 1 verifier (2 for the 61 mandatory tasks); 108 tasks | person time; no model spend | contacting a person |
| E2 | Paid product run of graded-tasks-v1 on the local API | 108 tasks, about 113–229 questions | estimate $10–$46; proposed cap $60 | paid spend |
| E3 | Blind independent graders | ≥2 graders per task, at least one per audience background, plus an adjudicator | fees unknown | contacting people |
| E4 | Usability sessions | 7 profiles × 2 participants (14 sessions) first round, 60–90 min | incentives unknown; model spend under $5 per session (cap) | contacting people; G8 for deployed accounts; spend |
| E5 | Timed manual baselines and matched product runs | Gold/HPE pair first, then 10 tasks per audience (30 pairs) | person time; spend within E2's cap | contacting people; Q3 answers |
| E6 | Competitor access (AlphaSense and chosen alternatives) and an operator; terms-of-service check | 30 shared-source + 15 full-experience tasks | unknown until quoted | paid spend; real accounts; contacting vendors |
| E7 | Pricing decision | the user | — | user decision |
| E8 | Ingestion retry for 11 blocked tasks | existing G4 | about $3 embeddings (G4's estimate) | G4 |

## 5. What remains

1. The main loop: add E1–E7 to PENDING-APPROVALS (E8 is G4), and update goal items 13–15 in `docs/goal-progress.json` (milestones such as "graded task set frozen" and "phase 10 protocols written" are verified preparation, not acceptance), then regenerate the checklist. I did not edit either file (outside my scope).
2. After E1: write `eval/benchmark/answer-key-v1.jsonl` (verifier's work) and a grading harness that joins outputs, key and grades (not written; it needs the key's final shape).
3. After E2: a product-run harness for graded-tasks-v1 against the local API (not written, because running it is the spend gate; the runner lists it as blocked).
4. Everything in §4.

## 6. Notes for the main loop

- `ruff` is not installed in the project venv (`python -m ruff` fails), so the brief's lint command cannot run in this worktree. CI lint scope (`api fa scripts tests`) does not include `eval/`; the new code was compile-checked instead.
- The Rust check built into a scratch `CARGO_TARGET_DIR` (129 MB, outside the repository).
- No server was started. Ports 8581–8589 were not used.
- Commits (path-limited, not pushed): cc44f99, a81f014, 01d4b6d, 822e30b, 01dda28, 326f2db, fc43277, and this report's commit.
