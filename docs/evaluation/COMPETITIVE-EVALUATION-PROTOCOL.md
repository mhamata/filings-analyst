# Competitive evaluation protocol v1 (goal item 15)

Written 2026-10-15. **Planned; no competitor has been accessed or evaluated.** No statement in this repository may claim Filings Analyst is better than AlphaSense or any alternative until a run under this protocol supports that specific claim (AGENTS.md; DECISIONS-v1.2 §8). A selected win never establishes general superiority.

## 1. Questions it answers

1. On the same sources, does each system answer the same graded tasks correctly and usefully, and at what effort and cost? (**shared-source comparison**)
2. Using each system's full available experience (its own content, workflow and features), how well does a client in each audience complete the same research outcome? (**full-experience comparison**)

Both are reported. They answer different questions and are never merged into one score.

## 2. Systems and versions

| Field recorded per system per session | Example |
|---|---|
| Product and edition / access tier | AlphaSense tier as named on the contract or trial; Filings Analyst commit and corpus version |
| Version or release identifier and the date and time of each session (UTC) | — |
| Content and source dates visible to the operator | latest filing date available for each issuer |
| Model or AI features enabled, as the vendor names them | — |
| Account type (trial, paid, enterprise) and any vendor assistance received | — |
| Price paid or quoted, with date and source (E6) | — |

Candidates (the user chooses; access needs request E6): AlphaSense (named in goal item 15) and, if relevant to an audience, alternatives named in the 2026-09-03 assessment (for example Fiscal.ai, Koyfin, BamSEC) or a manual EDGAR baseline, which is already covered by item 14.

## 3. Task subsets

Selected from graded-tasks-v1 **before** any system is used, and frozen with a hash.

- **Shared-source subset (proposed 30 tasks: 10 per audience).** Only tasks whose required sources are SEC filings both systems hold for the same dates. The operator restricts each system to those filings where the system allows it (document filters, uploads or named-filing scope); where it does not, the task moves to the full-experience subset. Include fiscal, definition, restatement, conflict and unanswerable categories in proportion to the full set.
- **Full-experience subset (proposed 15 tasks: 5 per audience, journey-level).** Deliverable tasks (deliverable_brief, comparison_table) from the journeys. Each system may use any content and feature it offers; the record lists what was used (for example transcripts or broker research that Filings Analyst does not have).
- Tasks where only one system has the needed content are reported as **coverage differences**, not as accuracy results.

## 4. Operators and preparation

- One operator per system per session, not the developer of Filings Analyst. Ideally the same operator for every system, trained to a stated level on each: vendor onboarding material plus a fixed practice period (proposed 2 hours per system) on practice tasks outside the subsets.
- Operators submit each task verbatim, may make up to two follow-up turns per task under a written rule (clarify scope, ask for the source), and record every turn.
- Order: tasks randomised; systems alternated per task (ABBA) so fatigue and learning do not favour one system.
- Timing follows [the effort sheet](EFFORT-AND-COST-SHEET.md) stages; the operator's preparation time is reported as learning cost.

## 5. Grading

[GRADING-PROTOCOL](GRADING-PROTOCOL.md) applies unchanged: the same frozen answer key, at least two independent graders per output, outputs normalised and blinded so the system cannot be identified, adjudication of disagreements, and a blinding check. Full-experience deliverables get the deliverable rubric from protocol §8 of the manual-baseline protocol.

## 6. Fairness rules

1. Same tasks, same key, same graders, same date window (all systems within 14 days, with source dates recorded).
2. No tuning of Filings Analyst on the evaluation tasks after the subsets are frozen; record the commit used.
3. Respect each vendor's terms of service. Before any session, the user confirms (counsel if needed) that the terms permit evaluation and publication of results. If they do not, results stay internal and unpublished.
4. Do not use a competitor account for anything but the evaluation; do not copy its proprietary content into the repository.
5. Report vendor-side failures (errors, timeouts, missing documents) as failures of that system on that task, with the evidence.

## 7. Reporting

A dated report with: systems, tiers, versions and dates; subsets and their hashes; operators' preparation; per-task outcomes for each system; correct-and-useful rates overall, by audience and by category, with confidence intervals; effort and cost per task; coverage differences; failures of each system; inter-grader agreement; and, explicitly:

- **where Filings Analyst did better**, on which tasks, audiences and conditions;
- **where an alternative did better**, with the same detail;
- **where the difference is not distinguishable** given the sample.

Allowed claim form: "On <date>, on N shared-source tasks for <audience>, Filings Analyst <version> was judged correct and useful on X% and <system, tier> on Y% by N blinded independent graders." Any broader statement needs its own evidence.
