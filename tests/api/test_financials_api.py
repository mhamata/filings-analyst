"""Financials present the existing engine's values and complete source graph."""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import app
from api.services import financials
from fa import analytics, demo_data, statements


@pytest.mark.parametrize("identities", [{"2026-08-02": {"fiscal_year": 2026, "fiscal_quarter": 2,
    "period_kind": "quarter", "accessions": ["0001397187-26-000127"], "basis": "sec_own_period_focus"}}, {}])
def test_live_disclosure_tables_reuse_the_statement_identity_snapshot(monkeypatch, identities):
    class Connection:
        def execute(self, *args):
            return self

        def fetchone(self):
            return ("0131",)

        def fetchall(self):
            # This fixture tests disclosure identity reuse, not an indexed corpus.
            return []

        def close(self):
            pass

    monkeypatch.setattr(financials.db, "connect", Connection)
    monkeypatch.setattr(financials.facts, "lookup_company", lambda *_: (1397187, "lululemon", "LULU"))
    monkeypatch.setattr(statements, "build_statements", lambda *_, **__: {"income": {"fiscal_identities": identities, "periods": []}})
    monkeypatch.setattr(financials, "_disclosure_blocks", lambda *_: [{"n": 1, "text": "source table"}])
    _, _, blocks = financials._live_tables("LULU")
    assert blocks[0]["fiscal_identities"] is identities


@pytest.fixture
def apple_tables():
    rows = json.loads((Path(__file__).parents[1] / "fixtures" / "apple_facts.json").read_text())
    for row in rows:
        for key in ("start_date", "end_date", "filed"):
            row[key] = date.fromisoformat(row[key]) if row[key] else None
    return {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=320193, year_end_month=9)
            for kind in statements.STATEMENTS}


@pytest.fixture
def financial_client(monkeypatch, apple_tables):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(
        runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY, "LIVE", "ready", False))
    monkeypatch.setattr(financials, "_live_tables", lambda ticker: (
        {"ticker": ticker, "company": "Apple Inc.", "cik": 320193}, apple_tables, []))
    with TestClient(app) as client:
        yield client


def _statement(body, kind="income"):
    return next(table for table in body["statements"] if table["statement"] == kind)


def _line(body, key, kind="income"):
    return next(line for line in _statement(body, kind)["lines"] if line["key"] == key)


def _trailing(body, kind="income"):
    return next(table for table in body["ttm_statements"] if table["statement"] == kind)


def _trailing_line(body, key, kind="income"):
    return next(line for line in _trailing(body, kind)["lines"] if line["key"] == key)


def _retain_periods(table, predicate):
    table["periods"] = [period for period in table["periods"] if predicate(period)]
    keys = {period["key"] for period in table["periods"]}
    for line in table["lines"]:
        line["cells"] = {key: cell for key, cell in line["cells"].items() if key in keys}


def test_demo_financials_reuse_the_existing_quarterly_values(demo_client):
    body = demo_client.get("/api/companies/AAPL/financials").json()

    assert _line(body, "revenue")["cells"]["Q:2026-06-30"]["value"] == demo_data.series("AAPL", "revenue")[-1] * 1e9


def test_demo_financials_are_explicitly_synthetic_and_have_no_filing_links(demo_client):
    body = demo_client.get("/api/companies/AAPL/financials").json()

    assert (body["is_synthetic"], body["source"], {citation.get("url") for citation in body["citations"]}) == (
        True, "DEMO · SYNTHETIC", {None})


def test_shared_demo_books_populate_all_three_statements_and_five_annual_periods(demo_client):
    body = demo_client.get("/api/companies/AAPL/financials").json()

    assert [(table["statement"], sum(period["kind"] == "quarter" for period in table["periods"]),
             sum(period["kind"] == "annual" for period in table["periods"])) for table in body["statements"]] == [
                 ("income", 8, 5), ("balance", 8, 5), ("cash_flow", 8, 5)]


def test_an_unknown_demo_symbol_returns_404(demo_client):
    assert demo_client.get("/api/companies/UNKNOWN/financials").status_code == 404


def test_invalid_symbols_are_rejected_before_any_query(demo_client):
    assert demo_client.get("/api/companies/AAPL%20OR%201/financials").status_code == 422


