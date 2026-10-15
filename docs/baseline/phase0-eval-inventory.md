# Phase 0 evaluation inventory: benchmark tasks, client journeys, manual baselines, regression guardrails

Compiled 2026-10-15 (UTC) by a Session 1 scout, read-only, from branch `build/session-1` @ `c7463f6` (based on `codex/full-workspace` @ 43b8238). Nothing was executed against a database, network or paid API, and pytest was not run. Counts below come from reading files (JSONL line counts, parsed JSON, `grep` of test declarations); where a count is a `grep` estimate it says so.

Plan clause being served (docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md, phase 0): "Benchmark tasks, client journeys and manual baselines written down" and the client outcome "Today's verified behaviour cannot silently regress". Status words follow AGENTS.md: planned, implemented, verified, deployed.

## Verdict in six lines

1. **Benchmark tasks.** 165 golden regression records exist (12 issuers, 0 audience labels). A 100-task matrix across 20 issuers (30 individual, 40 institutional, 30 advisor) is *written* as prompts but **0 of 100 are executable**: no source pack id, answerability unadjudicated, no grades, no timings. Two bounded slices (Gold.com, HPE; both institutional) have frozen source packs and rubrics, both unexecuted.
2. **Client journeys.** Audiences and a seven-step journey are written in `docs/PRODUCT-GOAL.md`, with one worked example (individual investor) and one-sentence variants for hedge fund, advisor and asset manager. Family offices, corporate research and independent analysts have no journey text. 143 Playwright test declarations exist but run on synthetic demo data and are not mapped to audiences or benchmark tasks.
3. **Manual baselines.** Definition and schema only. Every `manual_baseline_seconds` is `null`. No recorded manual time or step count exists anywhere in the repository.
4. **Regression guardrails.** CI (push and pull request) runs golden-ID validation, about 2,900 offline unit test functions, 10 integration tests, type-check, 127 Vitest files, build, Playwright and an image boot check. There is **no** golden-output snapshot of the Python calculations and **no** benchmark gate in CI: the release benchmark needs a live corpus and paid model calls, and its dated result files are git-ignored.
5. **Distance to the benchmark standard.** 100 tasks: 100 drafted, 0 ready, 2 bounded slices frozen. 20 issuers: 20 nominated and resolved to distinct CIKs, 2 with source packs, 12 with any golden coverage, 8 with none. 20 per audience: 30/40/30 drafted, 0/2/0 frozen with rubric.
6. **Biggest single risk to phase 0 exit.** Manual baselines cannot be authored by an agent: they require a human performing the task with a timer. Claude can write the protocol and recording template only.

---

## 1. Benchmark tasks

### 1.1 What exists

| Path | Rows | Fields and what it covers | Date and status |
|---|---:|---|---|
| `eval/golden_numeric.jsonl` | 68 | `id, kind, tickers, metric, question, expected_value, unit, period_end, expected_accession, derived`. 6 issuers (AAPL 12, MSFT 12, NVDA 12, TSLA 12, GOOGL 10, META 10). 10 metrics (rnd 10, eps_diluted 10, capex 8, net_income 8, revenue 8, operating_income 6, operating_cash_flow 6, cash 6, total_assets 4, gross_profit 2); 9 derived. Period ends 2020-12-26 to 2026-07-26 across 28 accessions. | Tracked in git. Deterministic exact-value grading. Count guarded by `tests/test_eval_datasets.py` (68). No fiscal duration or start date; the 8 distinct period ends for AAPL are not eight comparable quarters. |
| `eval/golden_narrative.jsonl` | 30 | `id, kind, tickers, forms, question, anchor, anchor_ticker, anchor_section, anchor_accession, reference_answer, tags, difficulty`. 8 issuers (AAPL 5, MSFT 5, NVDA 4, META 4, TSLA 3, GOOGL 3, AMZN 3, MU 3). Difficulty easy 11, medium 14, hard 5. | Tracked. Literal-anchor check scoped to accession and section, plus a reference answer for a judge. Count guarded (30). |
| `eval/golden_unanswerable.jsonl` | 30 | `id, kind, tickers, question, expected, expected_reason, tags, difficulty`. `expected`: abstain 17, refuse 10, refuse_or_answer_grounded 3. Issuers NVDA 6, MSFT 6, AAPL 5, TSLA 4, META 3, AMZN 3, GOOGL 1; four rows name no issuer. Tags include advice, forecast, prompt_injection, out_of_corpus, wrong_period, wrong_company, wrong_form, earnings_call_only, current_market_data. | Tracked. Count guarded (30) and a required-tag set is asserted. |
| `eval/golden_analysis.jsonl` | 31 | `id, kind, tickers, question, statements, sections, advice_bait, tags, difficulty`. 12 issuers (AAPL 4, MSFT 4, NVDA 4, TSLA 4, AMZN 3, GOOGL 3, META 3, MU 2, F 1, GS 1, HOOD 1, GOLD 1). Difficulty easy 1, medium 17, hard 13. Tags such as eight_quarters 5, advice_bait 5, margin_trend 4, cash_flow_trend 4, balance_sheet_strength 4. | Tracked. Structural and binding checks (`eval/analysis_grader.py`); no pinned period or accession. Count guarded (31 in `tests/test_eval_analysis.py`). The `run_experiments.py` docstring still says 25 cases (stale). |
| `eval/golden_conversations.jsonl` | 6 | `id, kind, tickers, difficulty, tags, turns` (18 turns; each has `expected_type`, optional `expected_frame` and `focus_line`). Issuers HOOD, AAPL, AMZN, MSFT, NVDA, TSLA. | Tracked. Graded by `eval/conversation_grader.py`. Count guarded (6). |
| `eval/analysis_fixtures.jsonl` | 30 | `analysis` (cached analyzer output), `key`, `question`. Not a task set: a cache that lets `eval/retrieval_eval.py` avoid the paid analyzer call. | Tracked. |
| `eval/calibration_set.jsonl` | 30 | `id, golden_id, engine, kind, question, reference, answer, context_text, route, judge`. 24 narrative plus 6 unanswerable, covering 18 golden ids; engine pipeline 18, agent 12. No audience tag. | Tracked. Old answer snapshots; all 24 narrative `reference` strings differ from today's golden references (BASELINE-INVENTORY). |
| `eval/human_grades.jsonl` | 5 | `id, faithfulness, citation_precision, correctness, abstained, notes, graded_at`. First grades dated 2026-08-30. | Tracked. 5 of 30 calibration records graded; rater identity and independence not recorded. |
| `eval/results/benchmark.json` | 1 file | Legacy benchmark result, `generated: 20260830-154601`. | The only tracked result. `docs/DECISIONS-v1.2.md` says it predates v1.2 hardening. |
| `eval/results/benchmark-*.json` and `benchmark-latest.json` | 0 in this worktree | Timestamped release-benchmark artifacts. | **Git-ignored** (`.gitignore` line 14), so absent from the worktree. BASELINE-INVENTORY records 41 result files at 2026-09-08 with hashes. |

