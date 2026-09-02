"""Fixes found by the first full benchmark: explicit periods settle scoping,
JSON drafts that hit the cap fall back to prose, document phrases are not
metrics, honest absence answers count, and Decimal facts still get logged."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

from eval import run_experiments
from fa import graph, pipeline


def test_an_explicit_period_end_is_not_rejudged_on_the_fiscal_calendar():
    fact = {"end": "2025-04-27", "ticker": "NVDA", "fiscal_year_end_month": 1}
    analysis = {"period_end": "2025-04-27", "fiscal_year": 2025,
                "fiscal_year_end_months": {"NVDA": 1}}

    assert graph._fact_satisfies_question(fact, analysis) is True
    assert graph._fact_satisfies_question(dict(fact, end="2025-01-26"), analysis) is False


def test_a_bare_year_hint_is_a_calendar_year_unless_the_question_says_fiscal():
    results = [{"end": "2025-09-30", "ticker": "MSFT"}, {"end": "2025-03-31", "ticker": "MSFT"},
               {"end": "2024-12-31", "ticker": "MSFT"}]
    calendar = graph._scope_fact_results(results, {
        "fiscal_year": 2025, "fiscal_year_end_months": {"MSFT": 6}, "fiscal_year_is_fiscal": False})
    fiscal = graph._scope_fact_results(results, {
        "fiscal_year": 2025, "fiscal_year_end_months": {"MSFT": 6}, "fiscal_year_is_fiscal": True})

    assert [r["end"] for r in calendar] == ["2025-09-30", "2025-03-31"]
    assert [r["end"] for r in fiscal] == ["2025-03-31", "2024-12-31"]


class LengthFinishReasonError(Exception):
    pass


def test_a_json_draft_that_hits_the_cap_falls_back_to_prose(monkeypatch):
    calls = []

    class Model:
        def bind(self, **kwargs):
            calls.append(("bind", kwargs))
            return self

        def invoke(self, messages):
            calls.append(("invoke", messages[0]["content"][:20]))
            if len([c for c in calls if c[0] == "invoke"]) == 1:
                raise LengthFinishReasonError("length limit reached")
            return SimpleNamespace(content="Apple lists tariff risks. [1]")

    monkeypatch.setattr(graph, "_model", lambda fast=False: Model())
    monkeypatch.setattr(graph, "settings", replace(graph.settings, structured_generation=True))

    result = graph.generate({"standalone_question": "risks?", "analysis": {},
                             "facts_payload": None,
                             "blocks": [{"n": 1, "header": "h", "text": "Tariffs."}]})

    assert result == {"draft": "Apple lists tariff risks. [1]", "draft_quotes": {}}
    assert sum(1 for c in calls if c[0] == "invoke") == 2


def test_the_earnings_release_is_a_document_not_a_metric():
    block = {"n": 3, "cik": 789019, "ticker": "MSFT", "company": "MICROSOFT CORP",
             "form": "8-K", "period_end": "2026-06-30", "fiscal_year_end_month": 6,
             "header": "MICROSOFT CORP | 8-K | PR-11",
             "text": "Azure and other cloud services revenue growth of 43% in the quarter."}
    sentence = ("Microsoft reported Azure and other cloud services revenue growth of 43% "
                "in its latest earnings release. [3]")

    assert graph._context_supports_claim("43%", sentence, [block]) is True


def test_grounded_absence_counts_as_abstaining_only_with_citations():
    honest = {"route": "narrative", "error_code": None,
              "answer": "Apple did not disclose how many Vision Pro units it sold. [1]",
              "citations": [{"n": 1}]}
    uncited = dict(honest, citations=[])
    assert run_experiments.grounded_absence(honest) is True
    assert run_experiments._unanswerable_match(honest, {"expected": "abstain"}) is True
    assert run_experiments._unanswerable_match(honest, {"expected": "refuse"}) is False
    assert run_experiments._unanswerable_match(uncited, {"expected": "abstain"}) is False


def test_query_log_json_accepts_decimal_derivation_inputs():
    encoded = pipeline._json_for_log({"derivation_sources": [{"value": Decimal("102500000000")}]})
    assert "102500000000" in encoded
