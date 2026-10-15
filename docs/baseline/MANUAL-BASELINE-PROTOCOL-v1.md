# Manual baseline protocol v1

Written 2026-10-15 (UTC) by a Session 1 worker on branch `build/session-1`. This is a protocol and nothing else.

**What exists today: no manual baseline.** No timed run, step count or performer record exists anywhere in the repository. Every `manual_baseline_seconds` and `product_completion_seconds` in `prospective_matrix.tasks` is `null` (inventory `docs/baseline/phase0-eval-inventory.md`, section 3). No efficiency claim can be made today.

This document serves:
- inventory clauses 3.1 (protocol), 3.2 (recording template) and 3.5 (what may be claimed);
- goal-progress item 14 (planned), whose next action is "Define paired manual/product tasks and a measurement sheet for collection, verification, correction, report assembly and total costs".

The recording template is `eval/manual_baseline_template.csv`; its columns are defined in Appendix A.

**Client outcome.** The effort baseline that later efficiency claims depend on has a fixed protocol before anyone measures it. Later results can then be compared without changing the rules after the numbers are seen.

**Who does what.** An agent may prepare materials, freeze hashes and check records for completeness. An agent must not perform a run, time a run, or estimate or fill any measured value (inventory clause 3.3). Every number in a baseline record must come from a human run under this protocol.

## 1. What is measured

**The question.** Take one frozen task, one frozen source pack and one acceptance standard. How much human effort does a qualified performer spend to reach a graded deliverable in each of two conditions?
- (a) **Manual:** by hand, with public SEC tools and a spreadsheet.
- (b) **Product:** with Filings Analyst.

**What "effort" covers.** Effort is active elapsed time, split into the phases in section 10, together with step counts and a graded outcome. Correctness is graded independently.

**Speed never outranks correctness.** A fast run that fails a critical gate is a failure, not a faster result. Verification and correction time are part of effort (BUILD-MANDATE line 75: "without reducing correctness. Include verification and correction effort").

## 2. The first measured pair: Gold.com and HPE bounded tasks

| | BS-GOLD | BS-HPE |
|---|---|---|
| Parent benchmark task | `PROPOSED-GOLD-02` (institutional, historical_analysis) | `PROPOSED-HPE-02` (institutional, historical_analysis) |
| Task and rubric | `docs/research-benchmark/GOLD-CLIENT-TASK-2026-09-08.md` | `docs/research-benchmark/HPE-CLIENT-TASK-2026-09-08.md` |
| Frozen source pack | `GOLD-SOURCE-PACK-2026-09-08.json` | `HPE-SOURCE-PACK-2026-09-08.json` |
| Sources in the bounded slice | Q3 `0001193125-26-215252`, Q2 `0001193125-26-041321`, FY2025 annual `0001193125-25-200462` (filed as A-Mark Precious Metals, Inc.) | Q3 `0001645590-26-000080`, annual `0001645590-25-000130`, Q2 `0001645590-26-000055` |
| Issuer identity | Gold.com, CIK 1591588 | HPE, CIK 1645590 |
| Manual run readiness | Ready once performers, the time cap and the task card are confirmed | Same |
| Product run readiness | The task document lists the three sources as existing indexed or cached originals. A model-backed run needs approved model access and budget. | **Blocked.** The product has zero indexed documents or passages for these sources (capability matrix, "Next independent client task"). The recovery preview is `execution_authorized:false`. |

Both bounded tasks are institutional. This first pair therefore says nothing about advisor or individual effort. Those audiences need their own bounded tasks with frozen source packs first (inventory clause 1.3).

### 2.1 Design: two-performer crossover

A performer who has done a task once cannot do it again under the other condition without carrying over what they learned. So each performer does one task by hand and the other task with the product:

| Performer | First run | Second run |
|---|---|---|
| P-A | BS-GOLD, manual | BS-HPE, product |
| P-B | BS-HPE, manual | BS-GOLD, product |
| P-C (if available) | BS-GOLD, product | BS-HPE, manual |
| P-D (if available) | BS-HPE, product | BS-GOLD, manual |

The coordinator draws the order of P-A and P-B by coin toss and records it. P-C and P-D balance the order in which the conditions are met.

**Limitations of this design.**
- Gold.com and HPE have not been shown to be equally difficult. Results are reported per task and per condition, never pooled into a single "speed-up".
- With two performers nothing generalizes. The first pair is a protocol shakedown and a pilot measurement.

