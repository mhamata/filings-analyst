# Filings Analyst goal completion checklist

Created September 8, 2026 at the user's request. This is the remaining-work checklist for the active build goal, grounded in [BUILD-MANDATE.md](BUILD-MANDATE.md), [PRODUCT-GOAL.md](PRODUCT-GOAL.md), and the [dated implementation handoff](HANDOFF-full-workspace.md). It does not replace [current implementation decisions](DECISIONS-v1.2.md).

**Outcome:** clients can investigate a company or event, inspect the evidence and calculations, challenge a thesis, preserve and review their work, produce useful deliverables, and revisit their conclusions when new information arrives. We must demonstrate correctness, usefulness, reduced effort, and any claimed competitive advantage.

**Snapshot:** 2026-09-08T06:50:01Z · **1 of 15 checklist items complete** · 16 verified milestones recorded.

Generated from [goal-progress.json](goal-progress.json). Update that status/activity source and run `python3 scripts/render_goal_progress.py`; do not maintain a separate checklist state.

Each numbered item remains open until its full completion standard is met. Checked milestones identify narrower verified work, including checkpoint 30 local recovery. Local tests, source replays and a production build do not establish representative usefulness, the wider benchmark, deployed operation or competitive superiority.

The order reflects dependencies, not a requirement to postpone evaluation until development ends. Define benchmark tasks, client journeys, and manual baselines early. Material trust defects take priority whenever found. For each implementation slice, record the client, task, obstacle, expected benefit, acceptance evidence, and limits; distinguish planned, implemented, verified, and deployed status.

1. [x] **Finish the current earnings and economic preparation cycle.** Status: Locally verified. Connect an upcoming event to saved questions, expectations and prior evidence; associate the later publication explicitly; inspect sources; record which questions were answered and what remains; retain the earlier view through search, export and recovery. Completion evidence: browser journeys for both calendars, preserved confirmed/estimated dates and unknown clocks, revision handling, failure recovery, and exact earlier-version inspection. A publication's authenticity and its association with a scheduled event are separate facts; user-selected associations must remain labelled as such.

   **Latest update — 2026-09-08T04:18:39Z:** Calendar implementation and acceptance committed in fcbd47b, 3e2a043, 8ce91c0 and 68bf90b. Checkpoint 31 records the full acceptance evidence and source limitations. Moving to original economic source preservation; the full product goal remains open.

   **Next action:** Continue original-source preservation in item 2 and the independent coverage inventory in items 3 and 13.

   **Dependency:** No external dependency for the next local step.

   - [x] 1,660 interface checks across 93 files passed
   - [x] Production types and build passed
   - [x] Five actual-source cases / 15 records preserved
   - [x] 32 grouped independent artifact checks passed
   - [x] Four corrected targeted browser journeys passed on first attempt
   - [x] Full 83-journey browser acceptance
   - [x] Final bounded calendar acceptance confirmed

   - Evidence: [Final interface test log](</tmp/goal-stage31-ui-tests-final.log>)
   - Evidence: [Captured final build transcript](</tmp/goal-stage31-build-final-transcript.txt>)
   - Evidence: Root-reported source replay, independent artifact audit and corrected targeted browser results
   - Evidence: [Final 83-scenario browser log](</tmp/goal-stage31-browser-final.log>)
   - Evidence: [Exact preview and asset validation](</tmp/goal-stage31-preview-validation.json>)
   - Evidence: [Verified calendar checkpoint 31](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)