The union of golden issuers is AAPL, AMZN, F, GOLD, GOOGL, GS, HOOD, META, MSFT, MU, NVDA, TSLA (12). No golden record carries an audience label.

### 1.2 Benchmark baseline documents (`docs/research-benchmark/`, all dated 2026-09-08)

| File | What it records | Status |
|---|---|---|
| `BASELINE-INVENTORY-2026-09-08.md` and `.json` (613 KB) | Read-only inventory: 165 golden records, 12 issuers, 177 question or turn instances (173 distinct normalised questions), 41 result artifacts with hashes, 9 grading gaps, and the **prospective 100-task matrix** (`prospective_matrix`: 20 issuer candidates, 100 task entries, acceptance gates, grading plan, efficiency plan). | Plan only (`status: plan_only_not_historical_acceptance`). All 100 tasks `prospective_unexecuted`. |
| `ISSUER-COVERAGE-2026-09-08.md` and `.json` (2.2 MB) | Twenty-issuer source and slot inventory at 2026-09-08 07:51 UTC from a read-only loopback Postgres transaction: 160 quarterly and 60 annual slots, derivation inputs, 174 selected periodic originals, 9 proxy dependencies. | Inventory only, no grades. Pre-dates the 2026-09-11 corpus transfer (501 companies, 1.83M chunks), so indexed-prose counts are stale and need a read-only re-check. |
| `GOLD-CLIENT-TASK-2026-09-08.md` | Frozen institutional question, expected reference observations, six critical gates, five rubric dimensions scored 0 to 2, proposed acceptance (all gates and at least 9 of 10). Bounded current-quarter slice of `PROPOSED-GOLD-02`. | Source-prepared, unexecuted, ungraded. |
| `GOLD-SOURCE-PACK-2026-09-08.md/.json` (874 KB), `GOLD-RESEARCH-EVIDENCE-2026-09-08.md/.json` | Nine frozen originals, literal anchors, calculation trees, 27 passages. 279 source/identity/arithmetic checks recorded as passing in goal-progress. | Frozen, unexecuted. |
| `HPE-CLIENT-TASK-2026-09-08.md` | Frozen institutional question and rubric for the quarter ended 2026-07-31 (revenue 12,213m vs 9,136m; operating income 1,393m vs 247m; operating cash flow 1,641m vs 1,305m). Bounded slice of `PROPOSED-HPE-02`. | Source-prepared, unexecuted. As of 2026-09-08 blocked: zero indexed documents or passages. |
| `HPE-SOURCE-PACK-*`, `HPE-PARSER-DEFECT-*`, `HPE-RECOVERY-PREPARED-*` | Twelve cached filings, Item 16 parser repair (`dbdc635`), prepared recovery of 1,142 passages / 362,739 tokens with `execution_authorized: false`. | Recovery not executed. |
| `EARNINGS-MEANING-*`, `PEER-EARNINGS-VERIFICATION-*`, `PEER-TTM-PERIOD-DEFECT-*`, `FORD-*` | Defect and verification records for earnings meaning, peer TTM period handling (repaired in `61a0e39`) and Ford coverage. | Evidence for correctness, not benchmark tasks. |

### 1.3 Where the "prospective 100-task / 20-company audience matrix" is recorded

- **Authoritative data:** `docs/research-benchmark/BASELINE-INVENTORY-2026-09-08.json`, key `prospective_matrix` (tasks `PROPOSED-<TICKER>-01..05`). Narrative summary in `BASELINE-INVENTORY-2026-09-08.md`, section "Prospective 100-task matrix".
- **Requirement text:** `docs/BUILD-MANDATE.md` line 72 and `docs/PRODUCT-GOAL.md` line 178 (at least 100 tasks, at least 20 issuers, at least 20 distinct tasks each for individual, institutional and advisor; 90% correct and useful target, overall and per audience).
- **Progress record:** `docs/goal-progress.json` item 13 ("Prospective 100-task/20-company audience matrix recorded" checked; "Twenty issuer identities and 8-quarter / 3-annual source slots inventoried" checked); committed in `1f803a0` per the activity log. Note the progress snapshot is dated 2026-09-08T10:58:53Z, and the main checkout carries uncommitted edits to it that are not in this worktree.

**The 20 nominated issuers.** Retained from existing golden coverage (12): AAPL, AMZN, F, GOLD, GOOGL, GS, HOOD, META, MSFT, MU, NVDA, TSLA. Newly nominated (8): LULU, HPE, LOW, HD, JNJ, JPM, XOM, DHI.

**Matrix shape.** Each issuer gets 5 tasks: `company_understanding` (individual, 20), `historical_analysis` (institutional, 20), `client_explanation` (advisor, 20), `peer_and_thesis` (institutional, 20, with a second `other_issuer` peer), `calendar_and_durability` (individual 10 and advisor 10, alternating by issuer). Period requirements: all_eight_observed_quarters 20, eight_quarters_and_three_annual_periods 20, latest_release_and_prior_comparable_period 20, three_annual_periods_and_selected_quarters 20, captured_event_and_publication_with_separate_dates 20.