**If BS-HPE stays blocked.** Its product runs wait, and the records say "blocked". BS-HPE must not be silently swapped for another issuer. A replacement needs a recorded decision and a new frozen task.

## 3. Roles

| Role | Responsibility | Restrictions |
|---|---|---|
| Coordinator | Freezes materials (section 7), assigns run order, records conditions, checks that phase sums reconcile | Does not grade runs they coordinated |
| Performer | Carries out the task under one condition | Must not have seen the task's reference values, rubric table or another performer's deliverable |
| Timekeeper | Logs phase switches with timestamps (section 10) | Preferably a second person. If the performer times themselves, record `timekeeper_id = self` |
| Grader | Applies the predeclared rubric | Independent of performer and coordinator. A second grader adjudicates disagreements where practical |

## 4. Performer profile

Record the following for every performer before their first run. Use pseudonymous ids such as `P-A`, and keep the mapping from id to person outside the repository.

| Field | Values |
|---|---|
| audience | The audience the performer represents: `individual`, `institutional`, `advisor`, `asset_manager`, `research_team`, `family_office` or `corporate` |
| performer_role | Short description, for example "equity research analyst", "wealth advisor", "self-directed investor". Use `builder` if the performer works on Filings Analyst. |
| experience_band | `novice` (under one year of regularly reading SEC filings), `intermediate` (one to five years), `experienced` (over five years). These bands are for grouping only. |
| years_reading_sec_filings | Whole years, as stated by the performer |
| issuer_familiarity | `none`, `some` (has read about the issuer), `covers` (has analysed this issuer). A performer who has analysed the frozen quarter is excluded for that task. |
| product_familiarity | `none`, `some`, `regular`. Recorded for both conditions. |

**Eligibility by audience.**
- Institutional tasks: someone who does or did financial or equity analysis professionally.
- Advisor tasks: a practising advisor.
- Individual tasks: a self-directed investor.

**If the user or another builder performs.** Those runs are useful to shake down the protocol. They must be labelled `builder` and must not be presented as representative client effort.

**Target sample.** At least two performers per audience where possible. The first pair supplies institutional performers only.

## 5. Device and environment

- **Device.** A desktop or laptop for both conditions. Record the device type, operating system, browser, screen width in CSS pixels and number of displays (put the display count in `notes`). Use the same device class for both of a performer's runs.
- **Phone.** v1 has no phone baseline. Phone journeys (`docs/baseline/CLIENT-JOURNEYS-v1.md`) are evaluated separately.
- **Network.** Ordinary broadband. Record anything unusual in `notes`.

## 6. Tools

### 6.1 Allowed in the manual condition

1. The EDGAR company filing index, browsed by company name or CIK, and the filing documents and exhibits on sec.gov.
2. EDGAR full-text search.
3. The XBRL APIs (`companyfacts`, `companyconcept`, `frames`), viewed as JSON in the browser, and the inline XBRL viewer on sec.gov.
4. One spreadsheet application. Record which one in `spreadsheet_tool`.
5. One text editor or word processor for the memo.
6. Browser built-ins (find in page, tabs, print to PDF), the operating-system calculator, and pen and paper.

### 6.2 Not allowed in the manual condition

1. Filings Analyst, in any environment.
2. Any AI assistant or language-model feature: chat assistants, browser extensions, or assistant features inside the spreadsheet or editor. Switch these off before the run.
3. Paid or third-party research and data platforms, data-aggregator websites, issuer investor-relations websites, news, and transcripts. The frozen source pack consists of SEC filings. An investor-relations site carries copies outside the pack, and its use could not be matched in the product condition.
4. Prepared templates, earlier notes on this issuer, or help from another person (the timekeeper may help only with logistics).

**If a disallowed tool is used.** Record it in `deviations`, keep the run, grade it normally, and report it separately. Do not delete it.

### 6.3 The product condition

- Filings Analyst is the primary tool. The same spreadsheet and editor may be used for anything the product does not produce.
- EDGAR may be used only as a fallback when the product lacks a needed source. Record this in `product_fallback_used`, with the reason in `notes`. Fallback time stays in the total.
- No other AI tool is allowed.

## 7. Materials to freeze before the first run

The coordinator records each item below, with a SHA-256 hash for every file. Nothing may change after the first run starts; any change creates a new protocol or task version.

