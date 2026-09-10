"""Date estimates cannot become confirmations, consensus figures or SEC facts."""
import subprocess
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
import yfinance

from api import runtime
from api.services import calendar_earnings as earnings, calendar_earnings_worker as worker

STAMP = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def fresh_earnings_cache():
    earnings.fetch_earnings.clear()
    yield
    earnings.fetch_earnings.clear()


def test_worker_uses_only_dates_and_excludes_provider_consensus_estimates(monkeypatch):
    monkeypatch.setattr(yfinance, "Ticker", lambda _ticker: SimpleNamespace(calendar={
        "Earnings Date": [date(2026, 10, 29)], "Earnings Average": 99, "Revenue Average": 999999999,
    }))

    assert worker.read_symbol("AAPL") == {"ticker": "AAPL", "ok": True, "dates": ["2026-10-29"]}


def test_provider_date_ranges_remain_expected_with_unknown_time_and_fiscal_period(monkeypatch):
    monkeypatch.setattr(earnings, "fetch_earnings", lambda _tickers: ({
        "AAPL": {"ok": True, "dates": ["2026-10-29", "2026-11-02"]}}, STAMP, False))
    monkeypatch.setattr(earnings, "_financial_context", lambda _ticker: {})
    rows, status = earnings.earnings_calendar(("AAPL",), date(2026, 9, 7))
    event = rows[0]

    assert (event.date, event.date_end, event.status, event.time, event.fiscal_period,
            event.revenue_b, event.eps, event.expected_filings, status.availability) == (
        date(2026, 10, 29), date(2026, 11, 2), "expected", "Time unannounced", "Period unannounced",
        None, None, None, runtime.Availability.HEALTHY)


def test_latest_sec_context_is_separate_from_the_scheduled_earnings_period(monkeypatch):
    monkeypatch.setattr(earnings, "fetch_earnings", lambda _tickers: ({
        "AAPL": {"ok": True, "dates": ["2026-10-29"]}}, STAMP, False))
    monkeypatch.setattr(earnings, "_financial_context", lambda _ticker: {
        "period": "Q3 FY2026", "revenue_b": 80.5, "revenue_yoy": .05, "eps": 1.4,
    })
    rows, _status = earnings.earnings_calendar(("AAPL",), date(2026, 9, 7))

    assert (rows[0].context_period, rows[0].revenue_b, rows[0].revenue_yoy, rows[0].eps) == (
        "Q3 FY2026", 80.5, .05, 1.4)


