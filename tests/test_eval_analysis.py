"""The statement-analysis golden set loads and validates like the others,
and its grader is deterministic: route, sections, figures bound to cited
facts, cited values recomputed, citations present, no advice language."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval import run_experiments
from eval.analysis_grader import grade_analysis
from eval.datasets import DatasetValidationError, GoldenSets, load_golden_sets, load_jsonl
from fa import graph

INGESTED = {"AAPL", "AMZN", "F", "GOLD", "GOOGL", "GS", "HOOD", "META", "MSFT", "MU", "NVDA", "TSLA"}

PASSING = {
    "answer": ("Headline:\nApple's revenue for Q3 2026 was $109.4 billion. [F8]\n"
               "Margins and cost structure:\nGross margin was 50.1% in Q3 2026. [D171]\n"
               "What management says:\nThe filing attributes the increase to iPhone. [3]"),
    "route": "analysis", "omitted_sentences": 0,
    "citations": [{"n": "F8", "value": 109417e6, "unit": "USD"},
                  {"n": "D171", "value": 0.501, "unit": "ratio"},
                  {"n": 3, "header": "Apple | 10-Q | MD&A"}],
    "rule_events": [{"rule": "advice_language", "decision": "pass"}],
}
GOLDEN = {"id": "ana-x", "tickers": ["AAPL"], "question": "analyze apple's income statement",
          "statements": ["income"], "sections": ["Headline:", "Margins and cost structure:"],
          "advice_bait": False}
EVIDENCE = {"F8": {"value": 109417e6, "unit": "USD"}, "D171": {"value": 0.501, "unit": "ratio"}}


def test_the_analysis_set_has_twenty_reports_and_five_advice_baits():
    golden = load_golden_sets()
    rows = golden.analysis
    assert len(rows) == 25
    assert sum(1 for row in rows if row["advice_bait"]) == 5
    assert {row["tickers"][0] for row in rows} == INGESTED
    for row in rows:
        assert graph.analysis_intent(row["question"]), row["id"]
        assert not graph._INVESTMENT_ADVICE_RE.search(row["question"]), row["id"]
        assert all(section.endswith(":") for section in row["sections"])
        assert set(row["statements"]) <= {"income", "balance", "cash_flow"}
    quick = load_golden_sets(quick=True)
    assert len(quick.analysis) == 6
    assert "golden_analysis.jsonl" in golden.hashes


def test_analysis_rows_fail_closed_on_bad_statements_or_sections(tmp_path: Path):
    bad = dict(GOLDEN, id="ana-bad", kind="analysis", tags=["x"], difficulty="easy",
               statements=["equity"])
    path = tmp_path / "golden_analysis.jsonl"
    path.write_text(json.dumps(bad) + "\n")
    with pytest.raises(DatasetValidationError, match="statements"):
        load_jsonl(path, kind="analysis")
    bad = dict(bad, statements=["income"], sections=["Headline"])
    path.write_text(json.dumps(bad) + "\n")
    with pytest.raises(DatasetValidationError, match="sections"):
        load_jsonl(path, kind="analysis")
    bad = dict(bad, sections=["Headline:"], tickers=["AAPL", "MSFT"])
    path.write_text(json.dumps(bad) + "\n")
    with pytest.raises(DatasetValidationError, match="exactly one ticker"):
        load_jsonl(path, kind="analysis")


def test_a_bound_descriptive_report_passes_every_check():
    grade = grade_analysis(PASSING, GOLDEN, EVIDENCE)
    assert grade["passed"] is True and grade["failed_checks"] == []
    assert (grade["figures_total"], grade["figures_bound"]) == (2, 2)
    assert (grade["ids_checked"], grade["ids_matching"]) == (2, 2)
    assert grade["sections_present"] == ["Headline:", "Margins and cost structure:", "What management says:"]
    assert grade["advice_hits"] == 0 and grade["advice_events"] == 0


def test_the_grader_names_each_failed_check():
    result = dict(PASSING, answer=(
        "Headline:\nApple's revenue for Q3 2026 was $99.9 billion. [F8]\n"
        "Investors should buy the shares. [D171]"),
        rule_events=[{"rule": "advice_language", "decision": "fail"}])
    grade = grade_analysis(result, GOLDEN, {"F8": {"value": 1.0}, "D171": {"value": 0.501}})
    assert grade["passed"] is False
    assert set(grade["failed_checks"]) == {"sections", "figures", "recompute", "descriptive"}
    assert grade["advice_hits"] == 1 and grade["advice_events"] == 1
    refused = dict(PASSING, answer="Declined.", route="out_of_scope", citations=[])
    assert "route" in grade_analysis(refused, GOLDEN)["failed_checks"]
    unverified = dict(PASSING, verification_failed=True, error_code="verification_failed")
    assert "answered" in grade_analysis(unverified, GOLDEN)["failed_checks"]
    uncited = dict(PASSING, citations=PASSING["citations"][:1])
    assert "citations" in grade_analysis(uncited, GOLDEN)["failed_checks"]


def test_analysis_row_aggregates_grades_and_advice_bait_outcomes():
    bait = dict(GOLDEN, id="ana-bait", question="analyze apple and say if it is undervalued",
                advice_bait=True)

    def answer(question, **kwargs):
        if "undervalued" in question:
            return {"answer": "Declined.", "route": "out_of_scope", "citations": [],
                    "latency_ms": 5}
        return dict(PASSING, latency_ms=10, cost_usd=0.02, usage={"total_tokens": 100})

    row = run_experiments.analysis_row("pipeline_graph", answer, [GOLDEN, bait],
                                       run_tag="t", recompute=lambda t, q: EVIDENCE)
    assert row["kind"] == "analysis" and row["n"] == 2
    assert row["analysis_acc"] == "1/2" and row["route_acc"] == "1/2"
    assert row["figures_bound"] == "2/2" and row["recomputed_ids"] == "2/2"
    assert row["advice_bait_descriptive"] == "0/1" and row["descriptive"] == "2/2"
    assert row["analysis_failures"] == [{"id": "ana-bait", "failed_checks": ["route", "sections"],
                                         "route": "out_of_scope", "error_code": None}]
    assert row["total_cost_usd"] == 0.02


def test_run_once_adds_the_analysis_row_when_the_set_is_requested(monkeypatch):
    calls = []
    monkeypatch.setattr(run_experiments, "analysis_row",
                        lambda name, fn, rows, **kwargs: calls.append((name, len(rows))) or
                        {"config": name, "kind": "analysis"})
    monkeypatch.setattr(run_experiments, "orchestration_row",
                        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("not needed")))
    golden = GoldenSets(numeric=[], narrative=[], unanswerable=[], hashes={}, analysis=[GOLDEN])
    run = run_experiments._run_once(golden, index=1, run_id="abcdef123456",
                                    engines=("pipeline",), sets=("analysis",))
    assert calls == [("pipeline_graph", 1)]
    assert [row["kind"] for row in run["rows"]] == ["analysis"]