1. **The task card.** It contains:
   - the client question, verbatim from the task document;
   - the issuer name and CIK;
   - the deliverable checklist (section 8);
   - the **declared change** that turns V1 into V2. The Gold task document requires "a declared change to the personal view or evidence". The coordinator writes one concrete change so that both conditions do the same work;
   - the names of the critical-gate categories: identity, period, unit, source location, arithmetic, definitions, and separation of judgement.
   
   The task card does not include accession numbers, expected observations, calculation trees or the rubric's reference table. Whether accession numbers should be given out is open question 2.
2. The source-pack id and its hash.
3. The rubric version, meaning the task document's hash.
4. This protocol's version (`MANUAL-BASELINE-PROTOCOL-v1`).
5. For product runs: the build commit, the environment, the corpus version, and confirmation that the three source accessions are present in the product.

## 8. Deliverable checklist (identical in both conditions; the stop rule depends on it)

1. A memo that answers the client question, in the performer's own words.
2. For every numeric claim: the value, unit and scale, period (start and end, or instant), issuer, and source location (accession number plus section, table or page).
3. A calculation sheet with inputs, formulas and results at native precision.
4. Supporting, challenging and contextual evidence lists, each item with its source location.
5. Unresolved questions and reconsideration triggers, labelled as the performer's judgement.
6. Versions: save V1; apply the declared change; save V2. V1 must remain retrievable unchanged.
   - Manual condition: two separate, dated files.
   - Product condition: investigation versions.
7. Export: one package another person could open.
   - Manual condition: the memo file and the spreadsheet.
   - Product condition: the product's exports, plus any spreadsheet used.

**Excluded from timed effort in both conditions.** Step 5 of each task document injects failures (missing Q2, wrong company or period, failed save and retry). Those are product robustness checks and are tested separately.

## 9. Start and stop rules

**Before start.**
- Manual condition: only a blank browser window is open. The spreadsheet and editor are opened after start, and that time counts as setup.
- Product condition: the app is open at its starting view, with no company selected, in a clean browser profile that holds no prior research on the issuer.

**Start.** The clock starts when the performer receives the task card. Reading the task card counts as setup.

**Stop, completed.** The performer says the deliverable is complete **and** every checklist item is saved. The clock stops when the last required file is saved or exported. No edits are allowed after the stop.

**Stop, abandoned.** The performer declares they cannot finish, or the time cap is reached.
- **Proposed time cap: 240 minutes of active time per bounded task.** This needs user confirmation before the first run (open question 1).
- Record the elapsed time, the phase and the reason at abandonment.

**Breaks.**
- Breaks pause the clock and are recorded in `interruption_seconds`. The performer must not work on the task during a break.
- One sitting is preferred. If the run spans more than one sitting, record the number of sittings in `notes`.

**Outages.**
- Time lost to an outage of EDGAR or of the product is recorded as interruption, with the reason in `notes`.
- If an outage prevents completion, the outcome is `abandoned` with reason `tool_failure`.
- A rerun is a new record by a different performer, because the original performer has now seen the task.

## 10. Effort phases

The timekeeper logs a timestamp and phase name every time the dominant activity changes. Use a two-column log (ISO 8601 UTC timestamp, phase) or a stopwatch with labelled laps.

| Phase | Includes | Boundary rule |
|---|---|---|
| setup | Reading the task card; opening tools; creating files or templates; in the product, choosing the company and settings | Ends at the first search for or opening of a source |
| collection | Locating filings; opening documents to find values; entering values in the sheet; building first-time calculations; in the product, navigating to tables and asking questions in order to locate values | Finding a value is collection, even if it takes reading |
| reading | Reading narrative (MD&A, risk factors, notes) to understand drivers, definitions and risks; in the product, reading answers, reports and Reader passages for understanding | Reading in order to understand is reading; reading in order to find a number is collection |
| verification | Re-checking already-recorded values, periods, units and locations against the source; recomputing; confirming that a cited location supports its claim; in the product, opening citations and evidence to check an answer | Applies only to items already recorded |
| correction | Changing a value, claim, period, unit, citation or calculation found to be wrong, including any re-collection needed to fix it | Starts when an error is found; ends when the fix is entered |
| writing | Composing memo text, evidence lists, unresolved questions and judgement fields | |
| export | Saving V1 and V2, exporting, and formatting files for handoff | |
| review | The performer's final read-through against the deliverable checklist and the gate categories, before declaring completion | Grader time is not effort and is not recorded here |
| generation_wait (product only) | Time from submitting a question, blueprint or other generated work until its result is usable, while the performer does no other task work | If the performer works on something else meanwhile, log that activity's phase instead |

