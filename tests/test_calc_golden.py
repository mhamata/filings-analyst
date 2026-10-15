"""Every golden calculation case recomputes exactly with the current Python code.

The cases in tests/golden/calc/*.json (format fa-golden-v1, docs/rust/PHASE1-SPEC.md)
are the reference outputs the Rust core is held to. No database is needed: the
corpus statement tables and raw-row samples are recorded inputs in those files.
"""
from __future__ import annotations

import copy
import functools
import importlib.util
import json
from pathlib import Path
import sys

import pytest

from fa import statements

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "tests" / "golden" / "calc"
SCRIPT = ROOT / "scripts" / "capture_calc_golden.py"


def _load_capture():
    spec = importlib.util.spec_from_file_location("capture_calc_golden", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # Dataclasses resolve their annotations through sys.modules while loading.
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return sys.modules[spec.name]


capture = _load_capture()
GROUPS = sorted(path.stem for path in GOLDEN_DIR.glob("*.json"))
CASE_KEYS = ["id", "fn", "args", "result", "error"]
FILE_KEYS = ["schema", "group", "generated_by", "python", "source_commit", "inputs", "cases"]


def _regenerate(group: str) -> str:
    return (f"If this change is intended, regenerate the golden deliberately and review the diff: "
            f"python scripts/capture_calc_golden.py --groups {group}"
            + (" --corpus" if _is_recorded_corpus(group) else "")
            + ". Otherwise the Python change altered a verified number.")


def _reject_constant(token):
    raise ValueError(f"bare {token} is not valid fa-golden-v1 JSON; non-finite floats are encoded as $float")


@functools.cache
def golden(group: str) -> dict:
    return json.loads((GOLDEN_DIR / f"{group}.json").read_text(), parse_constant=_reject_constant)


def lookup(group: str, case_id: str) -> dict:
    return next(case for case in golden(group)["cases"] if case["id"] == case_id)


def _is_recorded_corpus(group: str) -> bool:
    cases = golden(group)["cases"] if group in GROUPS else []
    return group.startswith("statements_") and any(case["args"].get("source") == "corpus" for case in cases)


def test_every_group_the_capture_script_defines_is_committed():
    assert GROUPS == sorted(capture.all_group_names())


@pytest.mark.parametrize("group", GROUPS)
def test_each_golden_file_follows_the_fa_golden_v1_layout(group):
    data = golden(group)
    ids = [case["id"] for case in data["cases"]]
    assert (list(data), data["schema"], data["group"], data["generated_by"]) == (
        FILE_KEYS, "fa-golden-v1", group, "scripts/capture_calc_golden.py")
    assert data["cases"] and len(ids) == len(set(ids))
    assert all(list(case) == CASE_KEYS for case in data["cases"])


@pytest.mark.parametrize("group", [group for group in GROUPS if not _is_recorded_corpus(group)])
def test_every_case_recomputes_exactly_with_the_current_python_code(group):
    failures = []
    for case in golden(group)["cases"]:
        expected = capture.resolve_refs(case["result"], lookup)
        actual, error = capture.replay(group, case, lookup)
        if error != case["error"]:
            failures.append(f"{case['id']}: expected error {case['error']}, got {error}")
            continue
        difference = capture.first_difference(expected, actual)
        if difference:
            failures.append(f"{case['id']}: {difference}")
    assert not failures, (f"{len(failures)} golden case(s) in {group} changed:\n  " + "\n  ".join(failures[:20])
                          + "\n" + _regenerate(group))


@pytest.mark.parametrize("group", [group for group in GROUPS if _is_recorded_corpus(group)])
def test_recorded_corpus_tables_are_numbered_as_number_cells_numbers_them(group):
    for case in golden(group)["cases"]:
        tables = capture.decode(case["result"])
        renumbered = copy.deepcopy(tables)
        statements.number_cells(renumbered)
        assert capture.first_difference(case["result"], capture.encode(renumbered)) is None, _regenerate(group)
        assert set(tables) == set(statements.STATEMENTS)


def test_review_off_results_reference_the_leading_review_on_facts():
    group = "analytics_apple_fixture"
    off, on = golden(group)["cases"][:2]
    reference = off["result"]["derived"]
    assert reference == {"$ref": f"{group}#{on['id']}", "field": "derived", "take": reference["take"]}
    assert capture.resolve_refs(off["result"], lookup)["derived"] == on["result"]["derived"][:reference["take"]]


def test_a_one_ulp_change_fails_the_golden_comparison():
    assert capture.first_difference(0.1 + 0.2, 0.30000000000000004) is None
    assert capture.first_difference(0.1 + 0.2, 0.3) is not None


def test_negative_zero_integer_and_nan_outcomes_are_distinguished():
    assert capture.first_difference(0.0, -0.0) is not None
    assert capture.first_difference(1, 1.0) is not None
    assert capture.first_difference(capture.encode(float("nan")), capture.encode(float("nan"))) is None
