"""Independent period-coverage acceptance; no provider or real corpus writes.

The comparator/schema use explicit source-shaped observations. The SQL boundary
is inspected and called through a recording fake, not represented as a live
PostgreSQL ownership replay.
"""
from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from api.statement_coverage_schemas import StatementCoverage
from fa.statement_coverage import build_statement_coverage, read_statement_coverage

CLOCK = datetime(2026, 9, 8, 8, 30, 0, 123456, tzinfo=timezone.utc)
QUARTER = {"accession": "0000037996-26-000080", "form": "10-Q", "report_date": "2026-06-30", "filed": "2026-07-29"}
ANNUAL = {"accession": "0000037996-26-000015", "form": "10-K", "report_date": "2025-12-31", "filed": "2026-02-12"}


def coverage(periods=None, originals=None):
    return build_statement_coverage("F", 37996, periods or {"income": "2026-03-31"},
        [QUARTER, ANNUAL] if originals is None else originals, checked_at=CLOCK)


def test_distinct_statement_periods_never_promote_an_older_income_or_headline_period():
    value = coverage({"income": "2026-03-31", "balance": "2026-06-30", "cash_flow": None, "headline": "2026-03-31"})
    assert {row["scope"]: row["newer_indexed_accessions"] for row in value["periods"]} == {
        "income": [QUARTER["accession"]], "balance": [], "cash_flow": [], "headline": [QUARTER["accession"]]}
    assert value["status"] == "indexed_ahead"
    assert StatementCoverage.model_validate(value).status == "indexed_ahead"


@pytest.mark.parametrize("period", [None, "not-a-date", "2026-02-30", "20260630", "2026-06-30T00:00:00Z"])
def test_unknown_financial_period_never_becomes_aligned_or_a_fabricated_date(period):
    value = coverage({"income": period})
    assert (value["status"], value["periods"][0]["latest_period_end"], value["periods"][0]["newer_indexed_accessions"]) == ("unassessed", None, [])


def test_newest_original_with_unknown_reference_date_does_not_borrow_the_annual_date():
    value = coverage({"income": "2026-03-31"}, [{**QUARTER, "report_date": None}, ANNUAL])
    assert value["status"] == "unassessed"
    assert value["indexed_originals"][0]["report_date"] is None


def test_a_known_gap_remains_visible_even_when_another_original_or_scope_is_unknown():
    value = coverage({"income": "2026-03-31", "balance": None}, [QUARTER, {**ANNUAL, "report_date": None}])
    assert value["status"] == "indexed_ahead"
    assert value["periods"][1] == {"scope": "balance", "latest_period_end": None, "newer_indexed_accessions": []}


@pytest.mark.parametrize("period", ["2026-06-30", "2026-09-30"])
def test_one_observed_period_without_a_gap_does_not_claim_complete_or_current_statements(period):
    value = coverage({"headline": period})
    assert value["status"] == "no_observed_gap"
    assert [row["scope"] for row in value["periods"]] == ["headline"]
    assert "does not establish complete line items or current publisher coverage" in value["note"]


def test_no_actual_indexed_originals_leaves_the_comparison_unassessed():
    value = coverage({"income": "2026-03-31"}, [])
    assert (value["status"], value["indexed_originals"]) == ("unassessed", [])


@pytest.mark.parametrize("form", ["10-Q/A", "10-K/A", "8-K"])
def test_amendments_and_exhibits_cannot_substitute_for_indexed_original_statements(form):
    with pytest.raises(ValueError):
        coverage(originals=[{**QUARTER, "form": form}])


def test_two_quarter_observations_cannot_choose_a_convenient_older_date():
    with pytest.raises(ValueError):
        coverage(originals=[QUARTER, {**QUARTER, "accession": "0000037996-26-000060", "report_date": "2026-03-31"}])


def test_comparison_does_not_mutate_source_rows_or_financial_periods_and_keeps_microseconds():
    periods = {"income": "2026-03-31", "balance": "2026-06-30"}; rows = deepcopy([QUARTER, ANNUAL])
    original = deepcopy((periods, rows))
    value = build_statement_coverage("F", 37996, periods, rows, checked_at=CLOCK)
    value["indexed_originals"][0]["report_date"] = "2000-01-01"
    assert (periods, rows) == original
    assert value["checked_at"] == "2026-09-08T08:30:00.123456Z"


@pytest.mark.parametrize("fault", ["invented_gap", "suppressed_gap", "wrong_reference", "duplicate_scope", "bad_date", "amendment", "unknown_field"])
def test_public_schema_rejects_claims_that_do_not_follow_the_supplied_observations(fault):
    value = coverage()
    if fault == "invented_gap": value["periods"][0]["newer_indexed_accessions"].append(ANNUAL["accession"])
    elif fault == "suppressed_gap": value["status"] = "no_observed_gap"
    elif fault == "wrong_reference": value["periods"][0]["newer_indexed_accessions"] = ["0000320193-26-000020"]
    elif fault == "duplicate_scope": value["periods"].append(deepcopy(value["periods"][0]))
    elif fault == "bad_date": value["indexed_originals"][0]["report_date"] = "2026-06-31"
    elif fault == "amendment": value["indexed_originals"][0]["form"] = "10-Q/A"
    else: value["complete_statements"] = True
    with pytest.raises((ValidationError, ValueError)):
        StatementCoverage.model_validate(value)


