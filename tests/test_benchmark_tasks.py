"""The representative benchmark (goal item 13) is a versioned, machine-checked task set.

These tests read only checked-in files: no database, network or model call.
"""
from __future__ import annotations

import copy
import json
from collections import Counter
from pathlib import Path

import pytest

from eval.benchmark_tasks import (
    BOUNDED_SLICE_LINKS,
    INVENTORY_PATH,
    REPO_ROOT,
    SCHEMA_PATH,
    TASKS_PATH,
    extract_tasks,
    load_benchmark_tasks,
    load_schema,
    schema_errors,
    serialize_tasks,
)
from eval.datasets import DatasetValidationError, file_sha256

AUDIENCES = ("individual", "institutional", "advisor")
# Recorded inventory field -> benchmark row field, for values copied verbatim.
VERBATIM_FIELDS = {
    "id": "id",
    "status": "recorded_status",
    "primary_issuer": "primary_issuer",
    "other_issuer": "other_issuer",
    "audience": "audience",
    "workflow": "workflow",
    "prompt": "task_text",
    "deliverable": "deliverable",
    "answerability": "answerability_note",
    "independent_grades": "independent_grades",
    "manual_baseline_seconds": "manual_baseline_seconds",
    "product_completion_seconds": "product_completion_seconds",
}


@pytest.fixture(scope="module")
def tasks() -> list[dict]:
    return load_benchmark_tasks()


@pytest.fixture(scope="module")
def matrix() -> dict:
    return json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))["prospective_matrix"]


def _write_rows(path: Path, rows: list[dict]) -> None:
    path.write_text(serialize_tasks(rows), encoding="utf-8")


# --- extraction fidelity ---------------------------------------------------

def test_task_file_re_extracts_byte_for_byte_from_the_baseline_inventory():
    assert TASKS_PATH.read_text(encoding="utf-8") == serialize_tasks(extract_tasks()), (
        "eval/benchmark_tasks_v1.jsonl no longer matches a fresh extraction. "
        "Review the change, then run `python -m eval.benchmark_tasks` deliberately.")


@pytest.mark.parametrize("recorded_field,row_field", sorted(VERBATIM_FIELDS.items()))
def test_recorded_task_values_are_carried_over_verbatim(tasks, matrix, recorded_field, row_field):
    assert [row[row_field] for row in tasks] == [
        task[recorded_field] for task in matrix["tasks"]]


def test_period_requirement_is_carried_over_verbatim(tasks, matrix):
    assert [row["period_slots"]["requirement"] for row in tasks] == [
        task["period_requirement"] for task in matrix["tasks"]]


def test_issuer_period_slots_are_copied_from_the_issuer_record(tasks, matrix):
    recorded = {candidate["ticker"]: candidate for candidate in matrix["issuer_candidates"]}
    mismatched = [
        (row["id"], slot["issuer"])
        for row in tasks for slot in row["period_slots"]["issuer_slots"]
        if any(slot[field] != recorded[slot["issuer"]][field] for field in (
            "observed_quarter_source_slots", "annual_source_slots", "period_gate"))
    ]
    assert mismatched == []


def test_tasks_keep_the_source_order(tasks):
    assert [row["provenance"]["json_pointer"] for row in tasks] == [
        f"/prospective_matrix/tasks/{index}" for index in range(len(tasks))]


def test_issuers_list_the_primary_issuer_then_any_peer(tasks):
    assert all(
        row["issuers"] == [row["primary_issuer"]] + (
            [row["other_issuer"]] if row["other_issuer"] else [])
        for row in tasks)


# --- coverage of the goal-item-13 standard ---------------------------------

def test_the_benchmark_has_one_hundred_tasks(tasks):
    assert len(tasks) == 100


def test_the_benchmark_spans_at_least_twenty_distinct_issuers(tasks):
    assert len({issuer for row in tasks for issuer in row["issuers"]}) >= 20


@pytest.mark.parametrize("audience", AUDIENCES)
def test_each_audience_has_at_least_twenty_tasks(tasks, audience):
    assert sum(row["audience"] == audience for row in tasks) >= 20


def test_audience_counts_match_the_recorded_matrix(tasks, matrix):
    # Recorded 2026-09-08: individual 30, institutional 40, advisor 30.
    assert dict(Counter(row["audience"] for row in tasks)) == matrix["audience_counts"]


def test_task_ids_are_unique(tasks):
    assert len({row["id"] for row in tasks}) == len(tasks)


def test_every_task_is_tagged_with_benchmark_version_v1(tasks):
    assert {row["benchmark_version"] for row in tasks} == {"v1"}


# --- schema ----------------------------------------------------------------

def test_every_task_validates_against_the_json_schema(tasks):
    schema = load_schema()
    assert {row["id"]: schema_errors(row, schema) for row in tasks
            if schema_errors(row, schema)} == {}


def test_the_built_in_validator_agrees_with_the_reference_json_schema_validator(tasks):
    jsonschema = pytest.importorskip("jsonschema")  # dev-only dependency
    schema = load_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema)
    probes = copy.deepcopy(tasks)
    probes[0]["readiness"] = "frozen"
    probes[1]["manual_baseline_seconds"] = -1
    probes[2]["answerability"] = "probably"
    probes[3]["unexpected"] = True
    assert [bool(schema_errors(row, schema)) for row in probes] == [
        any(True for _ in validator.iter_errors(row)) for row in probes]