**Tagging rules.**
1. Do not split out activity shorter than 15 seconds.
2. When activities interleave, tag by purpose (see the boundary rules above).
3. When unsure, keep the current phase and add a note. Never reconstruct the log from memory after the session.
4. Reconciliation: the eight effort phases plus `generation_wait` must sum to `end − start − interruption_seconds`, within one minute. The coordinator checks this before grading.

**Totals.**
- `manual_total_seconds` = `end − start − interruption_seconds` of the manual run. The waiting for page loads that occurs in a manual run stays in whichever phase was active.
- `product_completion_seconds` = `end − start − interruption_seconds` of the matched product run, **including** generation waits, because a client has to wait for them.
- `product_generation_wait_seconds` records those waits separately.

**What may never be reported as the product's effort.**
- Generation latency on its own (Gold task document: "Do not report generation latency as total effort").
- Automated test durations, benchmark-runner `elapsed_seconds`, or per-case latency (goal-progress item 13: "Automated test duration is not client research time").

Whether to also report an "active effort excluding waits" figure is open question 3.

Screen recording is optional and needs the performer's consent. Recordings stay outside the repository.

## 11. Step counts

| Field | Counts |
|---|---|
| steps_sources_opened | Distinct documents opened: each filing document, exhibit or XBRL API response, or each distinct document opened in the product's Reader or Evidence pane, counted once |
| steps_searches_run | Search queries submitted (EDGAR full-text search, product Search). Find-in-page does not count. |
| product_questions_asked | Product condition only: generated-answer requests and blueprint runs |
| steps_values_recorded | Distinct numeric observations in the deliverable |
| steps_calculations | Distinct formulas in the calculation sheet; in the product, derived values the performer included and checked |
| steps_corrections | Distinct errors the performer found and fixed during the run |

Counts come from the timekeeper's log, browser history, or the product's activity and export records. Record which source was used in `notes`.

## 12. Outcomes, failures and abandonment

The outcome is assigned **after independent grading**, not by the performer.

| Outcome | Rule |
|---|---|
| completed | Deliverable produced and every critical gate in the task's rubric passes. The rubric score is recorded separately. "Accepted" additionally requires the task's predeclared threshold, which is at least 9/10 for BS-GOLD and BS-HPE. |
| incorrect | Deliverable produced, but at least one critical gate fails |
| abandoned | Stopped before the deliverable was complete, by declaration or by the time cap |
| blocked (product only) | The product run could not start because a precondition is missing, for example BS-HPE indexing |

**What to log for every run.**
- `errors_found_by_performer`: errors the performer found and fixed themselves.
- `errors_found_by_grader`: errors found after the stop.
- `critical_gate_failures`: a semicolon-separated list from `identity`, `period`, `unit`, `source_location`, `arithmetic`, `definition`, `judgement_separation`, `hidden_dependency`.
- For product runs, also `false_refusal` when the product declined a supported part of the task. Following PRODUCT-GOAL, it is reported separately from appropriate partial support.
- `deviations`.
- `abandonment_phase` and `abandonment_reason`: one of `time_cap`, `source_not_found`, `tool_failure`, `judged_unanswerable`, `performer_withdrew`, `other`.

**Retention rules.**
1. Keep every run, including abandoned, incorrect and blocked runs. Nothing is deleted or relabelled after results are seen.
2. A rerun is a new record. It never overwrites an earlier one.
3. Report completion rates next to any time figure. Compute time-to-completion over completed runs only, and always report it with n and the completion rate.
4. Do not drop difficult tasks or failed runs to improve a figure (BUILD-MANDATE line 81).

## 13. The matched product run

1. **Same rules.** Use the same task card, declared change, deliverable checklist, start and stop rules, phases, time cap, rubric and grader pool as the manual run. Use a different performer from the manual run on the same task (section 2.1).
2. **Conditions to record.**
   - The product build commit.
   - The environment: a local build at that commit, or production with its Fly release id.
   - The corpus version: an identifier and date for the indexed corpus.
   - Confirmation that the three source accessions are present.
   - Cache state: `cold` means a fresh browser profile and no cached answers for the issuer; `warm` is anything else.
   - Model and provider configuration, and access type (server key or bring-your-own key).
   - Generation cost from usage records, in `product_cost_usd`. Cost is recorded separately from time and is never folded into it (BUILD-MANDATE line 75: "Measure total cost separately").