2. [ ] **Preserve complete original economic sources.** Status: In progress. Retain the original supported PDF, HTML or feed behind newly saved readings, together with its identity, retrieval metadata and integrity information. Allow original-source inspection after the publisher changes the URL's contents, the app restarts, and a backup is restored. Completion evidence: two different vintages from the same URL reopen correctly; complete tables and footnotes remain available; missing, altered, unsafe or oversized assets fail clearly without losing research. Feed retention must not imply that a linked full release was archived. Older excerpt-only records remain explicitly incomplete.

   **Latest update — 2026-09-08T06:39:37Z:** Portable-originals milestone verified: 1,949 interface checks and all 143 browser cases pass. The actual downloaded 8.42 MB backup restored three exact research records and all 15 original capture owners across 11 families in a fresh browser after the owned API process exited. All 40 readings, source fields, body hashes and extracted views were preserved; representative PDF, HTML, feed and both FOMC originals were read and downloaded through the interface. Reload and interrupted-recovery receipts were verified. Two generated vintages of one URL also survived portable recovery separately. Initial save-operation receipts and desktop recovery-preview readability remain open; no deployment or broad client acceptance is claimed.

   **Next action:** Add durable recovery for interrupted initial attachment/calendar-publication saves. Improve cramped source inspection in the desktop transfer preview, while the full prototype and issuer/source benchmark work continue independently.

   **Dependency:** Local retention and asset-bundle contract. No new paid provider is needed for the design and offline implementation.

   - [x] Exact original body continuity through supported readers
   - [x] Bounded immutable archive and exact-source reader
   - [x] Complete originals retained and reopened in the browser
   - [x] Portable recovery preserves all original source dependencies
   - [ ] Complete original-source workflow independently verified

   - Evidence: [Next-workflow source audit](</tmp/goal-stage31-next-workflow-audit.md>)
   - Evidence: [Current source-preservation contract](</Users/zazu/Desktop/Projects/Stock Filing app/docs/DECISIONS-v1.2.md>)
   - Evidence: [Original-source workflow contract](</Users/zazu/Desktop/Projects/Stock Filing app/docs/SOURCE-PRESERVATION-CONTRACT.md>)
   - Evidence: [Independent checklist interaction and phone-layout checks](</tmp/goal-progress-stage32-qa/REPORT.md>)
   - Evidence: [Independent reader acceptance: 194 checks](</tmp/source-preservation-stage32-acceptance/REVIEW.md>)
   - Evidence: [Actual retained-source replay across all 11 supported families](</tmp/source-preservation-stage32-replay/REPORT.md>)
   - Evidence: [Independent archive ownership and crash-recovery review](</tmp/source-preservation-stage32-acceptance/archive-review/REVIEW.md>)
   - Evidence: [Final economic regression: 1,606 passed](</tmp/goal-stage32-economic-verified.log>)
   - Evidence: [Cross-language source-reference acceptance: 64 passed](</tmp/source-manifest-stage33-acceptance/final-model-tests.log>)
   - Evidence: [Independent reference, save-boundary and backup-disclosure review](</tmp/source-manifest-stage33-acceptance/REVIEW.md>)
   - Evidence: [Actual retained originals through browser models across all 11 families](</tmp/source-browser-stage33-all-family/REPORT.md>)
   - Evidence: [Final UI regression: 1,788 passed](</tmp/goal-stage33-ui-final.log>)
   - Evidence: [Final browser regression: 109 passed](</tmp/goal-stage33-browser-final.log>)
   - Evidence: [Real browser file storage and failure acceptance](</tmp/economic-source-assets-stage33/REPORT.md>)
   - Evidence: [Desktop and phone original-source journeys](</tmp/goal-stage33-original-viewer/REPORT.md>)
   - Evidence: [Independent browser source persistence review](</tmp/source-manifest-stage33-acceptance/service-review.md>)
   - Evidence: [Portable format acceptance](</tmp/source-portable-stage34-acceptance/REVIEW.md>)
   - Evidence: [Verified portable recovery and limitations](</tmp/goal-stage34-source-recovery-evidence/REPORT.md>)