def test_a_synthetic_context_is_rejected_even_if_returned_by_the_console(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    monkeypatch.setattr(earnings.console, "overview", lambda _ticker: {"is_synthetic": True, "revenue_b": 500})

    assert earnings._financial_context("AAPL") == {}


def test_missing_filed_facts_do_not_turn_legacy_overview_zeroes_into_results(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    monkeypatch.setattr(earnings.console, "overview", lambda _ticker: {
        "is_synthetic": False, "revenue_b": 0.0, "eps": 0.0,
        "metric_provenance": {"revenue": None, "eps": None},
    })

    assert earnings._financial_context("AAPL") == {}


def test_eps_from_a_different_quarter_is_not_attached_to_latest_revenue(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    monkeypatch.setattr(earnings.console, "overview", lambda _ticker: {
        "is_synthetic": False, "revenue_b": 80.5, "eps": 1.4,
        "metric_provenance": {"revenue": {"period": "Q2 2026"}, "eps": {"period": "Q1 2026"}},
    })
    monkeypatch.setattr(earnings.console, "metric_series", lambda *_args: [])

    assert earnings._financial_context("AAPL").get("eps") is None


def test_live_context_names_the_exact_quarter_end_instead_of_inferring_a_fiscal_quarter(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    monkeypatch.setattr(earnings.console, "overview", lambda _ticker: {
        "is_synthetic": False, "revenue_b": 41.456,
        "metric_provenance": {"revenue": {"period": "Q2 2026", "period_end": "2026-05-28"}},
    })
    monkeypatch.setattr(earnings.console, "metric_series", lambda *_args: [])

    assert earnings._financial_context("MU")["period"] == "Quarter ended 2026-05-28"


def test_legacy_subtracted_annual_eps_is_not_presented_as_a_filed_quarter(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    monkeypatch.setattr(earnings.console, "overview", lambda _ticker: {
        "is_synthetic": False, "revenue_b": 90.007, "eps": 4.8,
        "metric_provenance": {"revenue": {"period": "Q2 2026", "period_end": "2026-06-30"},
                              "eps": {"period": "Q2 2026", "period_end": "2026-06-30", "derived": True}},
    })
    monkeypatch.setattr(earnings.console, "metric_series", lambda *_args: [])

    assert earnings._financial_context("MSFT").get("eps") is None


def test_yoy_accepts_matching_fiscal_provenance_instead_of_calendar_label_parsing(monkeypatch):
    from api.services import calendar_context
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    source = {"period": "Q3 FY2026", "period_end": "2026-06-27", "unit": "USD", "sources": [{
        "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000020/aapl.htm", "accession": "0000320193-26-000020",
        "period_start": "2026-03-29", "period_end": "2026-06-27", "value": 109400000000.0, "concept": "us-gaap:Revenues"}]}
    current = calendar_context.metric_evidence(source, "revenue")
    yearly = calendar_context.metric_evidence({**source, "unit": "ratio", "derived": True, "formula": "current/prior-1"}, "revenue_yoy")
    monkeypatch.setattr(calendar_context, "growth_context", lambda *_: {"current_revenue_evidence": current, "current_revenue_b": 109.4,
        "revenue_yoy_evidence": yearly, "revenue_yoy_value": .16})
    monkeypatch.setattr(earnings.console, "overview", lambda _: {"is_synthetic": False, "revenue_b": 109.4, "revenue_yoy": 99,
        "metric_provenance": {"revenue": source, "revenue_yoy": {**source, "unit": "ratio", "derived": True, "formula": "current/prior-1"}}})
    result = earnings._financial_context("AAPL")
    assert (result["revenue_yoy"], [evidence.metric for evidence in result["context_evidence"]]) == (.16, ["revenue", "revenue_yoy"])


@pytest.mark.parametrize("mismatch", ["source", "value"])
def test_growth_is_withheld_when_the_checked_revenue_snapshot_differs_from_displayed_context(monkeypatch, mismatch):
    from api.services import calendar_context
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    source = {"period": "Q2 FY2026", "period_end": "2026-06-30", "unit": "USD", "sources": [{
        "url": "https://www.sec.gov/Archives/edgar/data/1/first.htm", "accession": "0000000001-26-000001",
        "period_start": "2026-04-01", "period_end": "2026-06-30", "value": 100000000000.0, "concept": "us-gaap:Revenues"}]}
    current = calendar_context.metric_evidence(source, "revenue")
    if mismatch == "source":
        current = current.model_copy(update={"sources": [current.sources[0].model_copy(update={"accession": "0000000001-26-000002"})]})
    monkeypatch.setattr(calendar_context, "growth_context", lambda *_: {"current_revenue_evidence": current,
        "current_revenue_b": 101 if mismatch == "value" else 100, "revenue_yoy_value": .2, "growth_streak": 8})
    monkeypatch.setattr(earnings.console, "overview", lambda _: {"is_synthetic": False, "revenue_b": 100., "revenue_yoy": .2, "metric_provenance": {"revenue": source}})
    result = earnings._financial_context("EX")
    assert (result.get("revenue_yoy"), result.get("growth_streak"), result["growth_streak_basis"]) == (None, None, "unavailable")


@pytest.mark.parametrize("metric,value,unit", [("eps", 1.0, "USD/shares"), ("revenue", 100000000000.0, "USD")])
@pytest.mark.parametrize("mismatch", [None, "value", "date", "duration", "multiple_roots"])
def test_displayed_quarter_metrics_must_match_their_source_root_value_dates_and_units(monkeypatch, metric, value, unit, mismatch):
    from api.services import calendar_context
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=True))
    monkeypatch.setattr(calendar_context, "growth_context", lambda *_: {})
    source = {"period": "Q2 FY2026", "period_end": "2026-06-30", "unit": unit, "sources": [{
        "id": "source", "url": "https://www.sec.gov/Archives/edgar/data/1/first.htm", "accession": "0000000001-26-000001",
        "period_start": "2026-04-01", "period_end": "2026-06-30", "value": value, "unit": unit,
        "concept": "us-gaap:EarningsPerShareDiluted" if metric == "eps" else "us-gaap:Revenues"}]}
    display = value / 1e9 if metric == "revenue" else value
    key = "revenue_b" if metric == "revenue" else metric
    if mismatch == "value": display = 9 if metric == "eps" else 101
    if mismatch == "date": source["sources"][0]["period_end"] = "2026-06-29"
    if mismatch == "duration": source["sources"][0]["period_start"] = "2026-01-01"
    if mismatch == "multiple_roots": source["sources"].append({**source["sources"][0], "id": "other-source"})
    monkeypatch.setattr(earnings.console, "overview", lambda _: {"is_synthetic": False, key: display, "metric_provenance": {metric: source}})
    assert earnings._financial_context("EX").get(key) == (display if mismatch is None else None)


def test_a_missing_database_does_not_trigger_a_filing_context_read(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(live_ready=False))
    monkeypatch.setattr(earnings.console, "overview", lambda _ticker: pytest.fail("Database is unavailable"))

    assert earnings._financial_context("AAPL") == {}


def test_request_deadline_keeps_completed_symbols_and_marks_missing_ones_unavailable(monkeypatch):
    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("worker", 20, output=b'{"ticker":"AAPL","ok":true,"dates":["2026-10-29"]}\n')

    monkeypatch.setattr(earnings.subprocess, "run", timeout)
    monkeypatch.setattr(earnings, "_financial_context", lambda _ticker: {})
    rows, status = earnings.earnings_calendar(("AAPL", "MSFT"), date(2026, 9, 7))

    assert ([row.ticker for row in rows], status.availability, "MSFT" in status.message,
        "deadline" in status.message) == (["AAPL"], runtime.Availability.DEGRADED, True, True)


def test_worker_capacity_is_bounded_across_simultaneous_requests(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    entered = threading.Barrier(3)
    release = threading.Event()
    calls = []

    def slow_worker(*_args, **_kwargs):
        calls.append(True)
        entered.wait(timeout=2)
        release.wait(timeout=2)
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(earnings.subprocess, "run", slow_worker)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(earnings.fetch_earnings, ("AAPL",))
        second = pool.submit(earnings.fetch_earnings, ("MSFT",))
        try:
            entered.wait(timeout=2)
            overflow = earnings.fetch_earnings(("MU",))
        finally:
            release.set()
            first.result(timeout=2)
            second.result(timeout=2)

    assert (len(calls), overflow[0], overflow[2]) == (2, {}, False)


def test_multiple_historical_dates_are_not_joined_into_an_upcoming_date_range(monkeypatch):
    monkeypatch.setattr(earnings, "fetch_earnings", lambda _tickers: ({"AAPL": {
        "ok": True, "dates": ["2026-01-29", "2026-04-29", "2026-10-29"]}}, STAMP, False))
    rows, status = earnings.earnings_calendar(("AAPL",), date(2026, 9, 7))

    assert (rows, status.availability) == ([], runtime.Availability.UNAVAILABLE)


def test_past_provider_dates_are_not_mislabeled_as_reported_earnings(monkeypatch):
    monkeypatch.setattr(earnings, "fetch_earnings", lambda _tickers: ({
        "AAPL": {"ok": True, "dates": ["2026-07-29"]}}, STAMP, False))

    assert earnings.earnings_calendar(("AAPL",), date(2026, 9, 7))[0] == []


def test_a_date_range_that_is_still_open_is_kept(monkeypatch):
    monkeypatch.setattr(earnings, "fetch_earnings", lambda _tickers: ({
        "AAPL": {"ok": True, "dates": ["2026-09-05", "2026-09-10"]}}, STAMP, False))
    monkeypatch.setattr(earnings, "_financial_context", lambda _ticker: {})

    assert len(earnings.earnings_calendar(("AAPL",), date(2026, 9, 7))[0]) == 1
