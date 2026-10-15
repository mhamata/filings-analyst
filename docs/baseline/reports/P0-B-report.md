# P0-B report: client journeys and manual-baseline protocol

Written 2026-10-15 (UTC) by a Session 1 worker on `build/session-1`. Nothing was committed, pushed or deployed. No production system, database, network or paid API was called. Playwright was not run.

**Client outcome served.** Every intended audience now has a written end-to-end journey, with each step's status tied to cited evidence. The manual effort baseline has a fixed protocol and recording template before anyone measures it. No baseline number exists or was written.

## Files written

| File | What it is |
|---|---|
| `docs/baseline/CLIENT-JOURNEYS-v1.md` | Seven audience journeys, each with steps, status, evidence, deliverable, success and failure criteria, and desktop and 390px variants. It also has a mapping table (step → capability-matrix row → e2e spec → benchmark task ids) and open questions. |
| `docs/baseline/MANUAL-BASELINE-PROTOCOL-v1.md` | The manual-baseline protocol. Gold.com and HPE are the first measured pair, in a two-performer crossover design. It covers tools, start and stop rules, eight timed phases plus product generation wait, step counts, outcome and abandonment logging, the matched product run, a claims table, and a column dictionary. |
| `eval/manual_baseline_template.csv` | A header of 60 columns and one comment row (its first field begins with `#`). All 26 numeric and timestamp fields are blank. It was generated from the protocol's Appendix A, so the header and dictionary match. |

No other file was edited. In `eval/`, only the new template was created; `benchmark_tasks_v1.jsonl`, which another worker is writing, was not touched.

## Journey count and step statuses

There are 7 journeys with 86 steps in total: 62 verified, 5 implemented, 19 planned and 0 deployed.

| Journey | Steps | verified | implemented | planned | Label |
|---|---:|---:|---:|---:|---|
| IN individual investor | 16 | 13 | 1 | 2 | Based on the PRODUCT-GOAL worked example (not draft) |
| HF hedge-fund analyst to PM reviewer | 13 | 10 | 1 | 2 | draft, needs user confirmation |
| AD financial advisor client brief | 12 | 7 | 2 | 3 | draft, needs user confirmation |
| AM asset-manager committee preparation | 12 | 7 | 1 | 4 | draft, needs user confirmation |
| RT research team or research firm | 11 | 9 | 0 | 2 | draft, needs user confirmation |
| FO family office | 12 | 8 | 0 | 4 | draft, needs user confirmation |
| CR corporate research, strategy, IR | 10 | 8 | 0 | 2 | draft, needs user confirmation |

**What "verified" means here.** A named Playwright scenario exercises the step's interface behaviour, and **all of these scenarios run on synthetic demo data**. Ten of the twenty benchmark issuers (GOLD, GS, LULU, HPE, LOW, HD, JNJ, JPM, XOM, DHI) have no browser evidence at all.

**Why no step is deployed.** The 2026-10-15 cutover check covered only `/`, the health endpoints and OpenAPI. All 45 cited spec files did already exist at the deployed image commit `465fa7b`.

**Planned steps** are the collaboration, approval and closed-app monitoring steps (goal items 9, 10 and 12), plus items 7 and 8 and the holdings list. Each has an explicit "preparation artifact only" boundary.

## Checks performed

- All 102 quoted scenario titles in the journeys document were matched verbatim against their spec files; 0 mismatches.
- 38 of the 45 spec files are cited. The 7 not cited cover key handling, accessibility and storage integrity rather than a journey step.
- The status totals were counted from the tables by script and agree with section 9 of the journeys document.
- The mapping table covers all 86 steps exactly once.
- Benchmark task-id sets were generated from `prospective_matrix.tasks`. Each issuer has five tasks: -01 individual brief, -02 institutional history, -03 advisor brief, -04 institutional peer/thesis, and -05 calendar-and-durability (10 individual tasks around earnings events, 10 advisor tasks around economic events).

## Findings worth knowing

1. **Matrix row count.** The capability matrix table has 27 rows (lines 15 to 41), not the 25 the inventory states. The journeys document cites rows by line number (`CM15` to `CM41`).
2. **Phone viewport.** The Playwright `mobile` project is the Pixel 5 profile (393 px) and runs only `mobile.spec.ts`. The 390px evidence comes from specs that set the viewport explicitly; some use 360 or 320.
3. **Audience labels.** The benchmark matrix labels tasks only as individual, institutional or advisor. Asset manager, research team, family office and corporate are mapped by fit, and that mapping gives them no benchmark coverage of their own. No institutional task uses either calendar.
4. **Advisor exports.** The investigation export carries private fields. Any advisor client brief today must be cleaned by hand outside the product (AD-9 is planned, goal item 8).
5. **BS-HPE product runs.** These are blocked by missing indexed prose, so the first matched pair can complete its manual runs, but only BS-GOLD can have a product run, and only after model spend is approved.

## Open questions for the user

1. Do the six draft journeys match your intended clients? Should RT follow independent research firms (as drafted) or the research team inside a hedge fund?
2. Should "financially curious users" get a journey? It was not requested and is not drafted.
3. Should the four unlabelled audiences get their own benchmark tasks, or keep the fit-based mapping?
4. Protocol parameters still to set:
   - time cap (proposed: 240 active minutes);
   - whether performers find the filings (proposed) or receive accession links;
   - headline product time including generation waits (proposed), with waits also recorded separately;
   - crossover design (proposed) or four single-run performers;
   - whether you will do a labelled "builder" shakedown run;
   - whether BS-HPE product runs should wait for indexing (proposed);
   - whether reviewer reading time should be timed once goal item 9 exists;
   - confirming that no performer hourly cost is recorded.
5. For the advisor journey: should the export exclude private notes by default, ahead of the broader item-8 work?

## Not done, and next useful actions

- No local Playwright run on the current commit. Running one would refresh the "verified" evidence, which currently rests on the stage 34 report in `/tmp` and on CI.
- `docs/goal-progress.json` and the checklist were not updated; that is left to the main loop.
- No live-data journey replay (inventory clause 2.5): it needs approval and spend.
- No timed runs (clause 3.3): they need human performers.