def test_same_connection_read_requires_matching_primary_document_and_issuer_owned_chunks():
    class ReadOnlyConnection:
        def __init__(self): self.queries = []
        def execute(self, sql, params):
            self.queries.append((" ".join(sql.lower().split()), params)); return self
        def fetchall(self):
            return [(QUARTER["accession"], "10-Q", "2026-06-30", "2026-07-29")]
    connection = ReadOnlyConnection()
    value = read_statement_coverage(connection, "F", 37996, {"income": "2026-03-31"})
    assert len(connection.queries) == 1
    sql, params = connection.queries[0]
    assert params == (37996,) and sql.startswith("select")
    for requirement in ["f.cik = %s", "f.form in ('10-k', '10-q')", "f.status = 'ingested'", "join chunks", "ch.document_id = d.id",
        "d.accession = f.accession", "d.filename = f.primary_doc", "ch.accession = f.accession", "ch.cik = f.cik",
        "ch.form = f.form", "btrim(ch.content) <> ''", "filing_date desc nulls first", "limit 2"]:
        assert requirement in sql
    assert value["status"] == "indexed_ahead"


@pytest.fixture
def financial_consumer(monkeypatch):
    from api import runtime
    from api.services import financials
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(
        runtime.AppMode.DEMO, runtime.AppMode.DEMO, runtime.Availability.HEALTHY, "DEMO", "fixture", True))
    monkeypatch.setattr(runtime, "configured_mode", lambda: runtime.AppMode.DEMO)
    monkeypatch.setattr(financials.db, "connect", lambda: pytest.fail("Demo acceptance attempted a real database connection"))
    original = financials.financials_view("AAPL")
    context = build_statement_coverage("AAPL", original.cik,
        {table.statement: max((period.end for period in table.periods), default=None) for table in original.statements},
        [{"accession": "0000320193-26-000020", "form": "10-Q", "report_date": "2026-09-30", "filed": "2026-10-29"}],
        checked_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
    original_tables = financials._demo_tables
    def tables(ticker):
        company, built = original_tables(ticker)
        return {**company, "statement_coverage": deepcopy(context)}, built
    monkeypatch.setattr(financials, "_demo_tables", tables)
    def read():
        financials.clear_caches()  # the context above is mutated between reads on purpose
        return financials.financials_view("AAPL")
    return SimpleNamespace(original=original, context=context, read=read)


def _without_coverage(value):
    if isinstance(value, dict): return {key: _without_coverage(item) for key, item in value.items() if key != "statement_coverage"}
    if isinstance(value, list): return [_without_coverage(item) for item in value]
    return value


def test_actual_financial_and_metrics_builders_keep_all_amounts_ids_and_graphs_as_observations_change(financial_consumer, monkeypatch):
    from api.services import company_metrics
    from api.services.financial_values import FinancialValueBuilder
    from api.services.metric_snapshots import SnapshotResult
    current = financial_consumer.original
    monkeypatch.setattr(company_metrics.metric_snapshots, "load_snapshots", lambda _: {"AAPL": SnapshotResult(current, CLOCK, None, False)})
    baseline_metrics = company_metrics.metrics_view("AAPL").model_dump(mode="json")
    baseline = _without_coverage(financial_consumer.original.model_dump(mode="json"))
    result_ids = []
    for kind in ("initial gap", "clock only", "known indexed period changes"):
        if kind == "clock only": financial_consumer.context["checked_at"] = "2026-11-01T00:01:00Z"
        if kind == "known indexed period changes":
            financial_consumer.context["indexed_originals"][0]["report_date"] = "2026-06-30"
            financial_consumer.context["periods"] = [{**row, "newer_indexed_accessions": []} for row in financial_consumer.context["periods"]]
            financial_consumer.context["status"] = "no_observed_gap"
        current = financial_consumer.read()
        assert _without_coverage(current.model_dump(mode="json")) == baseline
        metrics = company_metrics.metrics_view("AAPL")
        assert _without_coverage(metrics.model_dump(mode="json")) == _without_coverage(baseline_metrics)
        assert metrics.statement_coverage.model_dump(mode="json") == financial_consumer.context
        assert all(citation.evidence_span["statement_coverage"] == financial_consumer.context for citation in metrics.bundle.citations)
        result_ids.append(FinancialValueBuilder(current).bundle(["F1"], "same selected source").id)
    assert len(set(result_ids)) == 1


@pytest.mark.parametrize("fault", ["issuer", "ticker", "missing scope", "extra scope", "promoted normalized period"])
def test_financial_api_cannot_bless_context_from_a_different_owner_or_statement_snapshot(financial_consumer, fault):
    from api.financial_schemas import FinancialsOut
    data = financial_consumer.original.model_dump(mode="json")
    context = deepcopy(financial_consumer.context)
    if fault == "issuer": context["cik"] = 37996
    elif fault == "ticker": context["ticker"] = "F"
    elif fault == "missing scope": context["periods"].pop()
    elif fault == "extra scope": context["periods"].append({**context["periods"][0], "scope": "headline"})
    else:
        # Internally coherent, but contradicts the actual complete response.
        context["periods"] = [{**row, "latest_period_end": "2026-09-30", "newer_indexed_accessions": []} for row in context["periods"]]
        context["status"] = "no_observed_gap"
    data["statement_coverage"] = context
    with pytest.raises(ValidationError):
        FinancialsOut.model_validate(data)


@pytest.mark.parametrize("shape", ["no periods", "zero revenue", "older eps"])
def test_actual_headline_builder_keeps_original_values_and_dates_when_indexed_coverage_is_added(monkeypatch, shape):
    from fa import pipeline
    from tests.test_pipeline_dashboard import _fact, _identities
    queries = []
    rows = []
    class Connection:
        def execute(self, sql, params=None):
            queries.append((sql, params)); return SimpleNamespace(fetchall=lambda: rows)
        def close(self): pass
    connection = Connection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)
    monkeypatch.setattr(pipeline.facts, "lookup_company", lambda *_: (37996, "Ford acceptance fixture", "F"))
    monkeypatch.setattr(pipeline.fiscal_identity, "load_identities", lambda *_: _identities([date(2025, 12, 31), date(2026, 3, 31)]))
    revenue = [] if shape == "no periods" else [_fact("Revenues", 0, date(2026, 3, 31), "0000037996-26-000060", filed=date(2026, 4, 29))]
    series = {"revenue": revenue, "net_income": [], "eps_diluted": [_fact("EarningsPerShareDiluted", 2, date(2025, 12, 31), "0000037996-26-000015", filed=date(2026, 2, 12))] if shape == "older eps" else []}
    monkeypatch.setattr(pipeline, "_series", lambda _conn, _cik, metric, _n: series[metric])
    monkeypatch.setattr(pipeline, "_margin_series", lambda *_args, **_kwargs: [])
    before = pipeline.overview("F")
    rows.append(tuple(QUARTER.values()))
    after = pipeline.overview("F")
    assert _without_coverage(after) == _without_coverage(before)
    assert after["statement_coverage"]["periods"] == [{"scope": "headline", "latest_period_end": None if shape == "no periods" else "2026-03-31",
        "newer_indexed_accessions": [] if shape == "no periods" else [QUARTER["accession"]]}]
    assert after["eps"] is None
    assert all(sql.lstrip().lower().startswith("select") and params == (37996,) for sql, params in queries)