3. [ ] **Complete and measure company, source and historical coverage.** Status: In progress. Build a company-by-period-by-source matrix, map real client tasks to required sources, and resolve prioritized gaps in filings, statements, operating disclosures, earnings publications and supported economic releases. Refresh ingestion previews before any approved execution. Completion evidence: representative supported histories, including eight observed quarters and three annual periods where applicable for the benchmark; source opening and retrieval work across the declared scope. Publish supported, unsupported, unavailable, stale, conflicting and unassessed coverage. Latest-report counts alone do not satisfy historical coverage.

   **Latest update — 2026-09-08T06:50:01Z:** The reconciled prototype inventory identifies HPE as the next independent source task. Its dated 10-Q period ended July 31, 2026 and was filed September 3, 2026; its 10-K period ended October 31, 2025 and was filed December 18, 2025. Missing indexed prose is a recorded obstacle to revalidate, not a fresh corpus finding or authorization to execute the old ingestion manifest.

   **Next action:** Resolve the 20 nominated legal issuer identities and exact source-period slots. Begin with a bounded HPE source pack: revalidate cached quarterly/annual identities and hashes, inspect eight-quarter/three-annual availability, and refresh a read-only recovery preview before any approved execution.

   **Dependency:** No external dependency for matrix preparation. Any embedding recovery needs fresh source previews and approved provider scope and spending.

   - [x] Dated ingestion audit and bounded LULU recovery recorded
   - [x] Current dataset/source inventory verified against 69 retained input hashes

   - Evidence: [Dated ingestion recovery scope and limitations](</Users/zazu/Desktop/Projects/Stock Filing app/docs/INGESTION-RECOVERY.md>)
   - Evidence: [Successful single-filing recovery result](</Users/zazu/Desktop/Projects/Stock Filing app/docs/INGESTION-RECOVERY-result-LULU-retry-2026-09-07.json>)
   - Evidence: [Verified source and evaluation inventory](</Users/zazu/Desktop/Projects/Stock Filing app/docs/research-benchmark/BASELINE-INVENTORY-2026-09-08.md>)

4. [ ] **Pass the critical financial and evidence correctness requirements.** Status: Partial foundation. Preserve company identity, units, currencies, scale, fiscal calendars, reporting periods, revisions, metric definitions and calculation dependencies across viewing, questions, comparison, saving, refreshing and export. Completion evidence: every mandatory identity, period, unit, source-location and arithmetic case passes; important calculations can be reproduced from retained observations. Any known material defect prevents acceptance of the affected capability.

   **Latest update — 2026-09-08T04:12:27Z:** Bounded fiscal identity, units, calculations, source graphs and issuer disclosure checks have passed in prior slices. Their success does not establish every mandatory case for the full service.

   **Next action:** Map mandatory identity, period, unit, arithmetic and source-location cases onto the representative task matrix; resolve any reproduced critical defect before accepting its capability.

   **Dependency:** Representative task/source matrix; existing local fixtures can support independent correctness work.

   - Evidence: [Dated implementation and verification checkpoints](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)

5. [ ] **Finish and connect the entire agreed prototype.** Status: Partial foundation. Verify company discovery and overview, statements, operating metrics, charts, filings and reading, search, comparisons, both calendars, notes, monitoring and reports as complete research journeys. Preserve company, document, period, question, evidence and unfinished work between views. Completion evidence: a reconciled prototype inventory with no silently omitted capability, supported live desktop and mobile journeys, and useful recovery when one source fails.

   **Latest update — 2026-09-08T06:50:01Z:** Reconciled 27 prototype workflows against current implementation, dated acceptance evidence and remaining limits. Both calendars, all eleven company KPI families and staged spreadsheet output remain visible. The next independent task is HPE source readiness: the dated record has cached quarterly/annual filings but missing indexed prose; current availability needs revalidation. The complete live-workflow requirement remains open.

   **Next action:** Verify a source-complete HPE quarterly investigation across financial change, exact filing inspection, search, a dated saved explanation and desktop/phone recovery. Preserve every remaining workflow in the 27-row prototype matrix.

   **Dependency:** No external dependency for the local inventory. Live verification depends on the stated source coverage.

   - Evidence: [Dated implementation and verification checkpoints](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)
   - Evidence: [Complete prototype workflow inventory and remaining acceptance gaps](</Users/zazu/Desktop/Projects/Stock Filing app/docs/PROTOTYPE-CAPABILITY-MATRIX.md>)

