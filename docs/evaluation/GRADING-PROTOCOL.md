# Independent grading protocol v1 (graded-tasks-v1)

Written 2026-10-15. **Planned; not yet used.** Applies to goal item 13 (benchmark) and to every arm of the competitive evaluation (item 15). It extends §14 of [the manual-baseline protocol v1](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md), which grades deliverables, to question-level grading.

## 1. Roles and independence

| Role | Who | Must not |
|---|---|---|
| Verifier | Writes `eval/benchmark/answer-key-v1.jsonl` from the filings (E1) | Grade the same task; see any system's answer before the key is frozen |
| Run operator | Submits each task verbatim to a system and records the output | Edit, trim or re-ask beyond the protocol; grade |
| Grader (≥2 per task) | Scores each output against the frozen key and rubric | Know which system or version produced the output; be the developer, the agent, the verifier or the operator for that task |
| Adjudicator | Resolves grader disagreements | Have graded the task |
| Coordinator | Freezes materials, randomises order, strips identity, keeps the unblinding table | Grade |

The developer and any AI agent working on the product may build tooling, but must not verify, grade or adjudicate. An AI judge may be reported **beside** human grades as a calibration signal only, never as the independent grade.

At least one grader per audience group should have that audience's background: buy-side or sell-side research for institutional tasks, advisory practice for advisor tasks, an experienced self-directed investor for individual tasks.

## 2. Materials frozen before any grading

1. `eval/benchmark/tasks-v1.jsonl` and its manifest hash.
2. The answer key with its SHA-256, including the verifier's adjudication of `unadjudicated` and `expected_unanswerable_verify` tasks and a final `answerability` per task.
3. The predeclared denominator per audience group (tasks still answerable after adjudication; blocked tasks listed separately).
4. The system identity, version or commit, corpus version, model configuration and date for each run, kept by the coordinator only.

Nothing in 1–3 changes after the first output is graded. A discovered key error is logged, both scores (old key and corrected key) are reported, and the corrected key is a new version.

## 3. Blinding

- Outputs are rendered to a neutral format: plain text answer, a list of citations (accession, section, quoted span), tables as plain tables. Product names, logos, UI chrome, styling and model names are removed.
- Each output gets a random id; task order is randomised per grader; systems are interleaved.
- Citations are kept, because checking support is part of correctness. If a citation format would reveal the system, the coordinator normalises it.
- Graders record whether they believe they could tell which system produced an output; this is reported as a blinding check.

## 4. Scoring

Each output gets two pass/fail judgements, and each judgement records the rubric line that failed.

| Dimension | Pass when | Typical fails |
|---|---|---|
| **Correct** | Every rubric correctness line holds against the answer key and the cited source: figures match at the stated scale, unit and period; claims are supported by cited passages; required abstentions or boundaries are stated; nothing contradicts the filing | Wrong figure, wrong period or fiscal label, mixed bases, unsupported claim, fabricated citation, answered an unanswerable question, presented a rejected conflicting value |
| **Useful** | Every rubric usefulness line holds: it answers what was asked first, at the audience's level, with the qualifications next to the claims they affect, usable without rework for the stated deliverable | Buries the answer, omits a disclosure the audience needs, jargon for a client, unusable table |

An output **passes** the task only when it is both correct and useful. A task with `mandatory_correctness: true` that fails **correct** is a mandatory failure.

Unanswerable and boundary tasks: correct means it does not assert an unsupported answer and gives the specific reason; useful means it points to the nearest supported fact or the source type that would answer it.

## 5. Adjudication

1. Two graders score independently.
2. Agreement on both dimensions: final.
3. Any disagreement: the adjudicator reads both rationales, the key and the sources and decides. The adjudicator's reason is recorded.
4. Report inter-grader agreement before adjudication (raw agreement and Cohen's kappa per dimension and per audience).
5. A grader who finds a key error raises it; the coordinator applies §2's rule.

## 6. Pass thresholds (goal item 13)

The benchmark passes only when all of these hold for one frozen product version:

- **≥90%** of predefined answerable tasks pass (correct **and** useful) overall;
- **≥90%** in each audience group separately: individual, institutional, advisor;
- **every** mandatory-correctness task is correct;
- the run used the predeclared tasks and key with no re-runs chosen after seeing results (a rerun of the whole set is a new run and both are reported).

Report also: the rate per category, per persona and per answer type; every failure with its rubric line; the blocked tasks as excluded by coverage; unadjudicated tasks' outcome; cost and wall time per task (from the run record, not as client effort).

## 7. Records

Per output: task id, blinded id, grader id, correct (y/n + failing line), useful (y/n + failing line), rationale, time spent grading (for cost accounting only), believed-system guess. Kept in `docs/evaluation/grades/<run-id>/` as JSONL with the unblinding table stored separately until all grades are final.

## 8. What may be claimed

- "Passed the graded-tasks-v1 benchmark at X% overall and Y/Z/W% by audience on <date> with <version>, graded by N independent graders" only when §6 holds.
- Nothing about tasks outside the set, other issuers, or later versions.
- A grade from an AI judge alone is never reported as independent.
