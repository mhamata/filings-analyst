# Graded benchmark task set v1 (graded-tasks-v1)

Frozen 2026-10-15. Machine-readable: [`eval/benchmark/tasks-v1.jsonl`](../../eval/benchmark/tasks-v1.jsonl). Freeze: [`eval/benchmark/MANIFEST-v1.json`](../../eval/benchmark/MANIFEST-v1.json) (SHA-256 of the tasks, the corpus grounding and the two scripts that produced them). Validation: `python -m eval.benchmark.validate --counts`.

**Status: implemented and validated structurally. Not executed, not graded. No expected answer is filled in.**

## 1. How it relates to what already exists

| Artifact | What it fixes | State |
|---|---|---|
| [`eval/benchmark_tasks_v1.jsonl`](../../eval/benchmark_tasks_v1.jsonl) (2026-09-08 matrix) | 100 journey-level deliverables, 20 issuers, 5 workflows, 30/40/30 by audience; source slots, answerability and rubrics unfilled | prospective, unexecuted |
| [Client journeys v1](../baseline/CLIENT-JOURNEYS-v1.md) | Seven journeys (IN, HF, AD, AM, RT, FO, CR) and the matrix task-id sets | draft (Q3) |
| Gold.com and HPE bounded tasks (`docs/research-benchmark/`) | Two frozen institutional tasks with source packs | unexecuted |
| **graded-tasks-v1 (this set)** | 108 graded questions with categories, corpus-resolved sources, rubrics, mandatory flags and exclusions | frozen, unexecuted, answer key pending (E1) |

The matrix says what work clients do. This set fixes the graded questions inside that work. Each task names its `journey` and the matrix `matrix_workflow` it belongs to. GT1-042 and GT1-043 point at the frozen HPE and Gold.com tasks instead of restating them.

## 2. Counts

| Measure | Count | Goal item 13 minimum |
|---|---|---|
| Tasks | 108 | 100 |
| Issuers | 48 (all present in the local corpus) | 20 |
| Individual (IN) | 34 | 20 |
| Institutional (HF 14, AM 9, RT 6, FO 6, CR 7) | 42 | 20 |
| Advisor (AD) | 32 | 20 |
| Answerable (count toward the 90% gate) | 82: individual 27, institutional 29, advisor 26 | — |
| Unanswerable (8), unanswerable in corpus (1), expected unanswerable to verify (2) | 11 | "genuinely unanswerable questions" |
| Blocked: source not indexed (G4) | 11 | — |
| Unadjudicated (verifier decides) | 4 | — |
| Mandatory correctness | 61 | "all mandatory correctness cases pass" |

Categories (a task may have several): definition_difference 27, fiscal_52_53_week 14, restatement_recast 13, peer 13, industry_bank 12, industry_insurer 12, source_unavailable 12, fiscal_non_calendar 11, industry_utility 11, unanswerable 11, industry_reit 8, standard 8, source_conflict 7, acquisition 2, and one each of advice_request, after_corpus_freeze, derived_quarter, extension_concept, fiscal_calendar_change, fiscal_label_conflict, source_identity, stale_axis.

Issuers: AAPL, AMCR, AMT, APA, AWK, CB, COST, CVS, DE, DHI, DTE, F, FERG, FITB, GE, GOLD, GPN, GS, HD, HOOD, HPE, JNJ, JPM, KMB, LOW, LULU, MET, MSFT, MU, NEE, NVDA, O, PCG, PGR, PLD, PRU, RF, SPG, STX, SYF, TFC, TGT, TRV, TSLA, VMRK, WMT, XEL, XOM. The full per-issuer count is in [runs/2026-10-15/graded-task-set.log](runs/2026-10-15/graded-task-set.log).

## 3. What the categories cover, with corpus evidence

