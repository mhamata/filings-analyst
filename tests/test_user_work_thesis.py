"""The server thesis grader equals the browser's gradeCheck (W4 parity)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from fa.user_work import thesis

# The shared fixture lives with the web tests: vitest may only read files under web/.
PARITY = json.loads((Path(__file__).resolve().parents[1] / "web" / "tests" / "fixtures" / "user_work" / "thesis-parity.json")
                    .read_text(encoding="utf-8"))
CASES = PARITY["cases"]


def _metrics(case: dict) -> dict | None:
    return PARITY["metrics"][case["metrics"]] if case["metrics"] else None


@pytest.mark.parametrize("case", CASES, ids=[f"{case['metrics']}-{case['check']['id']}" for case in CASES])
def test_grades_each_shared_fixture_case_exactly_as_the_browser(case):
    grade = thesis.grade_check(case["check"], _metrics(case))
    assert {"state": grade.state, "text": grade.text, "evidenceId": grade.evidence_id, "period": grade.period} == case["expected"]


def test_the_fixture_covers_every_browser_state():
    assert {case["expected"]["state"] for case in CASES} == {"met", "missed", "na", "pend"}


@pytest.mark.parametrize(("value", "shown"), [(1.125, "1.13"), (-0.125, "-0.13"), (-0.001, "-0.00"), (-0.0, "0.00"),
                                              (0.0005 * 100, "0.05"), (2.675, "2.67"), (1e21, "1e+21")])
def test_formats_numbers_like_javascript_to_fixed(value, shown):
    assert thesis.js_to_fixed(value, 2) == shown.replace("1e+21", repr(1e21))


def test_maps_browser_states_to_server_verdicts():
    assert thesis.VERDICT == {"met": "met", "missed": "missed", "na": "cannot_grade", "pend": "cannot_grade"}


def test_a_graded_result_names_the_filing_behind_a_derived_value():
    check = {"id": "rev", "metric": "revenue_yoy", "op": ">=", "threshold": 5}
    result = thesis.check_result(check, PARITY["metrics"]["base"])
    assert {key: result[key] for key in ("verdict", "evidence_id", "accession", "form", "filed_at", "period_end", "value", "unit")} == {
        "verdict": "met", "evidence_id": "DR", "accession": "0000320193-26-000070", "form": "10-Q",
        "filed_at": "2026-08-01", "period_end": "2026-06-27", "value": 0.0592, "unit": "ratio"}


def test_a_consensus_check_names_its_missing_source():
    result = thesis.check_result({"id": "c", "metric": "eps_vs_consensus", "op": ">=", "threshold": 0}, PARITY["metrics"]["base"])
    assert (result["verdict"], result["reason"]) == ("cannot_grade", "Cannot grade: source not available (consensus estimates (provider access pending, gate G3)).")


def test_unloadable_metrics_say_why_the_check_cannot_be_graded():
    result = thesis.check_result({"id": "r", "metric": "revenue_yoy", "op": ">=", "threshold": 0}, None, "statements timed out")
    assert (result["verdict"], result["reason"]) == ("cannot_grade", "Cannot grade: the filed metrics could not be loaded (statements timed out)")