6. [ ] **Complete evidence-based investigation and thesis workflows.** Status: Partial foundation. Support follow-up research, cross-document and peer investigation, competing explanations, assumptions, supporting and opposing evidence, unresolved questions and reconsideration triggers. Keep reported facts, calculations, guidance, estimates, assistant interpretation and client judgment distinct. Completion evidence: predefined investigations produce source-supported answers and useful next questions; unsupported claims and unnecessary refusals are measured separately; context survives follow-up and new evidence.

   **Latest update — 2026-09-08T04:12:27Z:** Named versioned investigations preserve questions, conclusions, assumptions and supporting/opposing/context research. Broader assistant follow-up, peer synthesis and measured usefulness remain open.

   **Next action:** Choose complete individual and professional investigations from the benchmark matrix and identify unsupported claims, context loss and false refusals.

   **Dependency:** Supported source/task matrix and later independent usefulness grading.

   - Evidence: [Dated implementation and verification checkpoints](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)

7. [ ] **Make accumulated research durable and reusable.** Status: Partial foundation. Preserve notes, evidence pins, answers, questions and thesis updates as searchable dated research. Keep earlier versions inspectable when the current view changes. Completion evidence: reload, restart, interrupted save, retry, concurrent edit, export, restore and deletion behave correctly; complete source dependencies remain usable. Establish cross-device durability before claiming it. Extend the existing local guarantees to the eventual service without losing saved work.

   **Latest update — 2026-09-08T04:12:27Z:** Checkpoint 30 verified local complete-history backup and recovery, original-version inspection and continuation. The eventual cross-device or institutional service is not established; complete publisher archives are also outstanding.

   **Next action:** Keep local recovery guarantees intact through original-source preservation, then define the cross-device durability and migration contract before claiming that service.

   **Dependency:** Item 2 source assets; later service identity, storage and recovery decisions.

   - [x] Checkpoint 30: local version history backup, restore and continuation verified

   - Evidence: [Dated implementation and verification checkpoints](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)

8. [ ] **Deliver useful, reusable research outputs.** Status: Partial foundation. Provide company briefs, earnings reviews, peer comparisons, thesis updates, investment-committee papers and advisor client briefs. Select an exact research version and deliberately choose the material included; carry dates, sources, calculations, assumptions, contrary evidence and limitations. Completion evidence: readers can inspect important claims without the originating conversation; unselected private notes remain excluded; changed content requires a new review; repeated reporting measurably reduces assembly work.

   **Latest update — 2026-09-08T04:12:27Z:** Exact personal investigation exports exist. Audience-selected earnings reviews, committee papers and advisor briefs with an explicit reviewed-version boundary remain to be built.

   **Next action:** Specify a reusable brief from one immutable research version, deliberate source/section inclusion and private-note exclusion.

   **Dependency:** Source preservation and clear local review boundaries; shared review needs item 9. No sending is needed to prepare a local deliverable.

   - Evidence: [Dated implementation and verification checkpoints](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)

9. [ ] **Implement permissioned professional collaboration and review.** Status: Planned. Support ownership, contributions, analyst-to-reviewer handoffs, comments, access boundaries and approval of an exact version. Protect client and firm information in search, generation, storage, caches, exports and integrations. Completion evidence: attribution, tenant/client isolation, permission changes, revocation and concurrent review pass; edited content cannot inherit an earlier approval; no known material confidentiality defect remains in an accepted shared feature.

   **Latest update — 2026-09-08T04:12:27Z:** Personal local research does not establish shared ownership, authenticated reviewer approval, tenant permissions or revocation.

   **Next action:** Define one analyst-to-reviewer workflow, exact-version approval and access/attribution contract before implementing shared state.

   **Dependency:** Named service identity, authorization and isolation decisions; representative professional review tasks.

   - Evidence: [Full product scope and prospective acceptance standards](</Users/zazu/Desktop/Projects/Stock Filing app/docs/PRODUCT-GOAL.md>)

