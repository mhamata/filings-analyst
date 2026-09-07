"""Financial definitions preserve source closure, dates and unknown values."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import create_app
from api.metrics_schemas import MarketObservation
from api.routes.company_metrics import router
from api.services import company_metrics as metrics, financials, market, metric_snapshots
from fa import statements


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    application = create_app()
    if "/api/companies/{ticker}/metrics" not in application.openapi()["paths"]:
        application.router.routes[0:0] = router.routes
    with TestClient(application) as client:
        yield client


@pytest.fixture
def filed_data(monkeypatch):
    monkeypatch.setenv("APP_MODE", "live")
    rows = json.loads((Path(__file__).parents[1] / "fixtures" / "apple_facts.json").read_text())
    for row in rows:
        for key in ("start_date", "end_date", "filed"):
            row[key] = date.fromisoformat(row[key]) if row[key] else None
    built = {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=320193, year_end_month=9) for kind in statements.STATEMENTS}
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY, "LIVE", "ready", False))
    monkeypatch.setattr(financials, "_live_tables", lambda ticker: ({"ticker": ticker, "company": "Apple Inc.", "cik": 320193}, deepcopy(built), []))
    data = financials.financials_view("AAPL")
    def company_data(ticker):
        snapshot = data.model_copy(deep=True, update={"ticker": ticker})
        for citation in snapshot.citations:
            citation.ticker = ticker
        return snapshot
    monkeypatch.setattr(financials, "financials_view", company_data)
    # Keep the filed-book behavior checks isolated from asynchronous loading;
    # the loader has its own concurrency and runtime-boundary suite.
    monkeypatch.setattr(metric_snapshots, "load_snapshots", lambda tickers: {
        ticker: SimpleNamespace(data=company_data(ticker), retrieved_at=datetime(2026, 9, 7, tzinfo=timezone.utc), reason=None, retryable=False)
        for ticker in tickers})
    return data


def _row(data, key):
    return next(row for row in data.rows if row.key == key)


def _builder(data):
    return metrics._MetricBuilder(data)


def test_demo_returns_all_nineteen_definitions_with_explicit_synthetic_sources(client):
    result = client.get("/api/companies/AAPL/metrics").json()
    assert (len(result["rows"]), result["is_synthetic"], result["bundle"]["is_synthetic"]) == (19, True, True)


@pytest.mark.parametrize("params", [{"mode": "annual"}, {"peers": ",".join(f"T{index}" for index in range(21))}, {"peers": "AAPL,,MSFT"}])
def test_invalid_metric_scope_is_rejected(client, params):
    assert client.get("/api/companies/AAPL/metrics", params=params).status_code == 422


def test_ttm_margin_is_a_ratio_of_flow_sums_not_an_average_of_margins(filed_data):
    builder = _builder(filed_data)
    period = builder.quarters[-1].label
    labels = builder.window(period)
    expected = sum(builder.field("gross_profit", label).value for label in labels) / sum(builder.field("revenue", label).value for label in labels)
    assert builder.point("gross_margin", period, "ttm").value == pytest.approx(expected)


def test_ttm_balances_are_not_summed_and_weighted_average_shares_remain_quarterly(filed_data):
    builder = _builder(filed_data)
    period = builder.quarters[-1].label
    assert [(builder.point(key, period, "ttm").value, builder.point(key, period, "quarterly").value) for key in ("cash_sec", "debt", "shares")] == [(builder.point(key, period, "quarterly").value,) * 2 for key in ("cash_sec", "debt", "shares")]


def test_midyear_ttm_eps_is_unavailable_instead_of_summing_quarterly_eps(filed_data):
    builder = _builder(filed_data)
    assert builder.point("eps", builder.quarters[-1].label, "ttm").value is None


def test_matching_year_end_uses_direct_annual_eps(filed_data):
    builder = _builder(filed_data)
    period = next(period for period in builder.quarters if period.label == "Q4 2025")
    expected = next(annual for annual in builder.periods.values() if annual.kind == "annual" and annual.end == period.end)
    actual = builder.point("eps", period.label, "ttm")
    assert (actual.kind, actual.value) == ("filed", builder.field("eps_diluted", expected.label).value)


def test_ttm_flow_rejects_a_missing_middle_quarter(filed_data):
    builder = _builder(filed_data)
    last = builder.quarters[-1].label
    builder.cells.pop(("revenue", builder.window(last)[1]))
    assert builder.point("revenue", last, "ttm").value is None


def test_ttm_flow_rejects_non_contiguous_dates(filed_data):
    builder = _builder(filed_data)
    last = builder.quarters[-1].label
    builder.cells[("revenue", builder.window(last)[1])].start = "2025-10-05"
    assert builder.point("revenue", last, "ttm").value is None


def test_genuine_zero_revenue_is_preserved_but_cannot_be_a_margin_denominator(filed_data):
    builder = _builder(filed_data)
    last = builder.quarters[-1].label
    cell = builder.cells[("revenue", last)]
    cell.value = builder.citations[cell.evidence_id].value = 0
    assert (builder.point("revenue", last, "quarterly").value, builder.point("gross_margin", last, "quarterly").value) == (0, None)


def test_every_displayed_formula_has_its_full_transitive_input_closure(filed_data):
    data = metrics.metrics_view("AAPL", "ttm")
    ids = {str(source.n) for source in data.bundle.citations}
    assert all(identifier in ids for source in data.bundle.citations for identifier in source.inputs or []) and all(row.latest.evidence_id in ids for row in data.rows if row.latest.value is not None)


def test_source_dependency_loss_withholds_the_affected_value(filed_data):
    builder = _builder(filed_data)
    last = builder.quarters[-1].label
    builder.citations.pop(builder.cells[("gross_profit", last)].evidence_id)
    assert builder.point("gross_margin", last, "quarterly").value is None


def test_source_from_another_company_is_not_used_in_the_metric(filed_data):
    builder = _builder(filed_data)
    last = builder.quarters[-1].label
    builder.citations[builder.cells[("revenue", last)].evidence_id].ticker = "MSFT"
    assert builder.point("revenue", last, "quarterly").value is None


def test_percent_metric_yoy_is_percentage_points_with_its_own_sources(filed_data):
    row = _row(metrics.metrics_view("AAPL"), "gross_margin")
    assert (row.yoy.unit, row.yoy.value, bool(row.yoy.evidence_id)) == ("pp", pytest.approx((row.latest.value - row.prior.value) * 100), True)


def test_peer_alias_for_the_selected_issuer_does_not_count_as_another_company(filed_data):
    # This fixture deliberately assigns every requested alias the same issuer.
    data = metrics.metrics_view("AAPL", peers=["AAPL", "MSFT", "MSFT"])
    assert (_row(data, "gross_margin").median.count, data.peer_statuses[0].status) == (0, "duplicate")


def test_peer_with_distant_fiscal_date_is_not_counted(filed_data):
    builder = _builder(filed_data)
    reference = builder.quarters[-1]
    builder.quarters = builder.quarters[:-1]
    point, reason = metrics._peer_reading(builder, "gross_margin", "quarterly", "ratio", reference)
    assert (point, "45 days" in reason) == (None, True)


def _market(**overrides):
    return MarketObservation(price=200, market_cap=3e12, currency="USD", observed_at=datetime(2026, 9, 4, 20, tzinfo=timezone.utc), source="Test observed market snapshot", message="Fixture", **overrides)


def test_price_sales_uses_unrounded_market_cap_and_actual_ttm_revenue(filed_data):
    builder = _builder(filed_data)
    figures, _ = metrics._valuation_figures(builder, _market())
    actual = next(figure for figure in figures if figure.key == "ps")
    assert actual.value == pytest.approx(3e12 / builder.point("revenue", builder.quarters[-1].label, "ttm").value)


@pytest.mark.parametrize("change", [{"currency": "GBp"}, {"observed_at": None}, {"observed_at": datetime(2024, 1, 1, tzinfo=timezone.utc)}, {"price": None}])
def test_valuation_refuses_unknown_currency_undated_or_pre_filing_market_inputs(filed_data, change):
    figures, _ = metrics._valuation_figures(_builder(filed_data), _market().model_copy(update=change))
    assert all(figure.value is None for figure in figures)


def test_valuation_keeps_market_inputs_separate_from_the_filing_bundle(filed_data):
    figures, bundle = metrics._valuation_figures(_builder(filed_data), _market())
    assert all(item.evidence_id is None and item.observed_at is not None for figure in figures for item in figure.inputs if item.source_kind == "market") and all(source.form != "market" for source in bundle.citations)


def test_zero_market_cap_is_not_reported_as_a_zero_valuation_multiple(filed_data):
    figures, _ = metrics._valuation_figures(_builder(filed_data), _market().model_copy(update={"market_cap": 0}))
    assert next(figure for figure in figures if figure.key == "ps").value is None


def _chart(days, currency="USD", scale=1):
    return SimpleNamespace(currency=currency, bars=[SimpleNamespace(session_date=day, close=(100 + index) * scale) for index, day in enumerate(days)])


def test_returns_use_matching_sessions_and_expose_actual_input_prices():
    days = [date(2026, 8, 1) + timedelta(days=index) for index in range(35)]
    company = _chart(days)
    benchmark = _chart(days[:-1], scale=2)
    row = metrics._performance_rows(company, benchmark)[0]
    assert (row.end_date, row.company_end, row.benchmark_end, row.relative_pp) == ("2026-09-03", 133, 266, 0)


def test_insufficient_price_history_does_not_masquerade_as_five_year_performance():
    days = [date(2026, 8, 1) + timedelta(days=index) for index in range(35)]
    assert metrics._performance_rows(_chart(days), _chart(days))[-1].company_return is None


def test_two_daily_closes_cannot_be_reported_as_one_week_performance():
    days = [date(2026, 9, 3), date(2026, 9, 4)]
    assert metrics._performance_rows(_chart(days), _chart(days))[0].company_return is None


def test_different_market_currencies_do_not_produce_unadjusted_relative_returns():
    days = [date(2026, 8, 1) + timedelta(days=index) for index in range(35)]
    assert all(row.relative_pp is None for row in metrics._performance_rows(_chart(days), _chart(days, "EUR")))


def test_market_observation_preserves_raw_values_and_actual_quote_time():
    retrieved = datetime(2026, 9, 7, tzinfo=timezone.utc)
    result = market._raw_observation({"regularMarketPrice": 201.1234, "marketCap": 3000123456789, "currency": "USD", "regularMarketTime": datetime(2026, 9, 4, 20, tzinfo=timezone.utc).timestamp()}, "AAPL", retrieved)
    assert (result["market_cap"], result["observed_at"], result["retrieved_at"]) == (3000123456789, "2026-09-04T20:00:00+00:00", "2026-09-07T00:00:00+00:00")


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1, True, "200"])
def test_market_observation_refuses_non_finite_or_untyped_numeric_inputs(bad):
    result = market._raw_observation({"regularMarketPrice": bad, "marketCap": bad, "currency": "USD", "regularMarketTime": bad}, "AAPL", datetime.now(timezone.utc))
    assert (result["price"], result["market_cap"], result["observed_at"]) == (None, None, None)


def test_demo_market_panel_never_calls_a_live_provider(client, monkeypatch):
    monkeypatch.setattr(market, "stats", lambda ticker: pytest.fail("Demo accessed a live quote"))
    result = client.get("/api/companies/AAPL/valuation-performance").json()
    assert (result["is_synthetic"], len(result["performance"]), result["benchmark"]) == (True, 6, "SPY · S&P 500 ETF")


def test_market_summary_from_a_different_company_is_not_used():
    result = market._raw_observation({"symbol": "MSFT", "regularMarketPrice": 200, "marketCap": 3e12}, "AAPL", datetime.now(timezone.utc))
    assert (result["price"], result["market_cap"]) == (None, None)


def test_debt_ebitda_displays_the_trailing_flow_window_not_just_the_final_quarter(filed_data):
    row = _row(metrics.metrics_view("AAPL"), "debt_ebitda")
    assert (row.latest.period_start, row.latest.period_end) == ("2025-06-29", "2026-06-27")


def test_unavailable_live_mode_does_not_fall_back_to_demo_metrics(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.resolve_runtime_status(runtime.AppMode.LIVE, None))
    monkeypatch.setattr(financials, "_demo_tables", lambda ticker: pytest.fail("Live mode used demo statements"))
    assert client.get("/api/companies/AAPL/metrics").status_code == 503


def test_timed_out_market_summary_is_unavailable_without_queuing_duplicate_work(monkeypatch):
    class Pending:
        def done(self):
            return False
        def result(self, timeout):
            raise TimeoutError("Provider still pending")
    pending = {"AAPL": Pending(), "MSFT": Pending()}
    monkeypatch.setattr(metrics, "_QUOTE_PENDING", pending)
    monkeypatch.setattr(metrics._QUOTE_EXECUTOR, "submit", lambda *args: pytest.fail("Queued another market summary"))
    assert (metrics._bounded_stats("AAPL"), metrics._bounded_stats("NVDA"), len(pending)) == (None, None, 2)


def test_adding_raw_market_inputs_preserves_existing_statistics_and_profile(monkeypatch):
    monkeypatch.setattr(market, "HAVE_YFINANCE", True)
    monkeypatch.setattr(market, "_yf", SimpleNamespace(Ticker=lambda ticker: SimpleNamespace(info={"symbol": ticker, "regularMarketPrice": 201.1234, "marketCap": 3000123456789, "currency": "USD", "regularMarketTime": datetime(2026, 9, 4, 20, tzinfo=timezone.utc).timestamp(), "sector": "Technology", "longBusinessSummary": "Saved company profile"})))
    result = market.stats.__wrapped__("AAPL")
    assert (next(row["value"] for row in result["rows"] if row["label"] == "Market cap"), result["profile"]["summary"], result["observation"]["market_cap"]) == ("3.000T", "Saved company profile", 3000123456789)
