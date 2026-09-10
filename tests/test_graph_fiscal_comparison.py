"""A shared SEC frame does not override the requested exact issuer period."""
from datetime import date

import pytest

from fa import graph


def identity(year, quarter):
    return {"fiscal_year": year, "fiscal_quarter": quarter, "period_kind": "quarter",
            "accessions": ["source"], "basis": "sec_own_period_focus"}


IDENTITIES = {"2026-06-30": identity(2026, 2), "2026-07-01": identity(2027, 2)}


def analysis():
    return {"route": "comparison", "metric": "revenue", "period_type": "quarter",
            "tickers": ["FIRST", "SECOND"], "ciks": [100, 200],
            "fiscal_year": 2026, "fiscal_year_is_fiscal": True,
            "calendar_frame": "CY2026Q2",
            "fiscal_identities": {"FIRST": IDENTITIES, "SECOND": IDENTITIES}}


def source_row(cik, end="2026-06-30"):
    return {"cik": cik, "metric": "revenue", "concept": "Revenues", "val": cik * 100,
            "start_date": date(2026, 4, 1), "end_date": date.fromisoformat(end),
            "unit": "USD", "frame": "CY2026Q2", "form": "10-Q",
            "accession": f"source-{cik}", "derived": False}


class Connection:
    def execute(self, *args):
        return [("FIRST", 100, "First company"), ("SECOND", 200, "Second company")]

    def close(self):
        pass


def comparison(monkeypatch, rows, scope=None):
    calls = []
    monkeypatch.setattr(graph.db, "connect", Connection)
    def frame(*args, **kwargs):
        calls.append(kwargs)
        return "CY2026Q2"
    monkeypatch.setattr(graph.facts, "latest_common_frame", frame)
    monkeypatch.setattr(graph.facts, "get_metric_for_frame", lambda *args: rows)
    output = graph.facts_node({"analysis": scope or analysis(),
        "standalone_question": "Compare FIRST and SECOND revenue in Q2 FY2026"})
    return output["facts_payload"], calls


def test_a_same_frame_lookup_cannot_replace_the_verified_exact_comparison_end(monkeypatch):
    # The first query proves a matching end exists, but the second source
    # selection can still return a different row from the same SEC frame.
    payload, _ = comparison(monkeypatch, {100: source_row(100, "2026-07-01"),
                                          200: source_row(200)})
    assert payload["per_company"] == [] and payload["alignment_error"]


def test_a_matched_fiscal_comparison_preserves_both_companies_values_dates_and_identity(monkeypatch):
    payload, _ = comparison(monkeypatch, {100: source_row(100), 200: source_row(200)})
    assert [(company["ticker"], fact["value"], fact["end"], fact["period_label"],
             fact["fiscal_identity"]["fiscal_year"])
            for company in payload["per_company"] for fact in company["results"]] == [
                ("FIRST", 10000, "2026-06-30", "Q2 2026", 2026),
                ("SECOND", 20000, "2026-06-30", "Q2 2026", 2026)]


def test_frame_discovery_is_bound_to_the_shared_fiscal_end_instead_of_the_model_frame(monkeypatch):
    _, calls = comparison(monkeypatch, {100: source_row(100), 200: source_row(200)})
    assert calls == [{"period": "quarter", "end_on": date(2026, 6, 30), "fiscal_year": None}]


def test_no_fiscal_comparison_is_emitted_when_one_issuer_identity_is_missing(monkeypatch):
    scope = {**analysis(), "fiscal_identities": {"FIRST": IDENTITIES, "SECOND": {}}}
    payload, calls = comparison(monkeypatch, {100: source_row(100), 200: source_row(200)}, scope)
    assert payload["per_company"] == [] and payload["alignment_error"] and calls == []


@pytest.mark.parametrize("end,expected", [("2026-06-30", True), ("2026-07-01", False)])
def test_the_requested_fiscal_year_takes_precedence_over_a_matching_sec_frame(end, expected):
    fact = {"ticker": "FIRST", "end": end, "frame": "CY2026Q2", "fiscal_identities": IDENTITIES}
    assert graph._fact_satisfies_question(fact, analysis()) is expected


def test_multiple_fiscal_years_are_not_silently_reduced_to_the_latest_pair(monkeypatch):
    scope = {**analysis(), "fiscal_years": [2025, 2026]}
    payload, calls = comparison(monkeypatch, {100: source_row(100), 200: source_row(200)}, scope)
    assert payload["per_company"] == [] and "one fiscal period" in payload["alignment_error"] and calls == []
