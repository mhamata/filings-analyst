"""A fixed grid preserves financial periods, missing values and source identity."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import create_app
from api.routes.grid import router
from api.services import changes, financials, grid
from fa import demo_data, statements


@pytest.fixture
def grid_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    application = create_app()
    if "/api/grid" not in application.openapi()["paths"]:
        application.router.routes[0:0] = router.routes
    with TestClient(application) as client:
        yield client


def _cell(row, key):
    return next(cell for cell in row["cells"] if cell["key"] == key)


def test_empty_grid_does_not_expand_to_all_companies_or_load_data(grid_client, monkeypatch):
    monkeypatch.setattr(financials, "financials_view", lambda ticker: pytest.fail("An empty watchlist queried a company"))

    assert grid_client.get("/api/grid").json()["rows"] == []


def test_demo_grid_uses_the_shared_sample_margin_and_balance_figures(grid_client):
    result = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()
    row = result["rows"][0]

    assert (result["is_synthetic"], _cell(row, "revenue")["status"], _cell(row, "gross_margin")["value"],
            _cell(row, "net_cash_debt")["status"], _cell(row, "added_risk")["kind"]) == (
        True, "available", demo_data.overview("AAPL")["gross_margin"], "available", "passage")


def test_symbol_normalization_preserves_watchlist_order_and_removes_duplicates(grid_client):
    assert grid_client.get("/api/grid", params={"tickers": "msft, aapl,MSFT"}).json()["tickers"] == ["MSFT", "AAPL"]


@pytest.mark.parametrize("symbols", ["AAPL,MSFT,NVDA,TSLA,HOOD,AMZN", "AAPL,,MSFT", "AAPL;DROP", "A" * 13])
def test_grid_rejects_invalid_or_unbounded_company_scopes(grid_client, symbols):
    assert grid_client.get("/api/grid", params={"tickers": symbols}).status_code == 422


def test_an_unknown_company_remains_an_explicit_missing_row(grid_client):
    row = grid_client.get("/api/grid", params={"tickers": "UNKNOWN"}).json()["rows"][0]

    assert (row["ticker"], [cell["status"] for cell in row["cells"]]) == ("UNKNOWN", ["unavailable"] * 4)


def test_risk_heading_source_keeps_exact_document_chunk_and_comparison_period(grid_client):
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]
    risk = _cell(row, "added_risk")
    citation = risk["bundle"]["citations"][0]

    assert (citation["accession"], bool(citation["chunk_ids"]), risk["prior_filing"]["accession"], risk["period_end"]) == (
        "demo-AAPL-10-K-2025", True, "demo-AAPL-10-K-2024", "2025-12-31")


def test_no_added_heading_does_not_invent_a_risk(grid_client, monkeypatch):
    original = changes.changes_view("AAPL")
    monkeypatch.setattr(changes, "changes_view", lambda ticker: original.model_copy(update={"rows": [row for row in original.rows if row.status != "added"]}))
    result = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()

    assert _cell(result["rows"][0], "added_risk")["reason"].startswith("No added heading candidates")


@pytest.fixture
def filed_data(monkeypatch):
    rows = json.loads((Path(__file__).parents[1] / "fixtures" / "apple_facts.json").read_text())
    for row in rows:
        for key in ("start_date", "end_date", "filed"):
            row[key] = date.fromisoformat(row[key]) if row[key] else None
    built = {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=320193, year_end_month=9)
             for kind in statements.STATEMENTS}
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(
        runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY, "LIVE", "ready", False))
    monkeypatch.setattr(financials, "_live_tables", lambda ticker: (
        {"ticker": ticker, "company": "Apple Inc.", "cik": 320193}, deepcopy(built), []))
    data = financials.financials_view("AAPL")
    monkeypatch.setattr(financials, "financials_view", lambda ticker: data.model_copy(deep=True))
    monkeypatch.setattr(changes, "changes_view", lambda ticker: (_ for _ in ()).throw(runtime.DataUnavailable("changes", "Unavailable")))
    return data


def test_revenue_and_gross_margin_use_the_same_latest_fiscal_quarter(grid_client, filed_data):
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert (_cell(row, "revenue")["value"], _cell(row, "revenue")["period_end"], _cell(row, "gross_margin")["period_end"]) == (
        109417000000.0, "2026-06-27", "2026-06-27")


def test_net_cash_label_and_amount_come_from_the_existing_engine(grid_client, filed_data):
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]
    cell = _cell(row, "net_cash_debt")
    expected = next(calculation for calculation in filed_data.calculations if calculation.evidence_id == cell["evidence_id"])

    assert (cell["status"], cell["label"], cell["value"], cell["unit"]) == ("available", expected.label.capitalize(), expected.value, expected.unit)


def test_formula_bundles_include_every_transitive_input(grid_client, filed_data):
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]
    bundle = _cell(row, "net_cash_debt")["bundle"]
    identifiers = {str(citation["n"]) for citation in bundle["citations"]}

    assert all(input_id in identifiers for citation in bundle["citations"] for input_id in citation["inputs"] or [])


def test_a_missing_presentation_calculation_is_rebuilt_from_the_latest_quarter_sources(grid_client, filed_data):
    # Presentation records are optional; the original current-period inputs
    # still support the same calculation through the shared value builder.
    filed_data.calculations = [calculation for calculation in filed_data.calculations if not (calculation.key == "gross_margin" and calculation.end == "2026-06-27")]
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert (_cell(row, "gross_margin")["status"], _cell(row, "gross_margin")["period_end"]) == ("available", "2026-06-27")


def test_missing_latest_inputs_do_not_substitute_an_older_quarter(grid_client, filed_data):
    income = next(table for table in filed_data.statements if table.statement == "income")
    for line in income.lines:
        if line.key in {"gross_profit", "cost_of_revenue"}:
            line.cells["Q:2026-06-27"] = None
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert (_cell(row, "gross_margin")["status"], _cell(row, "gross_margin")["period_end"]) == ("unavailable", "2026-06-27")


def test_missing_source_dependency_withholds_the_formula(grid_client, filed_data):
    calculation = next(item for item in filed_data.calculations if item.key == "gross_margin" and item.end == "2026-06-27")
    filed_data.citations = [citation for citation in filed_data.citations if str(citation.n) != calculation.inputs[0]]
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert _cell(row, "gross_margin")["status"] == "unavailable"


def test_a_formula_value_that_does_not_recompute_is_withheld(grid_client, filed_data):
    calculation = next(item for item in filed_data.calculations if item.key == "gross_margin" and item.end == "2026-06-27")
    calculation.value = 7.0
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert _cell(row, "gross_margin")["value"] is None


@pytest.mark.parametrize("defect", ["duplicate calculation", "different start"])
def test_conflicting_gross_margin_presentation_sources_remain_unavailable(grid_client, filed_data, defect):
    calculation = next(item for item in filed_data.calculations if item.key == "gross_margin" and item.end == "2026-06-27")
    if defect == "duplicate calculation":
        filed_data.calculations.append(calculation.model_copy(deep=True))
    else:
        calculation.start = "2026-01-01"
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert _cell(row, "gross_margin")["status"] == "unavailable"


@pytest.mark.parametrize("defect", ["issuer", "span amount", "span start", "formula"])
def test_conflicting_original_margin_citations_are_not_masked_by_a_new_calculation(grid_client, filed_data, defect):
    calculation = next(item for item in filed_data.calculations if item.key == "gross_margin" and item.end == "2026-06-27")
    source = next(source for source in filed_data.citations if str(source.n) == calculation.evidence_id)
    if defect == "issuer":
        source.cik, source.ticker = 1326801, "META"
    elif defect == "span amount":
        source.evidence_span["value"] = .99
    elif defect == "span start":
        source.evidence_span["start_date"] = "2026-01-01"
    else:
        source.formula = "A conflicting calculation"
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert _cell(row, "gross_margin")["status"] == "unavailable"


def test_a_genuine_zero_revenue_is_preserved_instead_of_marked_missing(grid_client, filed_data):
    income = next(table for table in filed_data.statements if table.statement == "income")
    revenue = next(line for line in income.lines if line.key == "revenue").cells["Q:2026-06-27"]
    revenue.value = 0
    citation = next(source for source in filed_data.citations if str(source.n) == revenue.evidence_id)
    citation.value = 0
    citation.evidence_span["value"] = 0
    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]

    assert (_cell(row, "revenue")["status"], _cell(row, "revenue")["value"], _cell(row, "gross_margin")["status"]) == ("available", 0, "unavailable")


def test_grid_derives_an_absent_subtotal_from_exact_revenue_and_cost_sources(grid_client, filed_data):
    income = next(table for table in filed_data.statements if table.statement == "income")
    period = next(period for period in income.periods if period.key == "Q:2026-06-27")
    lines = {line.key: line for line in income.lines}
    gross = lines["gross_profit"].cells[period.key]
    revenue = lines["revenue"].cells[period.key]
    cost = lines["cost_of_revenue"].cells[period.key]
    # This source-shaped case omits the subtotal entirely, as META's income
    # statement does, while retaining the original two filed input cells.
    lines["gross_profit"].cells[period.key] = None
    lines["gross_profit"].missing_reasons.pop(period.key, None)
    filed_data.citations = [citation for citation in filed_data.citations if str(citation.n) != gross.evidence_id]
    filed_data.calculations = [calculation for calculation in filed_data.calculations
                               if not (calculation.key == "gross_margin" and calculation.period_key == period.key)]
    original = filed_data.model_dump(mode="json")

    row = grid_client.get("/api/grid", params={"tickers": "AAPL"}).json()["rows"][0]
    margin = _cell(row, "gross_margin")
    sources = {str(source["n"]): source for source in margin["bundle"]["citations"]}
    root = sources[margin["evidence_id"]]
    subtotal = sources[root["inputs"][0]]

    assert (margin["kind"], margin["period_start"], margin["period_end"], margin["value"]) == (
        "derived", revenue.start, revenue.end, (revenue.value - cost.value) / revenue.value)
    assert (root["evidence_span"]["op"], subtotal["evidence_span"]["op"], subtotal["value"]) == (
        "ratio", "diff", revenue.value - cost.value)
    assert set(subtotal["inputs"]) == {revenue.evidence_id, cost.evidence_id}
    assert all(source["cik"] == 320193 and source["ticker"] == "AAPL" for source in sources.values())
    assert filed_data.model_dump(mode="json") == original


def test_live_backend_unavailability_is_not_replaced_with_synthetic_rows(grid_client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.resolve_runtime_status(runtime.AppMode.LIVE, None))
    monkeypatch.setattr(financials, "financials_view", lambda ticker: pytest.fail("Unavailable live mode accessed data"))

    assert grid_client.get("/api/grid", params={"tickers": "AAPL"}).status_code == 503