def test_live_financials_keep_the_exact_value_unit_and_filing_period(financial_client):
    response = financial_client.get("/api/companies/aapl/financials")
    body = response.json()
    latest = _line(body, "revenue")["cells"]["Q:2026-06-27"]

    assert (response.status_code, body["ticker"], body["is_synthetic"], latest["value"], latest["unit"],
            latest["start"], latest["end"], latest["filed"], latest["accession"]) == (
        200, "AAPL", False, 109417000000.0, "USD", "2026-03-29", "2026-06-27", "2026-07-31", "0000320193-26-000020")


def test_annual_columns_use_the_company_fiscal_year_end(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()

    assert [(period["label"], period["end"]) for period in _statement(body)["periods"] if period["kind"] == "annual"] == [
        ("FY2022", "2022-09-24"), ("FY2023", "2023-09-30"), ("FY2024", "2024-09-28"), ("FY2025", "2025-09-27")]


def test_unavailable_line_items_remain_null_instead_of_zero(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()

    assert set(_line(body, "sales_and_marketing")["cells"].values()) == {None}


def test_a_derived_quarter_names_every_input_and_preserves_the_engine_value(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    cell = _line(body, "revenue")["cells"]["Q:2025-09-27"]
    citations = {str(citation["n"]): citation for citation in body["citations"]}
    values = [citations[identifier]["value"] for identifier in cell["inputs"]]

    assert (cell["derived"], cell["derived_from"], len(values), cell["value"], citations[cell["evidence_id"]]["formula"]) == (
        True, "annual", 4, values[0] - sum(values[1:]), " − ".join(cell["inputs"]))


def test_derived_metrics_are_recomputable_from_their_public_source_values(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    calculation = next(item for item in body["calculations"] if item["key"] == "net_margin")
    values = {str(citation["n"]): citation["value"] for citation in body["citations"]}

    assert analytics.recompute(calculation, values) == pytest.approx(calculation["value"])


def test_citation_identifiers_are_unique_and_every_formula_input_resolves(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    identifiers = [str(citation["n"]) for citation in body["citations"]]
    missing = {identifier for citation in body["citations"] for identifier in citation["inputs"] or []
               if identifier not in identifiers}

    assert (len(identifiers) - len(set(identifiers)), missing) == (0, set())


def test_a_source_without_a_primary_document_links_to_its_filing_index(financial_client, apple_tables):
    next(line for line in apple_tables["income"]["lines"] if line["key"] == "revenue")["cells"]["Q:2026-06-27"]["primary_doc"] = None
    body = financial_client.get("/api/companies/AAPL/financials").json()
    latest = _line(body, "revenue")["cells"]["Q:2026-06-27"]

    assert latest["source_url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000020/0000320193-26-000020-index.htm"


def test_live_database_failure_is_sanitized_without_using_synthetic_figures(monkeypatch, financial_client):
    def fail(_ticker):
        raise RuntimeError("private connection failure details")

    monkeypatch.setattr(financials, "_live_tables", fail)
    monkeypatch.setattr(financials, "_demo_tables", lambda _ticker: pytest.fail("Live failures must not use fixtures"))
    response = financial_client.get("/api/companies/AAPL/financials")

    assert (response.status_code, response.json()) == (503, {"error": {
        "code": "unavailable", "service": "financials",
        "message": "Financial statements could not be read from the filing database. Please retry."}})


def test_live_unavailable_mode_never_queries_the_database_or_the_demo(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.resolve_runtime_status(runtime.AppMode.LIVE, None))
    monkeypatch.setattr(financials, "_live_tables", lambda _ticker: pytest.fail("Unavailable mode cannot query"))
    monkeypatch.setattr(financials, "_demo_tables", lambda _ticker: pytest.fail("Unavailable live mode cannot use demo"))
    with TestClient(app) as client:
        assert client.get("/api/companies/AAPL/financials").status_code == 503


def test_disclosed_tables_preserve_printed_cells_and_their_source_passage(monkeypatch, financial_client, apple_tables):
    text = "Segment revenue (in millions)\n\n2025 | 2024\nCloud | 1,200 | 1,000\nServices | 800 | 700\n"
    blocks = [{"n": 1, "text": text, "accession": "0000320193-25-000079", "form": "10-K",
               "filing_date": "2025-10-31", "period_end": "2025-09-27", "cik": 320193,
               "ordinal": 1, "chunk_ids": [42], "url": "https://www.sec.gov/Archives/edgar/data/320193/table.htm"}]
    monkeypatch.setattr(financials, "_live_tables", lambda ticker: (
        {"ticker": ticker, "company": "Apple Inc.", "cik": 320193}, apple_tables, blocks))
    body = financial_client.get("/api/companies/AAPL/financials").json()
    table = body["disclosed_tables"][0]
    citation = next(item for item in body["citations"] if item["n"] == table["evidence_id"])

    assert (table["scale"], table["rows"][0], citation["evidence_span"]["text"], citation["chunk_ids"]) == (
        "millions", {"label": "Cloud", "cells": ["1,200", "1,000"]}, text, [42])


def test_latest_trailing_revenue_sums_four_actual_quarters_with_exact_fiscal_dates(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    table = _trailing(body)
    period = table["periods"][0]
    cell = _trailing_line(body, "revenue")["cells"][period["key"]]
    assert (period["kind"], cell["start"], cell["end"], cell["value"], cell["unit"], cell["derived_from"]) == (
        "ttm", "2025-06-29", "2026-06-27", 466823000000.0, "USD", "trailing_four_quarters")


def test_a_trailing_sum_preserves_the_nested_sources_of_a_derived_fourth_quarter(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    cell = _trailing_line(body, "revenue")["cells"]["TTM:2026-06-27"]
    fourth = _line(body, "revenue")["cells"]["Q:2025-09-27"]
    citations = {str(source["n"]): source for source in body["citations"]}
    assert fourth["evidence_id"] in cell["inputs"] and len(cell["inputs"]) == 4
    assert all(identifier in citations for identifier in fourth["inputs"])
    assert sum(citations[identifier]["value"] for identifier in cell["inputs"]) == cell["value"]


@pytest.mark.parametrize("line_key", ["eps_basic", "eps_diluted", "shares_basic", "shares_diluted"])
def test_midyear_per_share_values_and_weighted_average_shares_are_unavailable_in_ttm(financial_client, line_key):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    line = _trailing_line(body, line_key)
    assert line["cells"]["TTM:2026-06-27"] is None
    assert "not added or subtracted" in line["missing_reasons"]["TTM:2026-06-27"]


@pytest.mark.parametrize("line_key", ["eps_basic", "eps_diluted", "shares_basic", "shares_diluted"])
def test_year_end_ttm_uses_an_exactly_matching_direct_annual_nonadditive_value(financial_client, apple_tables, line_key):
    for table in apple_tables.values():
        _retain_periods(table, lambda period: period["kind"] != "quarter" or period["end"] <= "2025-09-27")
    body = financial_client.get("/api/companies/AAPL/financials").json()
    annual_period = next(period for period in _statement(body)["periods"] if period["label"] == "FY2025")
    annual = _line(body, line_key)["cells"][annual_period["key"]]
    trailing = _trailing_line(body, line_key)["cells"]["TTM:2025-09-27"]
    assert trailing == annual and trailing["derived"] is False


def test_an_annual_eps_with_a_different_start_date_is_not_a_trailing_substitute(financial_client, apple_tables):
    for table in apple_tables.values():
        _retain_periods(table, lambda period: period["kind"] != "quarter" or period["end"] <= "2025-09-27")
        for period in table["periods"]:
            if period["label"] == "FY2025":
                period["start"] = "2024-09-30"
    body = financial_client.get("/api/companies/AAPL/financials").json()
    assert _trailing_line(body, "eps_diluted")["cells"]["TTM:2025-09-27"] is None


def test_latest_balance_column_is_an_exact_as_of_snapshot_instead_of_a_sum(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    current = _line(body, "total_assets", "balance")["cells"]["Q:2026-06-27"]
    trailing = _trailing_line(body, "total_assets", "balance")["cells"]["TTM:2026-06-27"]
    assert trailing == current and _trailing(body, "balance")["periods"][0]["start"] is None


def test_missing_middle_quarter_keeps_the_trailing_cell_unavailable(financial_client, apple_tables):
    revenue = next(line for line in apple_tables["income"]["lines"] if line["key"] == "revenue")
    revenue["cells"]["Q:2025-12-27"] = None
    body = financial_client.get("/api/companies/AAPL/financials").json()
    line = _trailing_line(body, "revenue")
    assert line["cells"]["TTM:2026-06-27"] is None and "Four complete" in line["missing_reasons"]["TTM:2026-06-27"]


def test_noncontiguous_quarter_dates_are_not_presented_as_a_complete_trailing_year(financial_client, apple_tables):
    revenue = next(line for line in apple_tables["income"]["lines"] if line["key"] == "revenue")
    revenue["cells"]["Q:2026-03-28"]["start"] = "2025-12-29"
    body = financial_client.get("/api/companies/AAPL/financials").json()
    assert _trailing_line(body, "revenue")["cells"]["TTM:2026-06-27"] is None


def test_trailing_calculations_recompute_from_the_same_complete_public_evidence(financial_client):
    body = financial_client.get("/api/companies/AAPL/financials").json()
    values = {str(source["n"]): source["value"] for source in body["citations"]}
    assert len(body["ttm_calculations"]) == 15
    for calculation in body["ttm_calculations"]:
        assert analytics.recompute(calculation, values) == pytest.approx(calculation["value"])


def test_demo_trailing_flows_reuse_shared_books_without_manufacturing_trailing_eps(demo_client):
    body = demo_client.get("/api/companies/AAPL/financials").json()
    expected = sum(demo_data.series("AAPL", "revenue")[-4:]) * 1e9
    assert _trailing_line(body, "revenue")["cells"]["TTM:2026-06-30"]["value"] == pytest.approx(expected)
    assert [table["statement"] for table in body["ttm_statements"]] == ["income", "balance", "cash_flow"]
    assert _trailing_line(body, "eps_diluted")["cells"]["TTM:2026-06-30"] is None


def test_annual_only_sources_do_not_manufacture_a_latest_trailing_column(financial_client, apple_tables):
    for table in apple_tables.values():
        _retain_periods(table, lambda period: period["kind"] == "annual")
    body = financial_client.get("/api/companies/AAPL/financials").json()
    assert body["ttm_statements"] == [] and body["ttm_calculations"] == []


def test_financials_are_served_from_the_per_mode_cache_until_it_is_cleared(monkeypatch):
    rows = json.loads((Path(__file__).parents[1] / "fixtures" / "apple_facts.json").read_text())
    for row in rows:
        for key in ("start_date", "end_date", "filed"):
            row[key] = date.fromisoformat(row[key]) if row[key] else None
    built = {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=320193, year_end_month=9) for kind in statements.STATEMENTS}
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(
        runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY, "LIVE", "ready", False))
    calls = []
    def live_tables(ticker):
        calls.append(ticker)
        return {"ticker": ticker, "company": "Apple Inc.", "cik": 320193}, deepcopy(built), []
    monkeypatch.setattr(financials, "_live_tables", live_tables)
    first = financials.financials_view("AAPL")
    second = financials.financials_view("AAPL")
    assert calls == ["AAPL"] and first == second and first is not second
    financials.clear_caches()
    financials.financials_view("AAPL")
    assert calls == ["AAPL", "AAPL"]


def test_financials_responses_carry_an_entity_tag_and_answer_304_while_unchanged(demo_client):
    first = demo_client.get("/api/companies/AAPL/financials")
    assert first.status_code == 200 and first.headers["etag"].startswith('"')
    assert first.headers["cache-control"] == "private, no-cache"
    again = demo_client.get("/api/companies/AAPL/financials", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    other = demo_client.get("/api/companies/AAPL/financials", headers={"If-None-Match": '"stale"'})
    assert other.status_code == 200 and other.json() == first.json()


def test_financials_body_is_still_the_validated_model_and_is_compressed_for_browsers(demo_client):
    from api.financial_schemas import FinancialsOut
    response = demo_client.get("/api/companies/AAPL/financials", headers={"Accept-Encoding": "gzip"})
    assert response.headers.get("content-encoding") == "gzip"
    assert FinancialsOut.model_validate(response.json()).ticker == "AAPL"