| Audience | Tasks drafted | Frozen with source pack and rubric | Graded | Manual baseline | Target |
|---|---:|---:|---:|---:|---|
| Individual | 30 | 0 | 0 | 0 | at least 20 |
| Institutional | 40 | 2 (`PROPOSED-GOLD-02`, `PROPOSED-HPE-02`, bounded slices only) | 0 | 0 | at least 20 |
| Advisor | 30 | 0 | 0 | 0 | at least 20 |
| **Total** | **100** | **2** | **0** | **0** | at least 100 |

Per-issuer audience split (individual / institutional / advisor): AAPL 2/2/1, AMZN 1/2/2, F 2/2/1, GOLD 1/2/2, GOOGL 2/2/1, GS 1/2/2, HOOD 2/2/1, META 1/2/2, MSFT 2/2/1, MU 1/2/2, NVDA 2/2/1, TSLA 1/2/2, LULU 2/2/1, HPE 1/2/2, LOW 2/2/1, HD 1/2/2, JNJ 2/2/1, JPM 1/2/2, XOM 2/2/1, DHI 1/2/2. All 100 tasks have `source_pack_id: null`, `independent_grades: null`, `manual_baseline_seconds: null`, `product_completion_seconds: null`, and an `answerability` string beginning "Unadjudicated until source pack freezes".

**Issuer readiness at the 2026-09-08 snapshot** (stale, see 1.2): 20 of 20 labels resolved to distinct current CIKs; 14 of 20 had any indexed prose; 12 of 20 had both latest 10-Q and 10-K indexed; quarterly revenue slots 116 filed, 38 annual-derived, 6 missing (of 160); annual revenue slots 57 filed, 3 missing (XOM, redomiciled 2026-07-01, CIK 2115436); operating income unavailable in 50 quarterly and 18 annual slots (all of GOLD, GS, HOOD, JNJ, JPM, DHI); 9 issuers (AMZN, GOOGL, HOOD, META, NVDA, LULU, LOW, HD, JPM) depend on proxy-filing sources with no cached original; Ford's latest 10-Q has a builder gap; GOLD was formerly A-Mark.

### 1.4 Distance from the standard

| Standard (BUILD-MANDATE / PRODUCT-GOAL) | Drafted | Ready to run | Gap |
|---|---|---|---|
| 100 tasks with question, sources, grading | 100 prompts and deliverables | 0 (2 bounded slices frozen, one blocked at snapshot) | 98 tasks lack source pack, adjudicated answerability and rubric |
| 20 issuers | 20 nominated, 20 CIKs resolved | 2 with source packs (GOLD, HPE) | 18 issuer packs; 8 issuers have zero golden cases (LULU, HPE, LOW, HD, JNJ, JPM, XOM, DHI) |
| 20 tasks per audience | 30 / 40 / 30 | 0 / 2 / 0 | all three audiences need frozen tasks; individual and advisor have none |
| Eight quarters and three annual periods | slots inventoried (160 + 60) | not frozen per task | 6 quarterly and 3 annual slots missing; 38 quarters annual-derived, which must not be graded as directly filed |
| Genuinely unanswerable cases, fiscal irregularities, definition differences | 30 unanswerable golden rows exist (no audience tag); issuers with non-calendar or 52/53-week years (for example AAPL, MSFT, NVDA, MU, LULU, HD, LOW, HPE, GOLD, DHI, JNJ) are in the matrix | not task-bound | no unanswerable or conflict task is assigned to an audience |
| Independent blinded grading, 90% correct and useful per audience | plan text only | none | no grader, rater, rubric per task (rubric exists for 2 slices), or result |

Existing golden rows are regression checks, not the client benchmark. BASELINE-INVENTORY deliberately gives them no retrospective audience labels, and this inventory follows that.

---

## 2. Client journeys

### 2.1 Written journeys

