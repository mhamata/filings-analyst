# Research benchmark baseline — September 8, 2026

**The current golden datasets contain 165 records across 12 declared ticker labels, not an established 100-task/20-issuer client benchmark.** This inventory reads retained files only. No database, source refresh, provider/model call, ingestion, benchmark execution or existing-file rewrite occurred. The [machine-readable inventory](BASELINE-INVENTORY-2026-09-08.json) contains complete SHA-256 hashes, case IDs, periods, issuer intersections, 41 result-artifact inventories, source records and 100 prospective task entries. Counts of tickers do not independently establish historical legal-issuer/CIK identity.

## Current datasets

| Dataset | Records | Issuers | Evidence expectation |
|---|---:|---:|---|
| [golden_numeric.jsonl](../../eval/golden_numeric.jsonl) | 68 | 6 | Value, metric, native unit, ticker, accession, period end; 9 derived flags |
| [golden_narrative.jsonl](../../eval/golden_narrative.jsonl) | 30 | 8 | Reference answer and literal anchor scoped to ticker, form, section and accession |
| [golden_unanswerable.jsonl](../../eval/golden_unanswerable.jsonl) | 30 | 7 | Predefined refusal/abstention/grounded-answer behavior and reason |
| [golden_analysis.jsonl](../../eval/golden_analysis.jsonl) | 31 | 12 | Statement families/headings, deterministic binding/recomputation and readability heuristics |
| [golden_conversations.jsonl](../../eval/golden_conversations.jsonl) | 6 | 6 | 18 turns: expected type/frame, focus, compactness, novelty and answered state |

The union is **AAPL, AMZN, F, GOLD, GOOGL, GS, HOOD, META, MSFT, MU, NVDA, TSLA**. Numeric issuers are AAPL/GOOGL/META/MSFT/NVDA/TSLA; narrative adds AMZN/MU; analysis adds F/GOLD/GS/HOOD. Conversations and unanswerable cases add no issuer. Four unanswerable records name no issuer; two name multiple issuers. All pairwise intersections are in JSON. There are 177 question/turn instances but 173 distinct normalized questions: four conversation prompts repeat analysis prompts. None of the 165 records has an audience label.

Numeric records provide 28 accessions and period ends from 2020-12-26 through 2026-07-26. Distinct ends per issuer are AAPL 8, MSFT 5, NVDA 6, GOOGL 3, META 6 and TSLA 7. These mix metrics and sparse years; they do **not** establish eight comparable observed quarters. Explicit duration starts, fiscal labels, complete calculation dependencies and annual-period populations are absent. Narrative anchors cover ten accessions: 24 cases request 10-Q, three 10-K and three 8-K. Other golden families have no structured period field; “latest” and periods mentioned in question text are not independently pinned observations.

## Recorded results and grading limits

The inventory includes 27 versioned benchmark artifacts; five contain no result rows. The [latest pointer](../../eval/results/benchmark-latest.json) selects September 3’s **analysis-only 27/31** result, despite `run_mode: full` and metadata listing all five datasets. September 2’s final orchestration artifact records numeric/source 68/68, unanswerable 29/30, narrative cited-anchor 13/30 and false abstention 4/30. September 3’s final conversation artifact records 5/6. These are different historical builds/corpora, not one current acceptance score. Only the legacy `benchmark.json` is tracked among the 41 retained result files; preserve the other originals before relying on portable historical comparisons.

The auxiliary routing file has 30 cached analyses. Calibration has 30 answer/context pairs for 18 golden IDs; [human_grades.jsonl](../../eval/human_grades.jsonl) contains five paired grades, leaving 25 ungraded. Reviewer identity/independence, audience and task usefulness/time are absent. All 24 narrative calibration reference strings differ from current golden references; the old pairs must retain their original meaning. No complete current calibration is established. Model-judged web cards and sentence-level rule audits are separate populations.

Binding, source checks and prose heuristics remain useful gates, but they do not establish independent client usefulness, complete contradiction discovery, representative usability, total task cost, a manual time baseline or competitive superiority. No audience-level 90% correctness/usefulness or 50% efficiency result follows from these artifacts.

## Dated source coverage

The [September 7 manifest](../INGESTION-RECOVERY-latest-2026-09-07.json) records 339 failed latest registered reports across 172 tickers, none overlapping the golden union. It explicitly denies execution authorization. The [later LULU result](../INGESTION-RECOVERY-result-LULU-retry-2026-09-07.json) establishes one recovered quarterly accession and 178 passages. The remaining 338 original rows are **unrechecked here**, not a current backlog census; LULU annual/history completeness remains unestablished.

Retained local source selections add useful preparation evidence: MSFT lists eight 10-Q, three 10-K and six 8-K identities; HOOD lists nine quarterly sources. Eighteen reported-earnings records cover five tickers; seven economic releases cover six publisher families, which are not additional company issuers. These bounded selections do not certify complete observations or client-task acceptance. JSON records exact paths, hashes, periods and limitations.

## Prospective 100-task matrix

Retain the 12 declared tickers and nominate **LULU, HPE, LOW, HD, JNJ, JPM, XOM and DHI** from the dated source inventory. Their recorded caches, fiscal dates, different business models and mixed indexing outcomes motivate investigation; they do not establish readiness. Resolve legal issuer identities first.

Each of 20 candidates receives five distinct tasks: company brief, eight-quarter/three-annual analysis, advisor earnings explanation, peer/thesis review, and calendar preparation/publication/recovery. The JSON assigns **30 individual, 40 institutional and 30 advisor** tasks, including both calendars and explicit partial-support cases. Existing tests receive no retrospective audience labels.

**Next action:** freeze source packs with eight exact observed-quarter slots and three annual slots per issuer where applicable, then adjudicate answerability and independently review the 100 tasks/rubric before execution. Missing slots stay visible. Measure correctness/usefulness and false refusals by audience, plus matched manual collection, verification, correction and delivery effort. Preserve the full prototype, source, continuity, collaboration and monitoring goals. New spending, source rights, participant communication, competitor access and deployment require their own authorized scope; old ingestion manifests authorize none of them.