10. [ ] **Make monitoring persistent and dependable.** Status: Partial foundation. Evaluate supported rules while the app is closed; explain each match, source, change, coverage and actual check; maintain an auditable inbox and authorized delivery. Completion evidence: known-event and revision replays measure missed events, duplicates, stale coverage and usefulness; retries and missed-run recovery work; pausing or withdrawing permission prevents subsequent delivery. Establish sustained operation for declared workloads.

   **Latest update — 2026-09-08T04:12:27Z:** Existing monitoring surfaces do not establish sustained closed-app checking, authorized delivery or missed-run recovery.

   **Next action:** Inventory supported rules and their current execution boundaries; define a known-event/revision replay and durable inbox contract.

   **Dependency:** Persistent execution and permissioned delivery decisions. No external notification is authorized by this checklist.

   - Evidence: [Dated implementation and verification checkpoints](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)

11. [ ] **Make the service understandable and operationally dependable.** Status: Partial foundation. Complete accessible navigation, keyboard use, readable layouts, mobile workflows, clear errors, saved unfinished work and truthful progress/stop controls. Define representative company universes, users, document volumes and recurring workloads. Completion evidence: measured latency, concurrent-use and recovery tests, resource use, deployment checks and service-specific availability/recovery targets. Verify deployed behavior before labelling a locally verified feature deployed.

   **Latest update — 2026-09-08T04:12:27Z:** Many bounded interface and recovery checks pass; current work includes 1,660 interface checks and inspected desktop/phone views. Representative usability, workload scale and deployed operation remain unestablished.

   **Next action:** Define representative workloads and service targets alongside the task matrix; retain accessible recovery and truthful source/error states.

   **Dependency:** Representative client observation and eventual deployment-specific operating conditions. Local workload design can proceed.

   - Evidence: [Dated implementation and verification checkpoints](</Users/zazu/Desktop/Projects/Stock Filing app/docs/HANDOFF-full-workspace.md>)

12. [ ] **Add approved organizational knowledge and integrations where client evidence justifies them.** Status: Planned. Identify the actual task before adding firm administration, internal content, selected licensed sources or external integrations. Define each selected extension's source access, retention/export rights, identity, attribution and permission contract. Completion evidence: demonstrated task benefit, safe isolation, revocation, durability and representative performance for the agreed extensions. This item does not imply an unlimited content catalogue or silently include previously excluded consensus, transcripts, price targets, scenarios or generated investment opinions.

   **Latest update — 2026-09-08T04:12:27Z:** No new organizational source, licensed provider or external integration is implied by the full goal. Each requires a demonstrated client task and explicit access/retention/permission scope.

   **Next action:** Record justified extension candidates from task evidence without expanding source commitments or activating integrations.

   **Dependency:** Client evidence and selected source/account rights, permissions and authorization.

   - Evidence: [Full product scope and prospective acceptance standards](</Users/zazu/Desktop/Projects/Stock Filing app/docs/PRODUCT-GOAL.md>)

13. [ ] **Pass the representative research benchmark and real-client usability evaluation.** Status: In progress. Establish a versioned set of at least **100 tasks across at least 20 issuers**, with at least **20 distinct tasks each for individual, institutional and advisor workflows**. Include fiscal irregularities, industry and definition differences, conflicts, and genuinely unanswerable questions. Set sources, grading and exclusions before evaluation. Completion evidence: at least **90% of predefined answerable tasks independently judged both correct and useful**, overall and in every audience group; all mandatory correctness cases pass. Separately observe representative clients completing supported journeys without developer assistance and resolve material obstacles. Include the intended hedge-fund, asset-manager, family-office, corporate-research and independent-investor needs in task and participant selection.

   **Latest update — 2026-09-08T05:01:54Z:** Prospective 100-task matrix committed in 1f803a0: 30 individual, 40 institutional and 30 advisor tasks across 20 nominated issuers. It remains unexecuted, with source packs, answerability, independent grades and manual timing unfilled.

   **Next action:** Freeze exact source packs and task-specific grading expectations before running the independent client benchmark.

   **Dependency:** Local specification can progress now. Real clients and independent graders are required for the later acceptance gates.

   - [x] Current evaluation population and grading gaps inventoried
   - [x] Prospective 100-task/20-company audience matrix recorded
   - [ ] Exact issuer identities, historical sources and task rubric frozen
   - [ ] Independent benchmark and real-client usability gates passed

   - Evidence: [Full product scope and prospective acceptance standards](</Users/zazu/Desktop/Projects/Stock Filing app/docs/PRODUCT-GOAL.md>)
   - Evidence: [Existing golden datasets and dated benchmark result](</Users/zazu/Desktop/Projects/Stock Filing app/eval/results/benchmark.json>)
   - Evidence: [Prospective task matrix and grading gaps](</Users/zazu/Desktop/Projects/Stock Filing app/docs/research-benchmark/BASELINE-INVENTORY-2026-09-08.json>)

