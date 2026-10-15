# Phase 10 plan: evaluation, pricing and launch

Written 2026-10-15 (Session 4, phase 10 preparation). Status words follow AGENTS.md: **planned**, **implemented**, **verified**, **deployed**. Nothing in this folder is an acceptance result. No benchmark has been graded, no client session has run, no manual baseline has been timed and no competitor has been evaluated.

## 1. Client outcome

A client (independent investor, hedge-fund or asset-manager analyst, research team, family office, corporate research or IR team, financial advisor) can rely on Filings Analyst for filing-based research because:

1. its answers on a predeclared, representative task set are independently judged correct and useful (goal item 13);
2. people like them complete their journeys without developer help (item 13, usability);
3. the same research takes them measurably less effort than doing it by hand, with all costs counted (item 14);
4. any comparison with AlphaSense or other tools is dated, fair and reports where alternatives win (item 15).

## 2. Exit requirements mapped to goal items

| Phase 10 exit evidence | Goal item and acceptance number | Internal (no spend, no people) | External (needs a person, spend or an account) |
|---|---|---|---|
| Representative benchmark passed | **13**: ≥100 tasks, ≥20 issuers, ≥20 distinct tasks per individual / institutional / advisor group; fiscal irregularities, industry and definition differences, conflicts, genuinely unanswerable questions; sources, grading and exclusions set **before** evaluation; **≥90% of predefined answerable tasks independently judged both correct and useful, overall and in every audience group; all mandatory correctness cases pass** | Task set frozen ([BENCHMARK-TASKS-v1](BENCHMARK-TASKS-v1.md)); grading protocol written ([GRADING-PROTOCOL](GRADING-PROTOCOL.md)); no-spend checks run ([runs/2026-10-15](runs/2026-10-15/README.md)) | E1 answer key by an independent verifier; E2 paid product run; E3 independent graders; E8 ingestion retry (G4) for 11 blocked tasks |
| Real-client usability sessions | **13**: representative clients complete supported journeys **without developer assistance**; material obstacles resolved; hedge-fund, asset-manager, family-office, corporate-research and independent-investor needs in task and participant selection | Protocol, script, tasks and consent text ([USABILITY-PROTOCOL](USABILITY-PROTOCOL.md)) | E4 recruit and run participants |
| Measured reduction in research effort and cost | **14**: documented manual baseline; same tasks timed incl. collection, verification, correction, deliverable assembly; **≥50% reduction in median completion time without reduced correctness**; audience results, conditions, variability, failures; setup, learning, source access, subscriptions, generation, review, maintenance costs accounted separately; automated test duration is not client effort | Measurement sheet ([EFFORT-AND-COST-SHEET](EFFORT-AND-COST-SHEET.md), extends [the manual-baseline protocol v1](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md)); cost model ([COST-MODEL](COST-MODEL.md)) | E5 timed manual baselines and matched product runs by people; E2 spend for product runs |
| Dated competitive evaluation before any superiority claim | **15**: dated comparisons with AlphaSense and relevant alternatives; shared-source vs broader experience; versions, access tiers, source dates, task definitions, grading, operator preparation, costs, failures, audience results; independent assessment where practical; report where an advantage was shown **and** where alternatives did better; a selected win is not general superiority | Protocol ([COMPETITIVE-EVALUATION-PROTOCOL](COMPETITIVE-EVALUATION-PROTOCOL.md)) | E6 competitor access and an operator; E3 graders |
| Pricing | No goal acceptance number; phase row "pricing" | Cost inputs and per-task model with unknowns ([COST-MODEL](COST-MODEL.md)) | E7 pricing decision by the user |
| Launch | Items 13–15 plus the accepted product scope and its reliability, confidentiality, usefulness and efficiency gates | Readiness list ([LAUNCH-READINESS](LAUNCH-READINESS.md)) | Gates G2–G10, Q1–Q14 and human items in [PENDING-APPROVALS](../handoffs/PENDING-APPROVALS.md) |

## 3. Order of work

1. **Now (done in this preparation, verified locally):** graded task set v1 frozen with a SHA-256 manifest; protocols written; no-spend checks run and recorded.
2. **Next, at no spend but needing a person:** E1 (answer key). Grading cannot start before it, because sources, answers and exclusions must be fixed before evaluation.
3. **Then spend:** E8 (G4 ingestion, unblocks 11 tasks) and E2 (product run). E2 can start on the 82 answerable tasks before G4; the 11 blocked tasks are then reported as excluded-by-coverage, not as passes.
4. **Then people:** E3 grading, E5 manual baselines (Gold and HPE pair first, as the protocol already plans), E4 usability sessions.
5. **Last:** E6 competitive evaluation, only after items 13 and 14 have results, so the comparison uses a known product state.

## 4. External requests, ready to paste into PENDING-APPROVALS

Numbering is left to the main loop (G1–G10 are taken). Each request is a separate yes.

### E1. Independent answer key for graded-tasks-v1 (goal item 13)

