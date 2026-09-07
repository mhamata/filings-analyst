"""Financials present the existing engine's values and complete source graph."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import app
from api.services import financials
from fa import analytics, demo_data, statements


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


def test_demo_financials_reuse_the_existing_quarterly_values(demo_client):
    body = demo_client.get("/api/companies/AAPL/financials").json()

    assert _line(body, "revenue")["cells"]["Q:2026-06-30"]["value"] == demo_data.series("AAPL", "revenue")[-1] * 1e9


def test_demo_financials_are_explicitly_synthetic_and_have_no_filing_links(demo_client):
    body = demo_client.get("/api/companies/AAPL/financials").json()

    assert (body["is_synthetic"], body["source"], {citation.get("url") for citation in body["citations"]}) == (
        True, "DEMO · SYNTHETIC", {None})


def test_missing_demo_statements_and_annual_figures_are_not_manufactured(demo_client):
    body = demo_client.get("/api/companies/AAPL/financials").json()

    assert (_statement(body, "balance")["periods"], _statement(body, "cash_flow")["periods"],
            [period for period in _statement(body)["periods"] if period["kind"] == "annual"]) == ([], [], [])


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
