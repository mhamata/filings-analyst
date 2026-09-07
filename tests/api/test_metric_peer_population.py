"""A complete peer population keeps one source-bearing observation per issuer."""
from datetime import datetime, timezone
from statistics import median
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import runtime
from api.routes.company_metrics import router
from api.services import company_metrics as metrics, financials, metric_snapshots

READ_AT = datetime(2026, 9, 7, tzinfo=timezone.utc)
PEERS = ["MSFT", "NVDA", "TSLA", "META", "GOOGL"]


@pytest.fixture
def books(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.resolve_runtime_status(runtime.AppMode.DEMO, None))
    monkeypatch.setattr(financials, "_live_tables", lambda *args, **kwargs: pytest.fail("Synthetic peer checks cannot read live statements"))
    snapshots = {ticker: SimpleNamespace(data=financials.statement_snapshot(ticker), retrieved_at=READ_AT, reason=None, retryable=False)
                 for ticker in ["AAPL", *PEERS]}
    monkeypatch.setattr(metric_snapshots, "load_snapshots", lambda tickers: {ticker: snapshots[ticker] for ticker in tickers if ticker in snapshots})
    return snapshots


def row(result, key="gross_margin"):
    return next(value for value in result.rows if value.key == key)


def change_cell(book, key, value):
    # Change the complete isolated synthetic leaf, never just the displayed
    # amount. Production arithmetic still verifies the same source identity.
    builder = metrics._MetricBuilder(book)
    period = builder.quarters[-1].label
    cell = builder.cells[(key, period)]
    cell.value = value
    citation = builder.citations[cell.evidence_id]
    citation.value = value
    citation.evidence_span["value"] = value


@pytest.mark.parametrize("mode", ["quarterly", "ttm"])
def test_a_fifth_eligible_peer_participates_in_the_exact_median(books, mode):
    result = metrics.metrics_view("AAPL", mode, PEERS)
    members = row(result).median.members
    expected = []
    for ticker in PEERS:
        builder = metrics._MetricBuilder(books[ticker].data)
        expected.append(builder.point("gross_margin", builder.quarters[-1].label, mode).value)
    assert (row(result).median.value, [member.ticker for member in members]) == (median(expected), PEERS)


def test_the_fifth_peer_can_change_the_first_four_companies_median(books):
    four = row(metrics.metrics_view("AAPL", peers=PEERS[:4])).median.value
    five = row(metrics.metrics_view("AAPL", peers=PEERS)).median.value
    assert five != four


def test_zero_profit_remains_an_eligible_zero_margin(books):
    change_cell(books["MSFT"].data, "operating_income", 0)
    comparison = row(metrics.metrics_view("AAPL", peers=["MSFT"]), "op_margin").median
    assert (comparison.value, comparison.count) == (0, 1)


def test_zero_revenue_is_excluded_with_a_denominator_reason(books):
    change_cell(books["MSFT"].data, "revenue", 0)
    comparison = row(metrics.metrics_view("AAPL", peers=["MSFT"])).median
    assert (comparison.count, comparison.excluded[0].ticker, "denominator" in comparison.excluded[0].reason.lower()) == (0, "MSFT", True)


def test_every_peer_formula_and_leaf_keep_the_same_verified_issuer(books):
    comparison = row(metrics.metrics_view("AAPL", "ttm", PEERS)).median
    assert comparison.count == len(PEERS) and all(
        source.cik == member.cik and source.ticker == member.ticker
        for member in comparison.members for source in member.bundle.citations)


def test_a_leaf_from_another_issuer_cannot_be_laundered_by_a_formula(books):
    builder = metrics._MetricBuilder(books["MSFT"].data)
    cell = builder.cells[("revenue", builder.quarters[-1].label)]
    builder.citations[cell.evidence_id].cik = books["AAPL"].data.cik
    comparison = row(metrics.metrics_view("AAPL", peers=["MSFT"])).median
    assert (comparison.count, comparison.excluded[0].ticker) == (0, "MSFT")


def test_missing_calculation_sources_are_excluded_instead_of_becoming_zero(books):
    book = books["MSFT"].data
    builder = metrics._MetricBuilder(book)
    missing = builder.cells[("gross_profit", builder.quarters[-1].label)].evidence_id
    book.citations = [source for source in book.citations if source.n != missing]
    comparison = row(metrics.metrics_view("AAPL", peers=["MSFT"])).median
    assert (comparison.value, comparison.count, len(comparison.excluded)) == (None, 0, 1)