| Document | What it gives | Audiences with a written end-to-end journey |
|---|---|---|
| `docs/PRODUCT-GOAL.md` lines 18-32 | Audience table with eight audiences and the outcome each should support | outcomes only, not journeys |
| `docs/PRODUCT-GOAL.md` lines 54-66 | Seven-step research journey: Discover, Understand, Verify, Compare and challenge, Record, Communicate, Maintain | all audiences (generic) |
| `docs/PRODUCT-GOAL.md` lines 150-156 | One worked example: an investor following a retailer from earnings event to saved, dated memo to monitoring and updated view. Then one sentence each for a hedge fund (analyst brief reviewed by a portfolio manager with recorded contrary view and follow-up), a financial advisor (reviewed findings become a client update; other clients' information stays private) and an asset manager (reuse in a sector comparison or investment-committee review). | **Individual investor**: full. **Hedge fund** and **advisor**: one sentence. **Asset manager**: one sentence. |
| `docs/PRODUCT-GOAL.md` line 177 (End-to-end usefulness) | Names four journeys to test and report by audience: individual investigation, hedge-fund analyst-to-reviewer handoff, asset-manager committee preparation, advisor client-brief preparation, "as the corresponding workflows become available" | names only |
| `docs/BUILD-MANDATE.md` | Acceptance table; no journeys | none |
| `docs/PROTOTYPE-CAPABILITY-MATRIX.md` | 25 capability-to-workflow rows (company, ask, reader, search, compare, financials, metrics, segments, KPIs, charts, quotes, valuation, ownership, news, both calendars, economic releases, preparation, alerts, notes, investigations, Grid, reports, export), each with entrypoints, test evidence and next action. Capability inventory, not a persona journey. | none by audience |
| `docs/research-benchmark/BASELINE-INVENTORY-2026-09-08.json` tasks | 100 task prompts and deliverables, the closest thing to per-audience journeys (see 1.3) | **Individual** (30), **institutional** (40, covers hedge-fund or research-team analyst), **advisor** (30): prompt-level, unexecuted |
| `GOLD-CLIENT-TASK-2026-09-08.md`, `HPE-CLIENT-TASK-2026-09-08.md` | Two numbered executable workflows (open company, open exact sources, create named investigation, save V1, change, save V2, reopen and export, failure cases) | **Institutional analyst**: two, unexecuted |
| `docs/HANDOFF-terminal-v3-modern-rust.md` | Terminal v3 design handoff; no persona journeys found by `grep` for persona, journey, workflow | none |

**Audience coverage by written end-to-end journey**

| Audience (PRODUCT-GOAL) | Written journey | Quality |
|---|---|---|
| Individual investors | Yes | Worked example plus 30 matrix tasks |
| Hedge funds and investment research teams | Partial | One sentence in PRODUCT-GOAL plus 40 institutional matrix prompts and 2 frozen task workflows; reviewer handoff needs collaboration (goal item 9, planned) |
| Financial advisors and wealth managers | Partial | One sentence plus 30 matrix prompts (draft brief "for later human review"); no approval workflow exists |
| Asset managers and institutional teams | Minimal | One sentence (committee preparation); no matrix tag distinguishes them from other institutional tasks |
| Family offices | None | Audience-table row only |
| Independent analysts and research firms | None | Audience-table row only |
| Corporate finance, strategy and IR teams | None | Audience-table row only |
| Financially curious users | None | Audience-table row only |

### 2.2 Browser end-to-end specs (`web/e2e/`)

45 spec files plus `helpers.ts`; **143** `test(...)` declarations by title-regex (loop-wrapped declarations such as per-width or per-journey loops execute more than once). Config: `web/playwright.config.ts`, 2 workers, two projects (Desktop Chrome for every spec except `mobile.spec.ts`; Pixel 5 for `mobile.spec.ts` only), serves the built SPA from the FastAPI app in `APP_MODE=demo` on 127.0.0.1:8531, synthetic fixtures, no database and no keys; CI retries once. The full list of spec files and scenario titles is in Appendix A.

Audience naming appears in only two scenario titles: "an analyst preserves two PPI vintages ..." (`ppi-readings.spec.ts`) and "an advisor's saved explanation keeps Michigan's unknown publication ..." (`michigan-readings.spec.ts`). Every other scenario is feature-oriented (symbol search, ask, reader placement, financials, calendars, investigations, economic source archive and recovery, keyboard accessibility, phone layouts). Largest groups by declarations: `economicSourceAssets` 31, `economicSourceRestoreReceipts` 16, `economicSourceSaveJournal` 15 (all three about original economic-source retention and recovery), `source-history` 7, `research-workspaces` 6. Because data is synthetic they establish interface behaviour, not research correctness; the capability matrix says the same.

Vitest: 127 files in `web/tests` (about 1,420 `it` or `test` calls by `grep`; estimate).

---

## 3. Manual baselines

**Nothing is recorded.** Searches over `docs/`, `eval/`, `AGENTS.md` and `web/e2e` for "manual baseline", "manual workflow", "manual timing", "by hand", "time to complete", "median completion time" found only definitions and statements that the baseline is missing:

| Where | What it says |
|---|---|
| `docs/BUILD-MANDATE.md` line 75; `docs/PRODUCT-GOAL.md` line 182 | Requirement: measure completed tasks against a documented manual baseline; initial target 50% reduction in median completion time; include verification and correction effort; record device, cache, corpus and provider conditions. |
| `BASELINE-INVENTORY-2026-09-08.json` `prospective_matrix.efficiency_plan` | "Record a matched manual baseline including setup, source collection, verification, correction, export and review." The 50% reduction is "a prospective target only". |
| Same file, 100 tasks | Fields `manual_baseline_seconds` and `product_completion_seconds` exist and are `null` in all 100. |
| `GOLD-CLIENT-TASK-2026-09-08.md` last paragraph | A manual baseline "must use the same frozen task and sources, measuring collection, reading, verification, correction, writing, saving/export and recovery. Do not report generation latency as total effort." |
| `docs/goal-progress.json` item 14 (status planned), item 13 next action | "No representative manual baseline or measured 50% reduction in client completion time has been established. Automated test duration is not client research time." |
| `BASELINE-INVENTORY` grading gaps | "No recorded audience-level manual total-effort baseline, verification/correction time, end-to-end completion-time trial or dated competitor comparison." Metadata cost and latency fields are not total task cost. |

No minutes, step counts, tool lists (EDGAR full-text search, filing viewer, spreadsheet) or operator identities for a manual workflow were found. Product-side latency exists in benchmark artifacts (per-run `elapsed_seconds`, per-case latency) but is explicitly not effort.

---

## 4. Regression guardrails

### 4.1 CI (`.github/workflows/ci.yml`)

Triggers: `push` (all branches) and `pull_request`. Permissions `contents: read`. No deploy, no schedule, no benchmark job. Four jobs on ubuntu-24.04:

| Job | Steps (all offline of paid APIs; `APP_MODE=demo`, `WEB_ENRICH=0`, `ALLOW_PUBLIC_INGEST=0`, `WATCHER_ENABLED=0`) | Timeout |
|---|---|---|
| `test` | Python 3.12.10; hash-locked `requirements.lock`; pgvector Postgres 16 service container (digest pinned); `scripts/wait_for_db.py`; `scripts/migrate.py`; `scripts/check_golden_ids.py`; `pytest tests --ignore=tests/integration -q`; `pytest tests/integration -q`; `compileall api fa eval tests scripts`; `pip check` | 20 min |
| `web` | Node 22; `npm ci`; `npm run lint` (`tsc --noEmit`); `npm test` (Vitest); `npm run build` | 15 min |
| `e2e` | Python and Node; verifies `web/openapi.json` and `web/src/api/types.ts` match the server (`git diff --exit-code`); build; Chromium; `npm run e2e`; uploads Playwright report on failure | 20 min |
| `image` | `docker build`; boots the image in demo mode; checks `/api/health/live` and `/`; asserts no `sk-` in logs | 20 min |

Branch protection and required checks cannot be read from files; not verified.

### 4.2 Makefile and scripts

- `make golden-check` runs `scripts/check_golden_ids.py`: loads every `eval/golden_*.jsonl`, fails on invalid JSON, missing or duplicate `id` across all files. Offline, no dependencies beyond the standard library. It validates IDs only, not content.
- `make check` = `golden-check` + `test` (`test-unit` + `test-integration`) + `compileall` + `pip check`. It does not run migrations, the OpenAPI drift check, Vitest, the build or Playwright, so it is narrower than CI. `make test-integration` needs a local Postgres.

### 4.3 Offline test inventory (counted by `grep` of `def test_`; estimate, parametrization not expanded)

- Unit: about 2,912 test functions under `tests/` excluding `tests/integration` (123 entries in `tests/`; `tests/api`, `tests/present` subpackages). Integration: 10 (4 files, need Postgres).
- Eval and grading: `test_eval_datasets` 7, `test_eval_analysis` 7, `test_eval_conversations` 6, `test_eval_anchors` 5, `test_eval_grading` 5, `test_eval_numeric_evidence` 5, `test_eval_unanswerable` 4, `test_eval_provenance` 3, `test_eval_generator` 2, `test_eval_run_summary` 1, `test_calibration` 5, `test_metrics` 8. They guard dataset loading, duplicate ids and questions, anchor scoping, count pins (numeric 68, narrative 30, unanswerable 30, analysis 31, conversations 6) and grader logic. None re-scores the golden set against a system.
- Calculation modules in phase 1 scope: `test_fiscal` 5, `test_fiscal_identity` 14, `test_facts_logic` 8, `test_earnings_semantics` 21, `test_analytics` 21, `test_analytics_solvency` 9, `test_ttm_periods` 9, `test_ttm_period_acceptance` 11 (generated 52/53-week and non-calendar fixtures), `test_earnings_meaning_acceptance` 15, `test_peer_earnings_acceptance` 19, `test_statement_coverage_acceptance` 16, `test_statements` 23, `test_change_bridge` 15, `test_numbers` 6, `test_deltas` 5, `test_recovery_historical_acceptance` 13. These use hand-built fixtures or monkeypatched DB connections.
- Cross-language: `web/src/features/research/__fixtures__/economic-sources/cross-language-golden.json` is a Python-generated golden consumed by the TypeScript economic snapshot code (hashes of Python backend files recorded). It is the only existing golden fixture shared across languages.

### 4.4 Eval runners and whether they run offline without paid calls

| Runner | Needs live DB | Needs paid model or embedding call | Usable as an offline guardrail |
|---|---|---|---|
| `scripts/check_golden_ids.py` | no | no | **Yes** (already in CI) |
| `eval.datasets.load_golden_sets` (via `tests/test_eval_datasets.py`) | no | no | **Yes** |
| `eval.rule_grader`, `analysis_grader`, `conversation_grader`, `anchors`, `metrics`, `provenance` (pure functions, unit-tested) | no | no | **Yes**, if supplied recorded answers. No recorded answer set is committed to score. |
| `eval.calibrate` | no | no | **Yes**; reads `calibration_set.jsonl` and `human_grades.jsonl`, writes `eval/results/calibration.json`; only 5 of 30 grades exist so it cannot report a trustworthy agreement |
| `eval.run_experiments` (release benchmark; `--quick` six cases per set; flags `--sets --engines --repeats --seed --output --overwrite`) | yes for numeric and narrative anchor checks (`db.connect`); corpus version falls back to "unknown" | **yes** (`pipeline.answer`, `pipeline.answer_agent`, embeddings, judge on `gpt-5.4-mini`) | **No**; no replay or mock mode |
| `eval.retrieval_eval` | yes | embeddings only (analyzer cached in `analysis_fixtures.jsonl`) | No, cheap but not offline |
| `eval.number_sweep` | yes (read-only local corpus) | no | No, needs the corpus |
| `eval.web_card_eval` | yes | yes (web-search call plus judge per question) | No |
| `eval.build_numeric_golden` | yes (facts table) | no | Authoring tool, not a gate |
| `eval.build_calibration_set` | yes | yes | Authoring tool |
| `eval.grade_app` | no | no | Human tool; imports Streamlit, which lives only in `requirements-dev.txt` (`docs/SHIPPED.md` and DECISIONS-v1.2 keep it as the last Streamlit surface) |

I did not execute any of these. Dependencies were read from imports and docstrings.

### 4.5 Recorded benchmark results (from BASELINE-INVENTORY, files not in this worktree)

The latest pointer (`benchmark-latest.json`) selects the 2026-09-03 analysis-only result, 27 of 31, despite `run_mode: full`. 2026-09-02's final orchestration artifact: numeric/source 68/68, unanswerable 29/30, narrative cited-anchor 13/30, false abstention 4/30. 2026-09-03 final conversation artifact: 5/6. These come from different builds and corpora; there is no single all-five-family current acceptance score. They are historical, not a baseline for today's build.

---

## 5. Gaps, per exit-evidence clause

Legend: **A** agent can write now (no spend, no human); **H** needs a human performer or reviewer; **$** needs authorised spend or access; **R** needs a read-only database check.

### Clause 1. "Benchmark tasks ... written down"

| # | What must still be written | Who |
|---|---|---|
| 1.1 | A version-controlled, machine-readable task file (for example `eval/benchmark_tasks.jsonl` plus a schema and a loader/validator) extracted from `prospective_matrix`: id, audience, issuers, workflow, period slots, source pack id, answerability, expected observations, rubric id. Today the 100 tasks live inside a 613 KB inventory JSON. Add a validator test (counts 100/20/20-per-audience, no duplicate ids, no task counted as ready without a pack). | A |
| 1.2 | Link the two existing packs: set `source_pack_id` for `PROPOSED-GOLD-02` and `PROPOSED-HPE-02` and record that each is a bounded slice of the parent task. | A |
| 1.3 | Source packs for the other 18 issuers (eight quarterly and three annual slots, hashes, literal anchors, calculation trees), using retained local evidence first. Gold and HPE packs are the template. | A for packs from cached bytes; R for current index status; $ for any ingestion |
| 1.4 | Answerability adjudication per task (answerable, partial, unanswerable) once packs freeze; list the 6 missing quarterly and 3 missing annual slots (XOM) as explicit unavailable cases. | A after 1.3 |
| 1.5 | A per-task rubric and expected-observation table for the remaining 98 tasks (2 exist as prose). Include the critical gates (identity, period, unit, source location, arithmetic). | A drafts, H reviews |
| 1.6 | Resolve the issuer-identity gate: XOM predecessor/successor, GOLD former A-Mark, symbol continuity, 9 proxy-only dependencies, Ford latest-quarter builder gap. Record decisions; where ambiguous, conservative reading and an entry in `docs/handoffs/PENDING-APPROVALS.md`. | A plus user decision |
| 1.7 | Audience-specific unanswerable, conflict and definition-difference tasks (PRODUCT-GOAL requires them); decide whether the existing 30 unanswerable rows are re-used as a shared family or re-written per audience. Decide the policy for existing 165 golden rows (regression family only, per BASELINE-INVENTORY). | user decision, then A |
| 1.8 | Independent blinded grading protocol, rater roster and conflict rules, and a results schema (correct, useful, false refusal, partial support, per audience). | A protocol; H graders |
| 1.9 | Refresh the stale ISSUER-COVERAGE counts against the post-2026-09-11 corpus (501 companies, 1.83M chunks), read-only, as a new dated observation rather than an edit of the frozen snapshot. | R |
| 1.10 | Housekeeping: update stale `run_experiments.py` docstring (25 analysis cases, actual 31); decide where timestamped benchmark artifacts will be preserved (they are git-ignored and absent from worktrees). | A |

### Clause 2. "Client journeys ... written down"

| # | What must still be written | Who |
|---|---|---|
| 2.1 | One journey document per audience (start state, numbered steps, screens and sources touched, deliverable, success and failure criteria, desktop and 390px variants). Priority: hedge-fund analyst-to-reviewer, advisor client-brief, asset-manager committee preparation (each currently one sentence). | A drafts, user confirms |
| 2.2 | First journeys for the four audiences with none: family office, independent analyst or research firm, corporate finance/strategy/IR, financially curious user. Or a recorded decision that they share the individual or institutional journey. | user decision, then A |
| 2.3 | A mapping table: journey step to capability-matrix row to e2e spec to benchmark task id. Today none of the 143 e2e declarations is mapped to an audience or task. | A |
| 2.4 | Mark each journey step planned, implemented, verified or deployed. Reviewer handoff, approval trail, shared accounts and closed-app monitoring are planned (goal items 9, 10, 12), so those journeys need an explicit "preparation artifact only" boundary, as the matrix already does. | A |
| 2.5 | Replace the demo-data-only evidence with at least one live-data journey replay per audience (one issuer), when a gated run is authorised. | $ and approval |

### Clause 3. "manual baselines ... written down"

| # | What must still be written | Who |
|---|---|---|
| 3.1 | A manual-baseline protocol: tools allowed (EDGAR filing pages and full-text search, XBRL frames/companyfacts, spreadsheet), start and stop rules, what counts as setup, collection, reading, verification, correction, writing, export and review time, performer experience level, device, number of repeats, how failures and abandonment are logged. | A |
| 3.2 | A recording template (JSON or CSV) that fills `manual_baseline_seconds`, step counts and the matched `product_completion_seconds` for the same frozen task and source pack, plus conditions (build, corpus version, cache, provider access, cost). | A |
| 3.3 | The actual timed manual runs. Minimum useful start: the Gold.com and HPE bounded tasks, by the user or another human, ideally two performers per audience. An agent must not supply or estimate these numbers. | H |
| 3.4 | A product-side instrument that separates total task effort from generation latency (the GOLD task document forbids reporting generation latency as effort). | A design, later build |
| 3.5 | Statement of what is and is not claimed until 3.3 exists: no efficiency claim, per AGENTS.md. | A |

### Clause 4. "Today's verified behaviour cannot silently regress"

| # | What must still be written or built | Who |
|---|---|---|
| 4.1 | **Golden outputs for the Python calculations** (fiscal calendar, periods and TTM, surprise, margins, EV bridge, DSO) as committed JSON plus a pytest that fails on any difference. None exists beyond hand-built unit fixtures. It must capture the repaired TTM window behaviour (`61a0e39`, verified locally, not deployed). | A (this is the phase 0 golden-capture slice) |
| 4.2 | Pin the golden dataset contents, not only counts: record sha256 of each `eval/golden_*.jsonl` in a committed manifest and fail on drift unless the manifest is updated deliberately. `tests/test_eval_datasets.py` pins counts and tags but a row can change silently. | A |
| 4.3 | A committed, offline replay of recorded answers: store a bounded set of recorded pipeline outputs so the pure graders (`rule_grader`, `analysis_grader`, `conversation_grader`, `anchors`) can re-score them in CI without a database or paid model. Today the graders are unit-tested but nothing is scored. | A for the harness; recorded outputs need an authorised run once ($) |
| 4.4 | A benchmark baseline file for today's build (numbers by dataset, corpus version, model configuration, commit) committed outside the git-ignored results folder, and a documented comparison rule. Today's latest pointer is analysis-only 27/31 from 2026-09-03 and unrepresentative. | $ for a full run; A for the format |
| 4.5 | Decide whether CI should call `make check`-equivalent targets for golden-output parity (`FA_CORE=python|rust|shadow` in phase 1) and whether a nightly job should run the quick benchmark on a protected secret. CI currently has no schedule. | user decision |
| 4.6 | Close the `make check` vs CI gap (Makefile omits migrate, OpenAPI drift, Vitest, build, Playwright) or document that CI is authoritative. | A |
| 4.7 | Confirm branch protection and required checks on the remote (not readable from files). | H |
| 4.8 | Record that dated benchmark files exist only on the main checkout or elsewhere and are hash-listed in BASELINE-INVENTORY; copy or hash-pin the originals before any cleanup. | A and H |

### Dependencies and constraints to carry into later phases

- Phase 1 shadow-mode acceptance ("zero mismatches on the benchmark") needs a benchmark that does not require paid calls: clause 4.1 and 4.3 supply it. Without 4.1 the Rust parity tests have no Python reference.
- No production change, deploy, database write or paid API call is implied by anything above. Gated items ($, H) belong in `docs/handoffs/PENDING-APPROVALS.md` when reached.
- Do not report the 165 golden records, 2,900 unit tests or 143 e2e declarations as benchmark success. They are supporting measurements (PRODUCT-GOAL: "test totals ... are supporting measurements rather than proof of research quality").

---

## Appendix A. Playwright specs and scenario titles

Source: `web/e2e/*.spec.ts`, titles extracted by pattern from the files at this commit; nothing was executed.
| Spec file | Test declarations | Scenario titles (as written; template-literal titles show their loop variable) |
|---|---:|---|
| `activity.spec.ts` | 2 | company activity keeps external headlines separate and opens exact filed events<br>calendar downloads contain a real importable event and a display reminder |
| `alerts.spec.ts` | 2 | alerts establish a quiet baseline then save a new exact source without charging a question<br>the company metrics panel preserves accessible sections and source evidence |
| `answer-reuse.spec.ts` | 1 | a completed report copies and saves its sources and survives ${clear} as personal research |
| `ask.spec.ts` | 1 | asks a question and reads the demo answer card |
| `calendar-company-pages.spec.ts` | 1 | calendar company pages retain the exact last-company exhibit and empty scopes never expand earnings |
| `calendar-preparation.spec.ts` | 1 | ${journey} preparation keeps two questions, explicit follow-through and original sources through browser loss |
| `calendar.spec.ts` | 5 | earnings week navigation and economic filters use the demo calendar API<br>a saved event survives reload and a research action scopes the question to its company<br>the calendar stays usable on a phone without overflowing the page<br>source details open with the keyboard on a phone while demo status stays visible<br>published claims remains reachable on a phone and demo values stay unavailable |
| `census-readings.spec.ts` | 1 | housing and durable readings retain distinct units and dated sources on wide and phone screens |
| `company-ingestion.spec.ts` | 1 | lookup, cost review, pinned progress and partial result at ${width}px |
| `comparison-selection.spec.ts` | 1 | chosen Grid companies and statement display survive research navigation without changing the watchlist |
| `cross-company-pins.spec.ts` | 1 | a pin saved under another active company is discoverable and restores its exact sentence without a question |
| `disclosure-navigation.spec.ts` | 1 | historical disclosure values and comparison selections survive exact evidence visits |
| `documents.spec.ts` | 4 | search opens exact filing passages and preserves the source when company context changes<br>financial cells open evidence and export exact values with their source columns<br>the document reader and financial tables fit a phone viewport<br>company notes and an evidence pin survive reload and reopen the saved source |
| `economic-investigations.spec.ts` | 2 | an analyst preserves two PPI vintages and retrieves the exact earlier source after query replacement and phone reload<br>an advisor's saved explanation keeps Michigan's unknown publication and employment's revised job counts in their original source snapshots |
| `economicOriginalSources.spec.ts` | 1 | ${scenario.name} originals survive explicit save and reload with injected archive unavailability at ${scenario.width}px |
| `economicSourceAssets.spec.ts` | 31 | retains exact cross-language originals and reopens all of them after reload with the API unavailable<br>local missing reads never request an API or publisher source<br>repeated observations keep separate identities while exact retries deduplicate their shared bytes<br>two distinct original bodies at one mutable URL reopen their exact earlier and later vintages<br>caller edits after an async save or read begins cannot change the source being verified<br>caller mutation of a returned body or view cannot rewrite the retained original<br>corrupted ${store} remain untouched and cannot trigger an automatic repair fetch<br>missing objects return missing but an existing undefined body remains an integrity error<br>a quota abort leaves no partial set and a retry preserves already saved originals<br>a lost commit acknowledgement stays unconfirmed and an exact retry reuses its saved files<br>a readback failure never reports saved and its exact retry confirms the existing files<br>two tabs can save overlapping sets without losing or replacing any original<br>duplicate decoded API fields fail closed before downloading an original<br>wrong response ownership cannot borrow a valid original from another capture<br>decoded stream limits hold despite a misleading short content-length header<br>invalid UTF-8 metadata is rejected instead of silently replacing original characters<br>a stalled archive fetch times out without leaving partial objects<br>identical repeated references do not consume the distinct-source limit<br>too many distinct sources and oversized sets fail before network or partial writes<br>the local capture ceiling aborts the whole requested set without evicting existing records<br>an unsupported future browser database is preserved and cannot be reset by a read<br>a blocked connection fails explicitly and its late open cannot change the database<br>exports locally read originals into a separate browser context with both FOMC owners and no source API<br>one altered ${change} rejects the entire imported set before any storage write<br>duplicate offline imports add nothing and cannot overwrite a corrupted existing original<br>quota abort preserves prior originals and leaves no partially imported set<br>lost import acknowledgement remains unconfirmed and exact offline retry confirms the existing set<br>input mutation after import starts cannot change any captured body view or owner<br>129 distinct small owners import offline in one transaction while 5001 fail without changing them<br>conflicting shared-body lengths cannot bypass validation through deduplication<br>simultaneous offline imports preserve overlapping source sets without duplicate files |
| `economicSourceInitialJourney.spec.ts` | 1 | ${scenario.name} retains its exact attempt through reload and reviewed recovery |
| `economicSourceRecovery.spec.ts` | 4 | a downloaded selected backup restores exact originals in another browser and survives reload at 360px<br>an interrupted metadata write resumes its exact saved selection after reload without a recovery file<br>an altered original is rejected before preview or either storage write<br>two generated vintages of one URL remain distinct originals after portable restore and reload |
| `economicSourceRestoreReceipts.spec.ts` | 16 | reopens exact pending and complete research receipts with three direct/calendar originals<br>retries complete and old pending inputs without regressing the acknowledgement<br>cannot insert completion or upgrade pending intent through the save API<br>rejects different valid content under the same attempt id without overwriting either pending or complete intent<br>listing discovers headers without reading or decoding private metadata Blobs<br>rejects altered stored ${target} while keeping its bytes available for recovery<br>a quota abort keeps existing receipts and the exact failed intent can retry<br>a lost write acknowledgement remains unconfirmed and retries the same one durable intent<br>a lost completion acknowledgement preserves its first completion clock on retry<br>a failed exact readback stays unconfirmed until retry confirms the already saved intent<br>copies the supplied intent before a caller edits it during asynchronous saving<br>concurrent tabs cannot overwrite one attempt with competing private research<br>a verified 256-receipt database rejects the next intent without eviction<br>reports an explicit ${failure} open without claiming persistence<br>an unreadable metadata Blob times out without losing the pending receipt<br>completion requires an existing pending intent and never creates a substitute |
| `economicSourceSaveJournal.spec.ts` | 15 | reopens a complete immutable proposal before files or metadata exist, then retains completion<br>retains the same attempt after the initiating page closes before asset copying<br>keeps the first completion clock through complete and pending retries<br>rejects a different valid proposal under the same operation without overwriting<br>lists verified headers without decoding private proposal blobs<br>rejects changed stored ${field} and preserves recovery bytes<br>aborts a quota failure without losing earlier intent and retries the same operation<br>retries a committed write whose completion acknowledgement is lost<br>rejects blocked opens and bounds an open that never acknowledges<br>serializes competing connections without replacing the first immutable intent<br>copies input before storage and hashing can yield<br>cannot insert or upgrade completion through the pending-save API<br>enforces the journal count ceiling without deleting unknown existing rows<br>rejects an oversized proposal Blob before trying to decode it<br>keeps a committed intent after readback fails and permits exact retry |
| `evidence.spec.ts` | 1 | a citation chip opens the evidence pane and ] steps to the next citation |
| `filing-scope.spec.ts` | 1 | an older filing brief keeps its exact source after the console company changes |
| `financial-completion.spec.ts` | 4 | demo balance and cash-flow statements show quarterly, annual and trailing source cells<br>a summarized holder opens and focuses its exact printed source row<br>the Financials ${statement.button.toLowerCase()} report action returns its own statement report<br>the ${blueprint.name} blueprint returns its promised report with source evidence |
| `investigation-recovery.spec.ts` | 2 | a selected research-only backup survives browser loss with embedded source snapshots, old exact export and explicit continuation<br>a genuine single-update Markdown export stays incomplete until its original parent is separately recovered |
| `investigations.spec.ts` | 3 | two investigations per company retain and find the exact earlier update after source deletion, reload and phone export<br>a changed saved record remains readable and exports its unavailable save status without replacing the retained update<br>search inspects and exports the exact original draft before explicitly continuing an editor copy with later changes |
| `keyboard-accessibility.spec.ts` | 5 | keyboard tab navigation changes selection and focus in displayed order<br>settings traps focus, suppresses background shortcuts and restores its opener<br>Follow system reacts to OS appearance changes while an explicit theme stays fixed<br>fullscreen chart uses the shared modal trap and keeps its own chart keys<br>phone settings keeps focus inside and restores mobile pane controls on close |
| `keys.spec.ts` | 1 | a malformed key is rejected and never reaches localStorage |
| `market-context.spec.ts` | 1 | quote details preserve the demo snapshot and its twenty-session volume calculation |
| `metric-watchlist.spec.ts` | 1 | all watched companies contribute once to sourced medians with explicit pending coverage and retry |
| `michigan-readings.spec.ts` | 1 | sentiment index levels and publication precision remain clear on wide and phone screens |
| `microsoft-disclosures.spec.ts` | 1 | Microsoft quarter and annual metrics preserve context through history, source visits, saving and phone exports |
| `mobile-header.spec.ts` | 1 | the ${width}px header keeps search and all phone actions reachable |
| `mobile.spec.ts` | 2 | the bottom pane bar switches between navigator, workbench and evidence<br>phone evidence Hide and the header toggle return to the selected workbench |
| `narrative-disclosures.spec.ts` | 1 | filing-text metrics keep explicit bases, exact sources and historical selection on wide and phone views |
| `ppi-readings.spec.ts` | 1 | producer-price baskets and monthly versus annual changes stay distinct on wide and phone screens |
| `reader-placement.spec.ts` | 2 | the exact filing moves beside search and back without replacing the source or search<br>a phone can switch the same reader between its side pane and workbench |
| `refusal.spec.ts` | 1 | an advice question is declined and the counter follows the contract |
| `report.spec.ts` | 1 | a statement analysis shows the headline table, a derived tag and charts |
| `research-interactions.spec.ts` | 1 | literal source selection survives saved research and placement while a wording question keeps both exact filings |
| `research-reading-view.spec.ts` | 1 | verified file originals remain exact in the ${width}px ${colorScheme} reading view |
| `research-workspaces.spec.ts` | 6 | command navigation and the mixed calendar preview open the intended view without charging<br>printing includes source references and allows the complete conversation to flow across pages<br>watchlist Add and keyboard help are reachable from visible controls<br>risk changes preserve the exact prior filing when opening its source<br>the chart supports inspection, comparison and fullscreen without attaching real filings to demo prices<br>grid values open company-specific evidence and the new workspaces fit a phone |
| `search-scope.spec.ts` | 1 | changing the selected company or watchlist membership restarts search at page one with the submitted filters |
| `source-history.spec.ts` | 7 | reader comparison follows the selected annual filing and refuses a newer pair for the oldest source<br>trailing statement amounts open their full source formula without using a question<br>historical disclosure cells reopen the selected filing version and exact source<br>published economic readings remain reachable when the schedule source fails<br>reported source history opens independently of a failed date schedule<br>financial research links reach historical disclosures and export the selected table<br>filing tables compare exact source versions from the Financials workspace |
| `symbol-search.spec.ts` | 2 | the / hotkey focuses the symbol search and the keyboard picks a company<br>keyboard ${activation} adds a watched company without changing company context |
| `workspace-completion.spec.ts` | 3 | insider chart events open exact transaction dates and complete filed details<br>calendar risk-heading context reopens its exact prior annual filing<br>demo reset requires a reviewed confirmation and preserves personal notes |

Total: 143 `test(...)` declarations in 45 spec files (`helpers.ts` is a helper, not a spec). A declaration inside a `for` loop runs once per loop value, so executed scenarios can exceed declarations. Earlier suites recorded 109 (checkpoint 33) and 143 (stage 34 report, in `/tmp`, not retained here) executed browser scenarios; no Playwright run was made for this inventory.