- **Who/what.** One finance-literate verifier who is not the developer, the agent or a grader of the same tasks. Ideally a second verifier for the 61 mandatory-correctness tasks.
- **How many.** 108 tasks: fill `expected_answer` for 82 answerable tasks; confirm or overturn the expected behaviour of 11 unanswerable and expected-unanswerable tasks; decide answerability for 4 unadjudicated tasks; confirm the 11 source-blocked tasks' boundaries. Output: `eval/benchmark/answer-key-v1.jsonl` plus its SHA-256, written before any product run is graded.
- **Cost.** Person time (not estimated here; record it). No model spend: the verifier works from EDGAR filings, which are free.
- **Gate.** Contacting or engaging a person (standing gate). The user may act as verifier only for tasks where they will not also grade.

### E2. Paid product run of graded-tasks-v1 (goal item 13)

- **Who/what.** Run each task through the local API on the local corpus with the configured model keys, record the answer, citations, cost and timings per task (no production changes).
- **How many.** 108 tasks. Single-question tasks: one question. Deliverable and peer tasks: estimate 2–4 questions each.
- **Cost.** Estimate **$11–$115** from the measured per-question costs in [COST-MODEL §2](COST-MODEL.md) (108 to about 250 questions at $0.0065–$0.26 per question measured; small samples). Use the existing per-question spend limits; stop at a cap the user sets (proposed $60 for the first pass).
- **Gate.** New paid spend (model calls).

### E3. Independent graders (goal items 13 and 15)

- **Who/what.** At least two graders per task, blind to which system produced an answer, independent of the developer, verifier and run operator. At least one grader per audience group with that audience's background (for example a former buy-side analyst for institutional tasks, a licensed or former advisor for advisor tasks).
- **How many.** 108 tasks × 2 graders for the product run, plus the same tasks for any competitor arm in E6. Adjudicator for disagreements.
- **Cost.** Grader fees unknown; to be quoted. No model spend.
- **Gate.** Contacting and engaging people.

### E4. Real-client usability sessions (goal item 13)

- **Who/what.** Representative participants for seven profiles: hedge fund, asset manager, family office, corporate research/IR, research team, financial advisor, independent investor ([USABILITY-PROTOCOL §2](USABILITY-PROTOCOL.md)).
- **How many.** Proposed minimum 2 per profile (14 sessions), up to 5 per profile if the first round finds material obstacles. 60–90 minutes each.
- **Cost.** Participant incentives unknown (user decides). Model spend for their questions: estimate under $5 per session at measured per-question costs (cap per session).
- **Gate.** Contacting people; creating participant accounts on a deployed instance (G8 needed for server-side accounts); paid spend.

### E5. Timed manual baselines and matched product runs (goal item 14)

- **Who/what.** Performers and a timekeeper following [MANUAL-BASELINE-PROTOCOL-v1](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md) (two-performer crossover), recorded in `eval/manual_baseline_template.csv` and the paired sheet in [EFFORT-AND-COST-SHEET](EFFORT-AND-COST-SHEET.md). An agent must not supply these numbers.
- **How many.** First the Gold.com and HPE bounded pair (already planned; HPE waits for G4). Then a stratified sample of graded tasks: proposed 10 per audience group (30 pairs) chosen before timing.
- **Cost.** Performer and timekeeper time (record it); product-run spend inside E2's cap.
- **Gate.** Contacting people; Q3 answers (time cap, filing discovery, generation waits).

### E6. Competitive evaluation access (goal item 15)

- **Who/what.** A dated AlphaSense access tier (trial or paid) and, if chosen, relevant alternatives; an operator who is trained on each product to a stated level; confirmation that each product's terms permit evaluation and reporting.
- **How many.** The shared-source subset and full-experience subset defined in [COMPETITIVE-EVALUATION-PROTOCOL §3](COMPETITIVE-EVALUATION-PROTOCOL.md).
- **Cost.** Unknown until quoted. The 2026-09-03 business assessment reported public figures (see [COST-MODEL §5](COST-MODEL.md)); re-check every price on the vendor's page on the day of purchase.
- **Gate.** New paid spend, creating real accounts, and contacting vendors.

### E7. Pricing decision

- **Who/what.** The user chooses list prices and tiers. This preparation makes no new price claim; the only dated price proposal is the 2026-09-03 assessment ([COST-MODEL §5](COST-MODEL.md)).
- **Gate.** User decision.

### E8. Ingestion retry for blocked sources (existing gate G4)

- 11 graded tasks are `blocked_source_not_indexed`: GT1-011 (LULU 10-K), GT1-018, GT1-053 and GT1-093 (JPM), GT1-042 (HPE), GT1-047 (FITB), GT1-050 (NEE), GT1-065 (FERG), GT1-070 (HD and LOW), GT1-076 (GE) and GT1-079 (JNJ). GPN and KMB filing text also failed ingestion; their tasks (GT1-035, GT1-036) are graded on XBRL facts only. G4 already requests the retry (about $3 of embeddings). Until then the blocked tasks are reported as excluded by coverage.

## 5. What this preparation does not claim

- No task has an expected answer; the set is not gradable until E1.
- The no-spend checks are regression and integrity checks, not benchmark results.
- No efficiency ratio, usability finding or competitive result exists.
- The measured per-question costs are small samples from the local copy of the query log; they are inputs, not a cost guarantee.