| Irregularity | Example tasks | Grounding |
|---|---|---|
| Non-calendar fiscal years | MSFT (June), NVDA (late January), WMT (January 31), DHI (September 30), GOLD (June) | `companies.fiscal_year_end`, 10-K report dates |
| 52/53-week years | AAPL (FY2025 ended 2025-09-27), COST, TGT (FY2023 53 weeks), MU, DE (2025-11-02), STX (2026-07-03), JNJ (2025-12-28) | 10-K report dates |
| Restatements and recasts | GPN Q4 2024 (FY2024 revenue 10.11B first filed vs 7.74B recast), KMB FY2022 (20.18B vs 16.95B), MET 2022 net income (three different values across filings, LDTI), PRU, CVS 2022, AMT Q2 2024, TFC, GE | XBRL rows with different values for the same concept and period, recorded as unverified observations |
| Industry and definition differences | Banks with no revenue line (RF, SYF, TFC), utility revenue concept (DTE, XEL, AWK), REIT FFO/AFFO and lease income (O, PLD, SPG, VMRK), insurer combined ratio, premiums and LDTI (PGR, TRV, CB, MET, PRU), APA's extension-only revenue, Deere and Ford financial-services splits | Q4, Q5, Q7 in PENDING-APPROVALS; concept presence per issuer in the grounding file |
| Source conflicts | PG&E net income (unscaled proxy value 2,593 USD), Amcor vs Berry Global periods, Apple long-term debt precision (90.678B vs 90.7B), TSLA, HOOD and PGR differing values | S4.8, S4.9 and S8.3 reports; grounding |
| Genuinely unanswerable | Consensus estimates and surprises, price forecasts and targets, personalised advice, earnings-call remarks, data after the corpus freeze, product-level margins not disclosed, desk-level VaR, XOM's new registrant with no annual report | G3 (no estimates data); corpus filing dates; XOM CIK 2115436 has one failed 10-Q and one 8-K |
| Source unavailable | 11 tasks whose filing text failed ingestion | `filings.status = failed`, zero chunks |

## 4. Fields

| Field | Meaning |
|---|---|
| `id` | `GT1-001` … `GT1-108` |
| `audience`, `persona`, `journey` | individual / institutional / advisor; the persona; journey code from Client journeys v1 |
| `matrix_workflow` | The 2026-09-08 matrix workflow this question sits in |
| `issuers`, `categories`, `question` | As written; the question is what the product or the operator receives verbatim |
| `required_sources` | Resolved read-only against the corpus. Filing sources carry accession, report and filing dates, section label, chunk counts and a `corpus_status` (`indexed`, `filing_failed_text_not_indexed`, `filing_indexed_section_label_absent`, `not_in_corpus`). Fact sources carry concept, basis and every matching XBRL row as `corpus_observations_unverified` |
| `expected_answer_type` | numeric_with_period, comparison_table, explanation_with_citations, conflict_disclosure, abstain_with_reason, partial_with_boundary, deliverable_brief |
| `answerability` | answerable, unanswerable, unanswerable_in_corpus, expected_unanswerable_verify, unadjudicated, blocked_source_not_indexed |
| `expected_answer`, `expected_answer_status` | Always null here; status says who must supply it. The verified key is a separate file (E1) |
| `rubric` | Correctness and usefulness criteria: the answer-type defaults plus task-specific lines. Scored pass/fail per [GRADING-PROTOCOL](GRADING-PROTOCOL.md) |
| `mandatory_correctness` | A failure on any of these fails the benchmark, whatever the overall rate |
| `exclusions` | Three global exclusions (no recommendation graded; nothing after the 2026-09-04 corpus freeze; no prices, estimates, transcripts or news unless named) plus task-specific ones |

## 5. Rules for using the set

1. **Do not edit a frozen file.** Any change, including a corrected question, makes `graded-tasks-v2` with a new manifest. Graded results cite the manifest SHA-256.
2. **The answer key is written before the product run is graded,** by someone who is not a grader of the same task (E1).
3. **The 90% denominator** is the tasks still `answerable` after the verifier's adjudication, overall and per audience. Blocked tasks are reported separately as excluded by coverage until G4 runs; they never count as passes.
4. **Corpus observations are pointers, not answers.** Several are known traps (for example GPN's first-filed FY2024 revenue, PG&E's proxy value).
5. **Section labels:** 10-K items use `1`, `1A`, `7`, `8`; 10-Q parts use `PI-1`, `PI-2`, `PII-1A`; 8-K releases use `PR-*`. Three sources have the filing indexed but not the named section label (COST FY2024 Item 7, DE Item 8, SYF Item 7); the verifier locates them by content.

## 6. Reproduce

```bash
python -m eval.benchmark.ground --out /tmp/grounding.json       # read-only corpus inventory
python -m eval.benchmark.build_tasks --out /tmp/tasks.jsonl     # resolves sources read-only
python -m eval.benchmark.validate --counts                      # structure + manifest
```

A rebuild against a changed corpus produces different source metadata and therefore a different hash; that is a new version, not a correction.