14. [ ] **Demonstrate lower total research effort and measure cost.** Status: Planned. Establish a documented manual baseline and time the same completed research tasks, including evidence collection, verification, correction and deliverable assembly. Completion evidence: at least a **50% reduction in median completion time** without reduced correctness. Report audience results, conditions, variability and failures; separately account for setup, learning, source access, subscriptions, generation, review and maintenance costs. Automated test duration is not a client-efficiency measurement.

   **Latest update — 2026-09-08T04:12:27Z:** No representative manual baseline or measured 50% reduction in client completion time has been established. Automated test duration is not client research time.

   **Next action:** Define paired manual/product tasks and a measurement sheet for collection, verification, correction, report assembly and total costs.

   **Dependency:** Comparable task scope and representative participants; baseline design can proceed with items 3 and 13.

   - Evidence: [Full product scope and prospective acceptance standards](</Users/zazu/Desktop/Projects/Stock Filing app/docs/PRODUCT-GOAL.md>)

15. [ ] **Evaluate competitive value and close the goal with evidence.** Status: Planned. Run dated comparisons with AlphaSense and relevant alternatives for meaningful client tasks, distinguishing shared-source comparisons from each product's broader available experience. Record versions, access tiers, source dates, task definitions, grading, operator preparation, costs, failures and audience-specific results; use independent assessment where practical. Completion evidence: report precisely where an advantage was demonstrated and where alternatives performed better. A selected win cannot establish general superiority. Complete the accepted product scope and its reliability, confidentiality, usefulness and efficiency gates before closing the broader goal.

   **Latest update — 2026-09-08T04:12:27Z:** Comparative value remains unestablished. No dated evaluated AlphaSense access tier or representative head-to-head result closes the goal.

   **Next action:** Define fair shared-source and full-experience comparisons, then identify actual competitor access and independent evaluation requirements.

   **Dependency:** Accepted product scope, correctness/confidentiality/reliability/usefulness/efficiency gates, and suitable competitor account access.

   - Evidence: [Full product scope and prospective acceptance standards](</Users/zazu/Desktop/Projects/Stock Filing app/docs/PRODUCT-GOAL.md>)

Representative client participation, independent evaluation, approved source/provider access and an actual competitor account are external dependencies for their corresponding gates. Their absence does not convert an untested requirement into a completed one. Continue independent product and evaluation preparation while identifying the concrete access or participation needed. Sending messages, incurring new provider spend, and major access or deployment changes retain their applicable authorization requirements.

## Keeping work moving

- After two work attempts without new evidence, record the blocker, attempts and next experiment; move to the next independent item while preserving the blocked requirement.
- Reassess priorities after each completed implementation slice. Material correctness, evidence and confidentiality defects stay open and take priority.
- Keep the source/task matrix and benchmark preparation moving when another item waits on acceptance, access or participation.
- Update this single progress source after meaningful changes and at turn-end, then render and show the dated view again. There is no automatic refresh or background watcher.
- Only verified acceptance evidence changes completion. Expanding details or requesting a follow-up does not mark a goal complete.

Item 1 is locally verified; record its checkpoint without claiming deployment. Begin item 2 while items 3 and 13 prepare the source/task baseline. Preserve the remaining full goal and all source-association limits.
