"""Period disclosure is observable context, never a new financial input."""
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from api import runtime
from api.financial_schemas import FinancialsOut
from api.services import financials
from api.services.financial_values import FinancialValueBuilder
from api.statement_coverage_schemas import StatementCoverage
from fa.statement_coverage import build_statement_coverage, read_statement_coverage

NOW = datetime(2026, 9, 8, 12, tzinfo=timezone.utc)
ORIGINAL = {"accession": "0000037996-26-000156", "form": "10-Q", "report_date": "2026-06-30", "filed": "2026-07-29"}


def coverage(ends=None, originals=None):
    return build_statement_coverage("F", 37996, ends or {"income": "2026-03-31"},
                                    [ORIGINAL] if originals is None else originals, checked_at=NOW)


def test_each_statement_keeps_its_own_observed_period():
    result = coverage({"income": "2026-03-31", "balance": "2026-06-30", "cash_flow": None})
    assert [(row["scope"], row["newer_indexed_accessions"]) for row in result["periods"]] == [
        ("income", [ORIGINAL["accession"]]), ("balance", []), ("cash_flow", [])]


@pytest.mark.parametrize("end,originals,status", [
    (None, [ORIGINAL], "unassessed"), ("2026-03-31", [], "unassessed"),
    ("2026-03-31", [{**ORIGINAL, "report_date": None}], "unassessed"),
    ("2026-06-30", [ORIGINAL], "no_observed_gap"),
    ("2026-09-30", [ORIGINAL], "no_observed_gap"),
    ("2026-03-31", [ORIGINAL], "indexed_ahead"),
])
def test_unknown_dates_stay_unassessed_and_matching_dates_never_claim_complete(end, originals, status):
    result = StatementCoverage.model_validate(coverage({"headline": end}, originals))
    assert (result.status, "does not establish complete" in result.note) == (status, True)


@pytest.mark.parametrize("form", ["10-Q/A", "10-K/A", "8-K"])
def test_amendments_and_current_reports_cannot_substitute_for_an_original(form):
    with pytest.raises(ValueError):
        coverage(originals=[{**ORIGINAL, "form": form}])


def test_the_read_requires_a_real_primary_document_and_owned_nonempty_passages():
    calls = []
    class Connection:
        def execute(self, query, parameters):
            calls.append((query, parameters))
            return SimpleNamespace(fetchall=lambda: [tuple(ORIGINAL.values())])
    result = read_statement_coverage(Connection(), "F", 37996, {"income": "2026-03-31"})
    query, parameters = calls[0]
    assert (len(calls), parameters, result["status"], all(part in query for part in [
        "exists (", "join chunks", "d.filename = f.primary_doc", "ch.accession = f.accession", "ch.cik = f.cik",
        "ch.form = f.form", "btrim(ch.content) <> ''", "f.form in ('10-K', '10-Q')", "limit 2"])) == (1, (37996,), "indexed_ahead", True)


@pytest.mark.parametrize("change", [lambda value: value.update(status="no_observed_gap"),
    lambda value: value["periods"][0].update(newer_indexed_accessions=[]),
    lambda value: value.update(note="Statements are complete."),
    lambda value: value.update(checked_at="2026-09-08T12:00:00"),
    lambda value: value["indexed_originals"][0].update(report_date="2026-02-30")])
def test_the_typed_contract_rejects_inconsistent_coverage_claims(change):
    value = coverage(); change(value)
    with pytest.raises(ValidationError):
        StatementCoverage.model_validate(value)


def test_optional_context_keeps_every_existing_statement_value_and_evidence_id(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(
        runtime.AppMode.DEMO, runtime.AppMode.DEMO, runtime.Availability.HEALTHY, "DEMO", "fixture", True))
    original_tables = financials._demo_tables
    without = financials.financials_view("AAPL")
    context = build_statement_coverage("AAPL", without.cik, {table.statement: max(period.end for period in table.periods) for table in without.statements},
        [{"accession": "0000320193-26-000020", "form": "10-Q", "report_date": "2026-09-30", "filed": "2026-10-30"}], checked_at=NOW)
    def tables(ticker):
        company, built = original_tables(ticker)
        return {**company, "statement_coverage": deepcopy(context)}, built
    monkeypatch.setattr(financials, "_demo_tables", tables)
    financials.clear_caches()  # the swapped tables must be read, not the cached view
    with_context = financials.financials_view("AAPL")
    serialized = with_context.model_dump(mode="json")
    serialized["statement_coverage"] = None
    for citation in serialized["citations"]:
        citation["evidence_span"].pop("statement_coverage", None)
    assert serialized == without.model_dump(mode="json")
    assert all(citation.evidence_span["statement_coverage"] == context for citation in with_context.citations)
    assert FinancialValueBuilder(with_context).bundle(["F1"], "fixture").id == FinancialValueBuilder(without).bundle(["F1"], "fixture").id
    assert FinancialsOut.model_validate(serialized).statement_coverage is None
