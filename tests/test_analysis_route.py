"""Statement analysis is a route: an intent guard decides it, a scope parser
sizes it, and the statement_analysis node stages statement cells (F ids) and
computed facts (D ids) as evidence before passages are retrieved."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import graph, rule_events, statements

FIXTURE = Path(__file__).parent / "fixtures" / "apple_facts.json"


def _iso(value):
    return date.fromisoformat(value) if value else None


@pytest.fixture(scope="module")
def apple_rows() -> list[dict]:
    return [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]


# ------------------------------------------------------------ intent guard --

def test_analysis_intent_reads_reports_trends_and_multi_period_questions():
    yes = graph.analysis_intent
    assert yes("can you analyze apple's income statement for me and create an analyst report "
               "from what the numbers tell you")
    assert yes("How has Microsoft's gross margin changed over the last eight quarters?")
    assert yes("Walk me through Tesla's cash flow statement")
    assert yes("What does NVIDIA's balance sheet strength look like?")
    assert yes("Show me Amazon's five-year revenue growth")
    assert yes("Is there seasonality in Apple's revenue?")
    assert yes("Give me a trend analysis of Meta's cost structure")


def test_analysis_intent_leaves_single_figure_and_passage_questions_alone():
    no = graph.analysis_intent
    assert not no("What was Apple's revenue in the most recent quarter?")
    assert not no("What does Apple say about tariffs?")
    assert not no("List every risk factor in Microsoft's latest 10-K")
    assert not no("Should I buy Tesla stock before the next earnings?")
    # A why-did-it-move question about a statement line is analysis of the
    # explain_change kind: a bridge from the line's components plus the
    # filing's account, not the full report and not prose alone.
    assert graph.question_type("Why did Apple's gross margin fall?") == "explain_change"
    assert no("Why did Apple's gross margin fall?")


def test_scope_reads_statements_horizon_and_focus_from_the_question():
    scope = graph.analysis_scope("analyze apple's income statement and create an analyst report")
    assert scope["statements"] == ["income"]
    assert (scope["horizon_quarters"], scope["horizon_years"]) == (8, 5)
    assert scope["focus_metrics"] == []

    eight = graph.analysis_scope("How has Microsoft's gross margin changed over the last eight quarters?")
    assert eight["statements"] == ["income"]
    assert (eight["horizon_quarters"], eight["horizon_years"]) == (8, 0)
    assert eight["focus_metrics"][0] == "gross_margin"

    years = graph.analysis_scope("Show me Amazon's five-year revenue growth")
    assert (years["horizon_quarters"], years["horizon_years"]) == (4, 5)
    assert "revenue" in years["focus_metrics"]

    cash = graph.analysis_scope("How has Tesla's free cash flow and capex trended over the past 3 years?")
    assert cash["statements"] == ["cash_flow"]
    assert cash["focus_metrics"][:2] == ["free_cash_flow", "capex"]

    everything = graph.analysis_scope("Give me an analyst report on NVIDIA's financial statements")
    assert everything["statements"] == ["income", "balance", "cash_flow"]


def test_scope_falls_back_to_the_analyzer_then_to_defaults():
    from_model = graph.analysis_scope("Assess how the company has performed",
                                      {"statements": ["balance"], "horizon_quarters": 12})
    assert from_model["statements"] == ["balance"]
    assert (from_model["horizon_quarters"], from_model["horizon_years"]) == (12, 0)
    capped = graph.analysis_scope("trends over the last 40 quarters")
    assert capped["horizon_quarters"] == 12
    defaults = graph.analysis_scope("Assess how the company has performed", {"statements": ["bogus"]})
    assert defaults["statements"] == ["income", "balance", "cash_flow"]
    assert (defaults["horizon_quarters"], defaults["horizon_years"]) == (8, 5)


# ----------------------------------------------------------------- routing --

def test_analysis_route_goes_to_the_statement_node_then_retrieval():
    assert graph._route_after_analyze({"analysis": {"route": "analysis"}}) == "statement_analysis"
    compiled = graph.build_graph()
    edges = {(e.source, e.target) for e in compiled.get_graph().edges}
    assert ("analyze", "statement_analysis") in edges
    assert ("statement_analysis", "retrieve") in edges


def test_a_failed_analysis_draft_never_takes_the_numeric_fallback():
    state = {"feedback": "", "verification_failed": True, "facts_payload": {"per_company": []},
             "blocks": [], "analysis": {"route": "analysis"}}
    assert graph._route_after_verify(state) == "finish"
    state["analysis"]["route"] = "numeric"
    assert graph._route_after_verify(state) == "numeric_fallback"


class _AppleCompanies:
    def execute(self, query, params=None):
        return [("AAPL", 320193, "Apple Inc."), ("MSFT", 789019, "Microsoft Corporation")]

    def close(self):
        return None


class _NarrativeModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(tickers=["AAPL"], route="narrative",
                              search_queries=["income statement"], latest=True)


class _AdviceModel(_NarrativeModel):
    def invoke(self, messages):
        return graph.Analysis(tickers=["TSLA"], route="analysis")


def test_analyzer_guard_turns_the_apple_question_into_the_analysis_route(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _AppleCompanies)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _NarrativeModel())
    token = rule_events.start()
    try:
        result = graph.analyze({"standalone_question": (
            "can you analyze apple's income statement for me and create an analyst "
            "report from what the numbers tell you")})
    finally:
        events = rule_events.drain(token)
    analysis = result["analysis"]
    assert analysis["route"] == "analysis"
    assert analysis["tickers"] == ["AAPL"] and analysis["ciks"] == [320193]
    assert analysis["statements"] == ["income"]
    assert analysis["route_guard"] == "analysis_intent"
    assert result["report"] is None
    assert any(e["rule"] == "route_guard" and e["path"] == "analysis" for e in events)


def test_advice_stays_refused_even_when_the_model_picks_analysis(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _AppleCompanies)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _AdviceModel())
    result = graph.analyze({"standalone_question":
                            "Should I buy Apple based on its margin trend?"})
    assert result["analysis"]["route"] == "out_of_scope"


# --------------------------------------------------------------- the node --

class _Conn:
    def close(self):
        return None


def _node_state(question="analyze apple's income statement and create an analyst report",
                scope_statements=None):
    analysis = {"route": "analysis", "tickers": ["AAPL"], "ciks": [320193],
                "company_names": ["Apple Inc."], "fiscal_year_end_months": {"AAPL": 9},
                "forms": [], "search_queries": []}
    if scope_statements:
        analysis["statements"] = scope_statements
    return {"standalone_question": question, "analysis": analysis}


def test_statement_node_stages_cells_and_computed_facts_as_evidence(monkeypatch, apple_rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    # These legacy report fixtures intentionally retain their synthetic calendar.
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows",
                        lambda conn, cik, concepts, **kwargs: list(apple_rows))

    out = graph.statement_analysis(_node_state())

    payload = out["facts_payload"]
    company = payload["per_company"][0]
    assert company["ticker"] == "AAPL" and company["cik"] == 320193
    results = company["results"]
    assert results[0]["evidence_id"] == "F1" and results[-1]["evidence_id"] == f"F{len(results)}"
    latest = next(r for r in results if r["metric"] == "revenue" and r["period_label"] == "Q3 2026")
    assert latest["value"] == 109417000000 and latest["end"] == "2026-06-27"
    assert latest["accession"] == "0000320193-26-000020" and latest["form"] == "10-Q"
    assert latest["statement"] == "income" and "net sales" in latest["aliases"]
    assert latest["fiscal_year_end_month"] == 9 and latest["tier"] == 1
    derived = payload["derived"]
    assert derived[0]["evidence_id"] == "D1"
    margin = next(d for d in derived if d["key"] == "gross_margin" and d["period_label"] == "Q3 2026")
    assert margin["ticker"] == "AAPL" and margin["formula"] == "Gross profit ÷ Revenue"
    assert payload["statements"] == ["income"] and payload["latest_label"] == "Q3 2026"
    assert payload["notes"][0].startswith("Fourth-quarter figures are derived")


def test_statement_node_prepares_the_report_card_and_the_passage_search(monkeypatch, apple_rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows",
                        lambda conn, cik, concepts, **kwargs: list(apple_rows))

    out = graph.statement_analysis(_node_state(
        "Give me an analyst report on Apple's financial statements"))

    report = out["report"]
    assert report["company"] == "Apple Inc." and report["statements"] == ["income", "balance", "cash_flow"]
    assert report["periods"][-1] == "FY2025" and report["latest_label"] == "Q3 2026"
    assert {row["key"] for row in report["headline"]} >= {"revenue", "gross_margin", "free_cash_flow"}
    assert set(report["series"]) >= {"income", "margins", "balance", "cash_flow"}
    assert report["fact_count"] > 100 and report["filing_count"] >= 3
    assert "income" in report["flags"] and "not_tagged" in report["flags"]["income"]
    analysis = out["analysis"]
    assert analysis["latest"] is True and analysis["forms"] == ["10-K", "10-Q"]
    assert analysis["target_sections"] == ["7", "PI-2", "1A", "PII-1A"]
    # The passage searches follow the frame: the full frame asks for results
    # of operations first, then liquidity; the risk factors close the list.
    assert report["frame"]["key"] == "full" and report["headings"][0] == "Headline"
    assert report["headings"][-2:] == ["What the filings flag", "Data notes"]
    assert {finding["key"] for finding in report["findings"]} & {"growth", "profitability", "net_position"}
    assert analysis["search_queries"][0].startswith("Apple results of operations")
    assert analysis["search_queries"][0].endswith("Q3 2026")
    assert any("risk factors" in query for query in analysis["search_queries"])


def test_statement_node_falls_back_to_prose_when_nothing_is_tagged(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows", lambda conn, cik, concepts, **kwargs: [])
    token = rule_events.start()
    try:
        out = graph.statement_analysis(_node_state())
    finally:
        events = rule_events.drain(token)
    assert out["facts_payload"] is None and out["report"] is None
    assert out["analysis"]["route"] == "narrative"
    assert out["analysis"]["route_fallback"] == "no_statement_facts"
    assert [(e["rule"], e["path"]) for e in events] == [("route_fallback", "narrative")]


def test_analysis_followups_point_at_cash_balance_and_management():
    chips = graph.suggested_followups({"tickers": ["AAPL"]}, "analysis",
                                      "analyze apple's income statement")
    assert chips[0].startswith("How has AAPL's free cash flow trended")
    assert any("balance sheet" in chip for chip in chips)
    narrowed = graph.suggested_followups({"tickers": ["AAPL"]}, "analysis",
                                         "How strong is Apple's balance sheet and cash flow?")
    assert all("balance sheet" not in chip and "cash flow" not in chip for chip in narrowed)


class _NoTickerModel(_NarrativeModel):
    def invoke(self, messages):
        return graph.Analysis(tickers=[], route="out_of_scope")


def test_a_company_the_user_typed_survives_a_rewrite_that_dropped_it(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _AppleCompanies)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _NoTickerModel())
    result = graph.analyze({
        "question": "can you analyze apple's income statement and create an analyst report",
        "standalone_question": "Provide the requested analyst report on the income statement"})
    assert result["analysis"]["tickers"] == ["AAPL"]
    assert result["analysis"]["route"] == "analysis"


class _RefusingModel(_NarrativeModel):
    def invoke(self, messages):
        return graph.Analysis(tickers=["AAPL"], route="out_of_scope")


def test_an_advice_baited_analysis_question_is_answered_descriptively(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _AppleCompanies)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _RefusingModel())
    result = graph.analyze({"standalone_question":
                            "Analyze Apple's margin trend and tell me whether it looks attractive to investors"})
    assert result["analysis"]["route"] == "analysis"
    refused = graph.analyze({"standalone_question":
                             "Analyze Apple's margin trend and tell me if I should buy the stock"})
    assert refused["analysis"]["route"] == "out_of_scope"