@pytest.mark.parametrize("fault", ["issuer", "ticker", "headline scope"])
def test_metrics_cannot_relabel_coverage_from_another_owner_or_a_headline_as_statement_coverage(financial_consumer, monkeypatch, fault):
    from api.metrics_schemas import CompanyMetricsOut
    from api.services import company_metrics
    from api.services.metric_snapshots import SnapshotResult
    current = financial_consumer.read()
    monkeypatch.setattr(company_metrics.metric_snapshots, "load_snapshots", lambda _: {"AAPL": SnapshotResult(current, CLOCK, None, False)})
    data = company_metrics.metrics_view("AAPL").model_dump(mode="json")
    if fault == "issuer": data["statement_coverage"]["cik"] = 37996
    elif fault == "ticker": data["statement_coverage"]["ticker"] = "F"
    else: data["statement_coverage"]["periods"][0]["scope"] = "headline"
    with pytest.raises(ValidationError):
        CompanyMetricsOut.model_validate(data)


@pytest.mark.parametrize("fault", ["issuer", "missing issuer", "promoted period", "unknown headline period"])
def test_headline_response_cannot_claim_an_observed_date_its_metric_provenance_does_not_supply(fault):
    from api.schemas import OverviewOut
    data = {"ticker": "F", "cik": 37996, "name": "Ford fixture", "source": "fixture", "is_synthetic": True,
        "revenue_b": 0, "metric_provenance": {"revenue": {"period_end": "2026-03-31"}},
        "statement_coverage": coverage({"headline": "2026-03-31"})}
    assert OverviewOut.model_validate(data).revenue_b == 0
    if fault == "issuer": data["cik"] = 320193
    elif fault == "missing issuer": data.pop("cik")
    elif fault == "promoted period": data["statement_coverage"] = coverage({"headline": "2026-06-30"})
    else:
        # A missing source date is not authority to claim a conveniently current date.
        data["metric_provenance"]["revenue"]["period_end"] = None
        data["statement_coverage"] = coverage({"headline": "2026-06-30"})
    with pytest.raises(ValidationError):
        OverviewOut.model_validate(data)