3. **Timing.** As defined in section 10: generation waits are included in `product_completion_seconds`, recorded separately, and never reported alone.
4. **Product failures stay in.** Crashes, quota stops and refusals of supported content are not removed. The outcome follows grading.
5. **Approval before running.** A product run that calls a model spends budget. Under the autonomous-session rules it needs an approval recorded in `docs/handoffs/PENDING-APPROVALS.md` before it runs. BS-HPE product runs are also blocked by indexing.
6. **Where the product run's phase log goes.** It is kept in the same two-column format. It is referenced by `matched_product_run_id` in the manual run's row, so both runs of a pair are linked.

## 14. Grading

1. Use the predeclared rubric in each task document: the critical gates plus five dimensions scored 0, 1 or 2.
2. Blind the grader to the condition where practical. Convert both deliverables to plain text or PDF and remove product branding. Product exports may still be recognisable, so record whether blinding held in `blinding_held`.
3. A second grader adjudicates disagreements where practical. Record both grader ids in `notes` when that happens.
4. Grading time is not part of either condition's effort.

## 15. Recording

1. **Template and output file.** Copy `eval/manual_baseline_template.csv` to the run file. Proposed name: `eval/manual_baseline_runs_v1.csv`. It does not exist yet and is created only when the first run is recorded.
2. **One row per manual run.** The matched product run's totals go in that row's `product_*` and `matched_*` columns.
3. **Comment rows.** A row whose first field begins with `#` is a comment. The template's example row is a comment, and every numeric field in it is blank.
4. **Formats.**
   - Timestamps: ISO 8601 UTC with a trailing `Z`.
   - Durations: whole seconds.
   - A missing value is left blank, never `0`.
   - Lists inside a field are separated by semicolons.
5. **Task-level figures.** The task-level fields `manual_baseline_seconds` and `product_completion_seconds` in the benchmark task file stay `null` until at least one completed run per condition exists for that task. When filled, each figure must cite the record ids it came from and the number of runs.

## 16. What may and may not be claimed

| Stage | May be said | May not be said |
|---|---|---|
| **Now (no timed runs)** | "A manual-baseline protocol and recording template exist." "No manual baseline has been measured." "Efficiency is unmeasured." | Any time saving, speed-up, percentage reduction, "faster than doing it by hand", hours saved, or cost per task. Any comparison with AlphaSense or another tool. Using test durations, benchmark latency or generation latency as research effort. (AGENTS.md: comparative claims need dated evidence for the specific audience, workflow, access conditions and measured advantage. Goal-progress item 14 is planned.) |
| **After the first pair** (two to four performers, two institutional tasks) | The individual run records, per task and per condition, with their conditions, n, outcomes and corrections, labelled "pilot, institutional, bounded tasks". | A median presented as representative. Any percentage reduction stated as a product result. Generalisation to other tasks, issuers or audiences. Any statement about meeting the 50% target. |
| **For the efficiency target** (PRODUCT-GOAL line 182; BUILD-MANDATE line 75) | A dated result for the named audiences, tasks, conditions and sample sizes, with completion rates and correctness reported alongside time. | Anything broader than the tested tasks and audiences. Any claim where correctness or source inspection fell. A claim that hides one audience's worse result inside an aggregate (BUILD-MANDATE line 81). |

**Competitive claims.** A manual baseline on shared SEC sources is not a competitor comparison. BUILD-MANDATE lines 58 to 64 require a separate, dated comparison before any superiority claim.

## 17. Checklist before the first run

1. The user answers the open questions in section 18, or accepts the proposals.
2. The task cards, including the declared change, are frozen and hashed (section 7).
3. Performers are recruited and profiled (section 4), and have given consent.
4. The timekeeper is briefed and the phase log is ready (section 10).
5. Before each product run, the build, environment, corpus and accession presence are recorded, and approval for model spend is on file.
6. Graders are assigned, and the rubric versions are hashed.
7. The run file has been created from the template.

## 18. Open questions for the user