def test_an_alias_does_not_weight_its_issuer_twice(books):
    alias = books["MSFT"].data.model_copy(deep=True, update={"ticker": "MSFTA"})
    for source in alias.citations:
        source.ticker = "MSFTA"
    books["MSFTA"] = SimpleNamespace(data=alias, retrieved_at=READ_AT, reason=None, retryable=False)
    result = metrics.metrics_view("AAPL", peers=["MSFT", "MSFTA", "NVDA"])
    assert ([member.ticker for member in row(result).median.members], result.peer_statuses[1].status) == (["MSFT", "NVDA"], "duplicate")


def test_an_alias_for_the_selected_issuer_is_excluded(books):
    alias = books["AAPL"].data.model_copy(deep=True, update={"ticker": "AAPLA"})
    books["AAPLA"] = SimpleNamespace(data=alias, retrieved_at=READ_AT, reason=None, retryable=False)
    result = metrics.metrics_view("AAPL", peers=["AAPLA"])
    assert (row(result).median.count, result.peer_statuses[0].status) == (0, "duplicate")


def test_unfinished_and_missing_sources_remain_distinct_and_every_exclusion_is_explained(books):
    books["MSFT"] = SimpleNamespace(data=None, retrieved_at=None, reason="Still loading. Retry this peer.", retryable=True)
    books["NVDA"] = SimpleNamespace(data=None, retrieved_at=None, reason="No indexed statements are available.", retryable=False)
    result = metrics.metrics_view("AAPL", peers=["MSFT", "NVDA", "TSLA"])
    assert ([status.status for status in result.peer_statuses], [item.ticker for item in row(result).median.excluded],
            row(result).median.count) == (["unassessed", "unavailable", "available"], ["MSFT", "NVDA"], 1)


def test_missing_loader_outcomes_are_unassessed_instead_of_silently_omitted(books):
    result = metrics.metrics_view("AAPL", peers=["UNKNOWN"])
    assert (result.peer_tickers, result.peer_statuses[0].status, row(result).median.excluded[0].ticker) == (["UNKNOWN"], "unassessed", "UNKNOWN")


@pytest.mark.parametrize("defect", ["mode", "ticker", "cik", "timestamp"])
def test_unverified_primary_snapshots_cannot_supply_a_comparison(books, defect):
    primary = books["AAPL"]
    if defect == "mode": primary.data.is_synthetic = False
    if defect == "ticker": primary.data.ticker = "MSFT"
    if defect == "cik": primary.data.cik = None
    if defect == "timestamp": primary.retrieved_at = None
    with pytest.raises(runtime.DataUnavailable):
        metrics.metrics_view("AAPL", peers=PEERS)


def test_snapshot_read_time_and_comparison_period_are_separate(books):
    result = metrics.metrics_view("AAPL", peers=["MSFT"])
    assert (result.snapshot_at, result.peer_reference_period_end, result.peer_statuses[0].snapshot_at) == (READ_AT, "2026-06-30", READ_AT)


def test_readiness_work_stays_inside_the_bounded_loader(books, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: pytest.fail("Unbounded readiness escaped the statement loader"))
    assert row(metrics.metrics_view("AAPL", peers=["MSFT"])).median.count == 1


def test_api_accepts_twenty_peers_without_silent_truncation(books):
    app = FastAPI(); app.include_router(router)
    requested = [f"PEER{index}" for index in range(20)]
    with TestClient(app) as client:
        response = client.get("/api/companies/AAPL/metrics", params={"peers": ",".join(requested)})
    assert (response.status_code, response.json()["peer_tickers"], len(response.json()["peer_statuses"])) == (200, requested, 20)


def test_oversized_requests_are_rejected_before_statement_loading(books, monkeypatch):
    monkeypatch.setattr(metric_snapshots, "load_snapshots", lambda *args: pytest.fail("Invalid scope started statement work"))
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        response = client.get("/api/companies/AAPL/metrics", params={"peers": ",".join(f"PEER{index}" for index in range(21))})
    assert response.status_code == 422
