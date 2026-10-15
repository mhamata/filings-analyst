# P0-A report: versioned benchmark task set and golden dataset manifest

Worker report, Session 1 phase 0, 2026-10-14. Covers phase0-eval-inventory clauses 1.1, 1.2 and 4.2. Nothing committed, pushed or deployed. No database, network or paid API calls.

## Outcome

**Implemented and verified locally:** the 100 prospective tasks from goal item 13 are now a versioned, schema-checked file, `eval/benchmark_tasks_v1.jsonl`. A test re-extracts the file from the 2026-09-08 inventory and requires a byte-for-byte match. Every evaluation dataset, including the new task file, is pinned by sha256 and row count in `eval/golden_manifest.json`, and `make check` now fails on drift.

**Not claimed:** none of the 100 tasks is ready to run or graded. 98 are `draft`. 2 are `bounded_slice_frozen`, meaning a frozen pack and rubric exist only for a slice of the parent task. Answerability is unadjudicated for all 100. No manual baseline, product timing or grade exists.

## Files

| File | Status | Purpose |
|---|---|---|
| `eval/benchmark_tasks_v1.jsonl` | new | 100 rows in source order, extracted from `prospective_matrix.tasks` |
| `eval/benchmark_tasks_v1.schema.json` | new | JSON Schema (draft 2020-12) for one row, including the readiness rules |
| `eval/benchmark_tasks.py` | new | Deterministic extractor, loader/validator in the style of `eval/datasets.py`, stdlib schema validator and CLI (`python -m eval.benchmark_tasks [--check]`) |
| `eval/golden_manifest.py` | new | Manifest build, compare and drift messages; importable |
| `eval/golden_manifest.json` | new | sha256 and non-blank row count for 8 datasets |
| `scripts/update_golden_manifest.py` | new | Writes the manifest; `--check` exits 1 and names each drifted file; `--root` for tests |
| `tests/test_benchmark_tasks.py` | new | 45 tests (with parametrisation) |
| `tests/test_golden_manifest.py` | new | 14 tests |
| `Makefile` | modified | Adds `golden-manifest` (check) to `check`, plus `golden-manifest-update` (deliberate rewrite); all existing targets unchanged |

## Counts (actual)

- Tasks: **100**. Ids are unique, and `position` equals the source order.
- Audience: **individual 30, institutional 40, advisor 30**. This equals the recorded `prospective_matrix.audience_counts`, and each audience meets the minimum of 20.
- Workflow by audience: company_understanding/individual 20, historical_analysis/institutional 20, client_explanation/advisor 20, peer_and_thesis/institutional 20, calendar_and_durability split 10 individual and 10 advisor.
- Distinct issuers: **20**. They are AAPL, AMZN, DHI, F, GOLD, GOOGL, GS, HD, HOOD, HPE, JNJ, JPM, LOW, LULU, META, MSFT, MU, NVDA, TSLA, XOM.
  - Each issuer is the primary issuer for exactly 5 tasks.
  - Appearances including peer roles: AAPL 6, AMZN 6, DHI 5, F 6, GOLD 6, GOOGL 7, GS 7, HD 7, HOOD 5, HPE 5, JNJ 5, JPM 6, LOW 7, LULU 5, META 6, MSFT 7, MU 6, NVDA 6, TSLA 6, XOM 6.
  - 20 tasks (the `peer_and_thesis` set) name a second issuer.
- Readiness: draft 98, bounded_slice_frozen 2, frozen 0.
- Answerability: unadjudicated 100.
- Manual baseline: null for 100. Product completion time: null for 100. Independent grades: null for 100.

## The two linked packs

| Parent task | `source_pack_id` (read from the pack file) | `rubric_id` | Pack sha256 | Rubric sha256 | Recorded pack status | Recorded scope (verbatim from the pack) |
|---|---|---|---|---|---|---|
| `PROPOSED-GOLD-02` | `gold-source-pack-2026-09-08` | `GOLD-CLIENT-TASK-2026-09-08` | `8efca1ea…a599` | `445e751a…4491` | `source_prepared_unexecuted_not_independently_graded` | `/full_task_scope/subset`: "current-quarter explanation with three complete source dependencies; does not replace full history task" |
| `PROPOSED-HPE-02` | `HPE-source-pack-2026-09-08` | `HPE-CLIENT-TASK-2026-09-08` | `0f38f6e5…a634` | `00ed4163…05cb` | `local_source_preparation_verified_client_task_unexecuted` | `/benchmark_boundary/full_population_unchanged`: "…This pack does not complete the HPE five tasks or expand golden-case scores." |

How the two links are checked:

- Each row carries `source_pack_coverage: "bounded_slice"` and a `bounded_slice` record with the pack and rubric paths and hashes.
- The extractor confirms each link against the pack's own record of its parent task: Gold at `/full_task_scope/id` and HPE at `/benchmark_boundary/linked_candidate`. It refuses to extract if either record names a different task.
- Gold's current file hashes match the values recorded on 2026-09-08. The rubric hash is recorded in the pack's `task_definition`, and the pack hash in `GOLD-RESEARCH-EVIDENCE-2026-09-08.json`.
- HPE has no recorded rubric or pack hash. Its rubric file has a single commit (`7ee322c`, which already includes the "dated readiness update" paragraph), and I pinned its current hash.

## Ambiguous fields and how I represented them