1. **Time cap.** Proposed: 240 active minutes per bounded task. A longer cap reduces abandonment but makes runs harder to schedule.
2. **Sources given or found.** Proposed: the performer finds the filings, so collection time is measured. The alternative gives accession links up front, which measures reading, verification and writing only. Choose one before the first run; the two cannot be mixed.
3. **Headline product metric.** Proposed: `product_completion_seconds` includes generation waits, with the waits recorded separately. The alternative also reports an active-effort figure that excludes waits. The Gold task document forbids reporting latency alone in either case.
4. **Design.** Proposed: the two-performer crossover (P-A and P-B), adding P-C and P-D if possible. The alternative uses four performers, each doing a single run.
5. **Builder runs.** Will the user perform the shakedown run? If so, it will be labelled `builder` and kept out of representative figures.
6. **BS-HPE product runs.** Should they wait for indexing (proposed), or should a replacement bounded task be written for an issuer that is already indexed?
7. **Reviewer time.** In analyst-to-reviewer journeys, should the reviewer's reading time become a timed phase once goal item 9 exists? It is not timed in v1.
8. **Cost.** Product generation cost is recorded. Performer hourly cost is not recorded in v1. Confirm.

## Appendix A. Column dictionary for `eval/manual_baseline_template.csv`

| Column | Type | Meaning |
|---|---|---|
| record_id | text | Unique id for this manual run. A value starting with `#` marks a comment row. |
| protocol_version | text | `MANUAL-BASELINE-PROTOCOL-v1` |
| benchmark_version | text | Benchmark task-file version the task id belongs to |
| task_id | text | Benchmark task id, for example `PROPOSED-GOLD-02` |
| task_scope | text | `full` or `bounded_slice:<task document name>` |
| source_pack_id | text | Frozen source pack name |
| source_pack_sha256 | text | Hash of the frozen pack file |
| performer_id | text | Pseudonymous performer id |
| audience | text | Section 4 values |
| performer_role | text | Section 4 |
| experience_band | text | `novice`, `intermediate` or `experienced` |
| years_reading_sec_filings | integer | As stated by the performer |
| issuer_familiarity | text | `none`, `some` or `covers` |
| product_familiarity | text | `none`, `some` or `regular` |
| device | text | `desktop` or `laptop` |
| operating_system | text | Name and version |
| browser | text | Name and version |
| screen_width_px | integer | CSS pixel width of the browser window |
| spreadsheet_tool | text | Application used |
| timekeeper_id | text | Timekeeper id, or `self` |
| start_timestamp_utc | timestamp | Start rule, section 9 |
| end_timestamp_utc | timestamp | Stop rule, section 9 |
| interruption_seconds | integer | Paused time, excluded from totals |
| setup_seconds | integer | Section 10 |
| collection_seconds | integer | Section 10 |
| reading_seconds | integer | Section 10 |
| verification_seconds | integer | Section 10 |
| correction_seconds | integer | Section 10 |
| writing_seconds | integer | Section 10 |
| export_seconds | integer | Section 10 |
| review_seconds | integer | Section 10 |
| manual_total_seconds | integer | `end − start − interruption_seconds`; must reconcile with the phase sum |
| steps_sources_opened | integer | Section 11 |
| steps_searches_run | integer | Section 11 |
| steps_values_recorded | integer | Section 11 |
| steps_calculations | integer | Section 11 |
| steps_corrections | integer | Section 11 |
| outcome | text | `completed`, `incorrect` or `abandoned`, assigned after grading |
| abandonment_phase | text | Phase name, or blank |
| abandonment_reason | text | Section 12 values, or blank |
| errors_found_by_performer | integer | Self-found and corrected |
| errors_found_by_grader | integer | Found after the stop |
| critical_gate_failures | text | Semicolon-separated gate names, or blank |
| rubric_score_of_10 | integer | Sum of the five rubric dimensions |
| grader_id | text | Primary grader |
| blinding_held | text | `yes`, `no` or `not_attempted` |
| deviations | text | Disallowed tools or rule departures |
| matched_product_run_id | text | Id of the paired product run's log |
| matched_product_build_commit | text | Git commit of the product build |
| matched_product_environment | text | Local build, or production plus release id |
| corpus_version | text | Indexed corpus identifier and date |
| product_cache_state | text | `cold` or `warm` |
| product_model_config | text | Provider and model configuration, access type |
| product_completion_seconds | integer | Section 10; includes generation waits |
| product_generation_wait_seconds | integer | Section 10; never reported alone as effort |
| product_questions_asked | integer | Section 11 |
| product_fallback_used | text | `yes` or `no`; reason in `notes` |
| product_outcome | text | `completed`, `incorrect`, `abandoned` or `blocked` |
| product_cost_usd | decimal | Generation cost from usage records |
| notes | text | Free text; no personal identifiers |