def test_the_schema_rejects_keywords_the_built_in_validator_cannot_enforce():
    with pytest.raises(DatasetValidationError, match="unsupported keywords: format"):
        schema_errors("2026-09-08", {"type": "string", "format": "date"})


# --- readiness, packs and invented values -----------------------------------

def test_no_task_is_beyond_draft_without_both_a_source_pack_and_a_rubric(tasks):
    assert [row["id"] for row in tasks if row["readiness"] != "draft"
            and not (row["source_pack_id"] and row["rubric_id"])] == []


def test_no_task_is_marked_as_a_whole_task_freeze(tasks):
    assert [row["id"] for row in tasks if row["readiness"] == "frozen"] == []


def test_only_the_gold_and_hpe_tasks_link_source_packs(tasks):
    assert sorted(row["id"] for row in tasks if row["source_pack_id"]) == [
        "PROPOSED-GOLD-02", "PROPOSED-HPE-02"]


@pytest.mark.parametrize("task_id", sorted(BOUNDED_SLICE_LINKS))
def test_linked_packs_cover_a_bounded_slice_not_the_whole_task(tasks, task_id):
    row = next(row for row in tasks if row["id"] == task_id)
    assert (row["source_pack_coverage"], row["readiness"]) == (
        "bounded_slice", "bounded_slice_frozen")


@pytest.mark.parametrize("task_id", sorted(BOUNDED_SLICE_LINKS))
def test_linked_pack_id_is_the_id_recorded_in_the_pack_file(tasks, task_id):
    row = next(row for row in tasks if row["id"] == task_id)
    pack = json.loads((REPO_ROOT / row["bounded_slice"]["source_pack_path"]).read_text(
        encoding="utf-8"))
    assert row["source_pack_id"] == pack["id"]


@pytest.mark.parametrize("task_id", sorted(BOUNDED_SLICE_LINKS))
def test_linked_pack_and_rubric_files_are_unchanged_since_extraction(tasks, task_id):
    linked = next(row for row in tasks if row["id"] == task_id)["bounded_slice"]
    assert (
        file_sha256(REPO_ROOT / linked["source_pack_path"]),
        file_sha256(REPO_ROOT / linked["rubric_path"]),
    ) == (linked["source_pack_sha256"], linked["rubric_sha256"])


def test_no_task_records_an_invented_manual_baseline(tasks):
    assert [row["id"] for row in tasks if row["manual_baseline_seconds"] is not None] == []


def test_answerability_stays_unadjudicated_until_a_value_is_recorded(tasks):
    assert {row["answerability"] for row in tasks} == {"unadjudicated"}


# --- the loader and extractor fail closed ----------------------------------

def test_loader_rejects_a_task_marked_ready_without_a_rubric(tasks, tmp_path):
    row = copy.deepcopy(next(row for row in tasks if row["id"] == "PROPOSED-GOLD-02"))
    row["rubric_id"] = None
    path = tmp_path / "tasks.jsonl"
    _write_rows(path, [row | {"position": 1}])

    with pytest.raises(DatasetValidationError, match="rubric_id: expected type string"):
        load_benchmark_tasks(path, schema_path=SCHEMA_PATH)


def test_loader_rejects_duplicate_task_ids(tasks, tmp_path):
    path = tmp_path / "tasks.jsonl"
    _write_rows(path, [tasks[0], tasks[0] | {"position": 2}])

    with pytest.raises(DatasetValidationError, match="duplicate id 'PROPOSED-AAPL-01'"):
        load_benchmark_tasks(path, schema_path=SCHEMA_PATH)


def test_loader_rejects_rows_out_of_source_order(tasks, tmp_path):
    path = tmp_path / "tasks.jsonl"
    _write_rows(path, [tasks[1], tasks[0]])

    with pytest.raises(DatasetValidationError, match="breaks source order"):
        load_benchmark_tasks(path, schema_path=SCHEMA_PATH)


def test_loader_rejects_a_recorded_manual_baseline_below_zero(tasks, tmp_path):
    path = tmp_path / "tasks.jsonl"
    _write_rows(path, [tasks[0] | {"manual_baseline_seconds": -5}])

    with pytest.raises(DatasetValidationError, match="below minimum 0"):
        load_benchmark_tasks(path, schema_path=SCHEMA_PATH)


def _inventory_copy(tmp_path: Path, mutate) -> Path:
    inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    mutate(inventory["prospective_matrix"]["tasks"])
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps(inventory), encoding="utf-8")
    return path


def test_extraction_refuses_to_guess_an_adjudicated_answerability(tmp_path):
    def mark_answerable(recorded_tasks):
        recorded_tasks[0]["answerability"] = "Answerable from the frozen pack."

    with pytest.raises(DatasetValidationError, match="record the adjudicated value explicitly"):
        extract_tasks(_inventory_copy(tmp_path, mark_answerable), repo_root=REPO_ROOT)


def test_extraction_refuses_a_recorded_field_it_does_not_map(tmp_path):
    def add_field(recorded_tasks):
        recorded_tasks[0]["expected_observations"] = []

    with pytest.raises(DatasetValidationError, match="expected_observations"):
        extract_tasks(_inventory_copy(tmp_path, add_field), repo_root=REPO_ROOT)