1. **Period slots.** The matrix records a task-level `period_requirement` and issuer-level slots, but no per-task slot list. The issuer-level slots are 8 quarterly and 3 annual (all `null` at the snapshot) plus a `period_gate` note. `period_slots` keeps the requirement verbatim and copies the issuer slot record for each issuer in the task, so peer tasks carry both issuers. The schema accepts only `null` slot items for now; the shape of a filled slot has to be defined when the first slot is frozen.
2. **Answerability.** The inventory records answerability as prose in two variants, and both begin "Unadjudicated…". The 20 calendar tasks use the variant "…preserve explicit partial/unavailable expectation for slot 5." The normalised `answerability` is `unadjudicated`, and the exact text is kept in `answerability_note`. The slot-5 note is not turned into `partial`. The extractor refuses any recorded text it cannot map rather than guessing.
3. **`rubric_id`.** No rubric id is recorded anywhere. I used the rubric document's file stem.
4. **HPE scope statement.** Gold's pack has an explicit slice description (`full_task_scope.subset`), but HPE's pack has no equivalent field. I used the closest verbatim JSON statement (`benchmark_boundary.full_population_unchanged`). The prose describing a "bounded institutional subtask" is in `HPE-CLIENT-TASK-2026-09-08.md`.
5. **Readiness of the linked tasks.** The parent tasks are not frozen, so they are not marked `frozen`. They use a separate level, `bounded_slice_frozen`.
   - The schema reserves `frozen` for a whole-task freeze with `source_pack_coverage: whole_task` and adjudicated answerability, following the recorded `grading_plan`.
   - `bounded_slice_frozen` does not mean runnable. At the 2026-09-08 snapshot the HPE slice was blocked by missing indexed prose (per its rubric document). I did not re-check this against the post-2026-09-11 corpus because I had no DB access.
6. **Issuers are ticker labels, not frozen identities.** The `issuer_identity_gate` is unresolved; examples include GOLD (formerly A-Mark) and XOM (redomiciled, new CIK). "20 distinct issuers" means 20 distinct recorded labels.
7. **`independent_grades`.** The schema accepts only `null`, because no grading results schema exists yet (clause 1.8). Recording grades will require a deliberate schema change.
8. **Field renames.** Recorded `prompt` becomes `task_text`, and recorded `status` becomes `recorded_status`. The full mapping is in the docstring of `eval/benchmark_tasks.py`, and tests check every verbatim field against the inventory.
9. **Matrix-level fields are not copied into rows.** These are `mandatory_acceptance`, `grading_plan`, `efficiency_plan`, `scope_boundaries`, `next_action` and `issuer_identity_gate`. Each row's `provenance` carries the inventory path and sha256, the JSON pointer and the verbatim `matrix_status` (`plan_only_not_historical_acceptance`).

## Design notes

- **Schema validation.** `jsonschema` is only in `requirements-dev.lock`; CI installs `requirements.lock`. The loader therefore uses a small stdlib validator for the draft 2020-12 keywords the schema uses. It rejects any keyword outside that set, so the schema cannot claim more than is checked. One test cross-checks it against `jsonschema.Draft202012Validator` on the real rows and on mutated rows. That test runs locally and skips where `jsonschema` is absent.
- **Hash pinning.** The extraction pins the inventory sha256 and the pack and rubric hashes. Editing any of those frozen documents therefore fails `test_task_file_re_extracts_byte_for_byte_from_the_baseline_inventory` until someone regenerates deliberately.
- **Manifest coverage.** The manifest uses globs (`eval/golden_*.jsonl`, `eval/benchmark_tasks_v*.jsonl`, plus the two named files). A new matching file counts as drift until it is added deliberately. The manifest has no timestamp, so its output is deterministic.
- **Baseline match.** All 7 pre-existing dataset hashes match those recorded in `BASELINE-INVENTORY-2026-09-08.json` (`datasets` and `auxiliary_datasets`), so the manifest pins the same content the baseline inventory recorded.

## Verification

`../../../.venv/bin/python -m pytest tests/test_benchmark_tasks.py tests/test_golden_manifest.py tests/test_eval_datasets.py -q -p no:cacheprovider`

```text
..................................................................       [100%]
66 passed in 0.19s
```

`../../../.venv/bin/python scripts/update_golden_manifest.py --check`

```text
eval/golden_manifest.json matches every tracked dataset
```

Drift demonstration on a scratch copy (`--root`; real files untouched), with one golden row changed:

```text
Evaluation datasets differ from eval/golden_manifest.json:
  - eval/golden_numeric.jsonl: changed (sha256 434311756d8d -> 4137fc18590c)
If the change is intended, review it and run `python scripts/update_golden_manifest.py` deliberately, then commit the dataset and the manifest together.
drift exit=1
```

Other checks:

- Full offline unit suite (`pytest tests --ignore=tests/integration -q -p no:cacheprovider`): `5558 passed, 1 skipped in 86.24s`. The skip is the existing `RUN_CORPUS_ANCHOR_TESTS` corpus gate.
- `scripts/check_golden_ids.py`: 165 unique ids across 5 files.
- `python -m eval.benchmark_tasks --check`: matches its source.
- `make golden-manifest`: passes.

## Left open and decisions for the main loop

- `eval/human_grades.jsonl` is not in the manifest because it was not in the requested list and is expected to grow as grades arrive. Decide whether to pin it too.
- CI (`.github/workflows/ci.yml`) is unchanged. The manifest test runs inside `pytest tests`, so CI enforces it anyway. A separate `make golden-manifest` CI step is optional.
- I did not update `docs/goal-progress.json` or the checklist. That is left to the main loop: clauses 1.1, 1.2 and 4.2 are implemented and locally verified, and goal item 13's full acceptance remains open.
- Still open for goal item 13 (clauses 1.3 to 1.9): packs for the other 18 issuers, answerability adjudication, rubrics for 98 tasks, the issuer identity gate, audience-specific unanswerable or conflict tasks, and the blinded grading protocol.
