"""The Financials API exposes a complete, repeatable graph for derived Q4."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import app
from api.services import financials
from fa import statements


@pytest.fixture
def nested_tables():
    rows = [{"concept": "Revenues", "unit": "USD", "val": Decimal(value),
             "start_date": date(2025, 1, 1), "end_date": date.fromisoformat(end),
             "filed": date(2026, 2, 15), "form": "10-K" if index == 4 else "10-Q",
             "accession": f"0000000001-25-00000{index}", "primary_doc": f"source-{index}.htm"}
            for index, (end, value) in enumerate([
                ("2025-03-31", "10"), ("2025-06-30", "35"),
                ("2025-09-30", "77"), ("2025-12-31", "140")], 1)]
    return {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=1, year_end_month=12)
            for kind in statements.STATEMENTS}


@pytest.fixture
def source_client(monkeypatch, nested_tables):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(
        runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY, "LIVE", "ready", False))
    monkeypatch.setattr(financials, "_live_tables", lambda ticker: (
        {"ticker": ticker, "company": "Test company", "cik": 1}, nested_tables, []))
    with TestClient(app) as client:
        yield client


def revenue(body):
    table = next(table for table in body["statements"] if table["statement"] == "income")
    return next(line for line in table["lines"] if line["key"] == "revenue")


def test_q4_sources_include_explicit_intermediate_formulas_and_only_actual_filed_leaves(source_client):
    response = source_client.get("/api/companies/TEST/financials")
    body = response.json()
    cell = revenue(body)["cells"]["Q:2025-12-31"]
    citations = {str(citation["n"]): citation for citation in body["citations"]}
    leaves, intermediate = {}, {}
    def recompute(identifier):
        citation = citations[identifier]
        if not citation["derived"]:
            leaves[identifier] = citation["value"]
            return citation["value"]
        intermediate[identifier] = citation
        values = [recompute(child) for child in citation["inputs"]]
        return values[0] - sum(values[1:])

    assert (response.status_code, cell["value"], recompute(cell["evidence_id"]), set(leaves.values()),
            {source["value"] for source in cell["derivation_sources"]},
            {citation["value"] for citation in intermediate.values()},
            {citation["evidence_span"]["kind"] for citation in intermediate.values()},
            {citation["source_url"] for citation in intermediate.values()},
            all(isinstance(citation["evidence_span"]["value"], (int, float)) for citation in citations.values())) == (
                200, 63, 63, {10, 35, 77, 140}, {10, 35, 77, 140}, {25, 42, 63}, {"derived_fact"}, {None}, True)


def test_repeated_reads_do_not_replace_the_engines_nested_sources_with_flat_display_leaves(source_client):
    first = source_client.get("/api/companies/TEST/financials").json()
    second = source_client.get("/api/companies/TEST/financials").json()

    assert second == first


@pytest.mark.parametrize("fault", ["cycle", "missing_inputs", "missing_accession", "invalid_period", "missing_filed_date"])
def test_a_broken_q4_source_is_withheld_with_its_dependent_calculations(source_client, nested_tables, fault):
    cell = next(line for line in nested_tables["income"]["lines"] if line["key"] == "revenue")["cells"]["Q:2025-12-31"]
    if fault == "cycle":
        cell["derivation_sources"][2]["derivation_sources"][0] = cell
    elif fault == "missing_inputs":
        cell["derivation_sources"][2].pop("derivation_sources")
    elif fault == "missing_accession":
        cell["derivation_sources"][0]["accession"] = None
    elif fault == "invalid_period":
        cell["derivation_sources"][0]["end"] = "not-a-date"
    else:
        cell["derivation_sources"][0]["filed"] = None
    body = source_client.get("/api/companies/TEST/financials").json()
    line = revenue(body)
    citations = {str(citation["n"]): citation for citation in body["citations"]}

    assert (line["cells"]["Q:2025-12-31"], line["missing_reasons"]["Q:2025-12-31"],
            {child for citation in citations.values() for child in citation["inputs"] or [] if child not in citations}) == (
                None, "The complete calculation source graph is unavailable.", set())
