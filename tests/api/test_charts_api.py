"""Source-shaped OHLCV validation, trust boundaries and chart route behavior."""
from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace
from contextlib import contextmanager

import pytest

from api import runtime
from api.services import charts

CHECKED = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)


def source_payload():
    # The documented Yahoo chart shape, with intentionally tiny arithmetic.
    return {"chart": {"error": None, "result": [{
        "meta": {"symbol": "AAPL", "currency": "USD", "exchangeTimezoneName": "America/New_York", "dataGranularity": "1d"},
        "timestamp": [1788442200, 1788528600],
        "indicators": {"quote": [{"open": [100, 104], "high": [106, 110], "low": [99, 103],
                                    "close": [104, 108], "volume": [1000, 2000]}],
                       "adjclose": [{"adjclose": [52, 54]}]},
    }]}}


@pytest.fixture(autouse=True)
def clean_chart_caches():
    for cache in (charts._daily, charts._intraday, charts._filing_markers):
        cache.clear()
    yield
    for cache in (charts._daily, charts._intraday, charts._filing_markers):
        cache.clear()


def test_demo_chart_exposes_synthetic_ohlcv_without_filing_evidence(demo_client, monkeypatch):
    monkeypatch.setattr(charts, "_fetch", lambda *_: pytest.fail("Demo must not read prices"))
    body = demo_client.get("/api/market/AAPL/bars").json()
    assert (body["is_synthetic"], body["source_url"], body["markers"], body["range"], body["interval"], len(body["bars"])) == (True, None, [], "6M", "1d", 132)


@pytest.mark.parametrize("range_key,interval", list(charts.DEFAULT_INTERVALS.items()))
def test_each_special_range_uses_its_supported_default_interval(demo_client, range_key, interval):
    assert demo_client.get(f"/api/market/AAPL/bars?range={range_key}").json()["interval"] == interval


@pytest.mark.parametrize("query", ["range=1D&interval=1d", "range=MAX&interval=5m", "range=1D&adjustment=splits_and_dividends", "range=ALL", "interval=2m", "adjustment=raw"])
def test_unsupported_chart_options_return_422_before_provider_reads(demo_client, query):
    assert demo_client.get(f"/api/market/AAPL/bars?{query}").status_code == 422


def test_lowercase_tickers_are_normalized(demo_client):
    assert demo_client.get("/api/market/aapl/bars").json()["ticker"] == "AAPL"


def test_live_price_failure_never_leaks_synthetic_bars(live_client, monkeypatch):
    monkeypatch.setattr(charts, "_daily", lambda *_: (None, CHECKED, "Price source unavailable."))
    body = live_client.get("/api/market/AAPL/bars").json()
    assert (body["is_synthetic"], body["bars"], body["availability"], body["as_of"], body["message"]) == (False, [], "unavailable", None, "Price source unavailable.")


def test_auto_mode_uses_the_effective_runtime_decision(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    assert charts.chart_view("AAPL").is_synthetic is True


def test_live_chart_remains_available_when_filing_database_is_offline(live_client, monkeypatch):
    monkeypatch.setattr(charts, "_daily", lambda *_: (source_payload(), CHECKED, None))
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE, live_ready=False))
    body = live_client.get("/api/market/AAPL/bars").json()
    assert (body["availability"], len(body["bars"]), body["is_synthetic"], body["markers"], body["marker_message"]) == (
        "healthy", 2, False, [], "Filing markers are unavailable while the filing database is offline.")


def test_dividend_adjustment_scales_all_prices_but_never_volume():
    bars, _, _ = charts.parse_price_bars(source_payload(), "AAPL", "1d", "splits_and_dividends")
    assert (bars[0].open, bars[0].high, bars[0].low, bars[0].close, bars[0].volume) == (50, 53, 49.5, 52, 1000)


def test_split_adjusted_mode_preserves_provider_ohlcv():
    bars, _, _ = charts.parse_price_bars(source_payload(), "AAPL", "1d", "splits")
    assert (bars[0].open, bars[0].high, bars[0].low, bars[0].close, bars[0].volume) == (100, 106, 99, 104, 1000)


@pytest.mark.parametrize("field,value", [("open", None), ("high", 50), ("low", 200), ("close", float("inf")), ("open", True)])
def test_invalid_or_inconsistent_ohlc_rows_are_discarded(field, value):
    payload = source_payload()
    payload["chart"]["result"][0]["indicators"]["quote"][0][field][0] = value
    bars, _, discarded = charts.parse_price_bars(payload, "AAPL", "1d", "splits")
    assert (len(bars), discarded, bars[0].close) == (1, 1, 108)


@pytest.mark.parametrize("volume", [None, -1, float("nan"), True])
def test_missing_or_invalid_volume_stays_unknown_without_losing_prices(volume):
    payload = source_payload()
    payload["chart"]["result"][0]["indicators"]["quote"][0]["volume"][0] = volume
    assert charts.parse_price_bars(payload, "AAPL", "1d", "splits")[0][0].volume is None


def test_bar_order_is_chronological_even_when_source_order_is_not():
    payload = source_payload()
    payload["chart"]["result"][0]["timestamp"].reverse()
    bars = charts.parse_price_bars(payload, "AAPL", "1d", "splits")[0]
    assert [bar.close for bar in bars] == [108, 104]


def test_duplicate_timestamps_keep_the_last_source_revision_once():
    payload = source_payload()
    payload["chart"]["result"][0]["timestamp"] = [1788442200, 1788442200]
    bars, _, discarded = charts.parse_price_bars(payload, "AAPL", "1d", "splits")
    assert (len(bars), bars[0].close, discarded) == (1, 108, 1)


def test_exchange_session_date_uses_source_timezone_instead_of_host_timezone():
    payload = source_payload()
    payload["chart"]["result"][0]["timestamp"][0] = datetime(2026, 9, 4, 1, tzinfo=timezone.utc).timestamp()
    assert charts.parse_price_bars(payload, "AAPL", "1d", "splits")[0][0].session_date == date(2026, 9, 3)


@pytest.mark.parametrize("field,value", [("symbol", "MSFT"), ("currency", None), ("dataGranularity", "1wk"), ("exchangeTimezoneName", None)])
def test_source_identity_units_and_interval_must_be_known(field, value):
    payload = source_payload()
    payload["chart"]["result"][0]["meta"][field] = value
    with pytest.raises(ValueError):
        charts.parse_price_bars(payload, "AAPL", "1d", "splits")


def test_unavailable_adjusted_close_does_not_silently_fall_back_to_unadjusted_prices():
    payload = source_payload()
    payload["chart"]["result"][0]["indicators"].pop("adjclose")
    with pytest.raises(ValueError, match="did not supply dividend-adjusted prices"):
        charts.parse_price_bars(payload, "AAPL", "1d", "splits_and_dividends")


def test_live_partial_rows_are_labelled_degraded(live_client, monkeypatch):
    payload = source_payload()
    payload["chart"]["result"][0]["indicators"]["quote"][0]["open"][0] = None
    monkeypatch.setattr(charts, "_daily", lambda *_: (payload, CHECKED, None))
    monkeypatch.setattr(charts, "_filing_markers", lambda *_: ([], "No registered filings."))
    body = live_client.get("/api/market/AAPL/bars").json()
    assert (body["availability"], body["discarded_rows"], body["retrieved_at"], len(body["bars"])) == ("degraded", 1, "2026-09-07T12:00:00Z", 1)


def test_concurrent_download_capacity_is_bounded(monkeypatch):
    monkeypatch.setattr(charts, "_FETCH_SLOTS", SimpleNamespace(acquire=lambda **_: False))
    assert charts._fetch("AAPL", "6M", "1d")[2] == "Price provider is busy. Please retry shortly."


def test_large_provider_responses_stop_before_json_parsing(monkeypatch):
    class Response:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def iter_content(self, _): yield b"x" * (charts.MAX_RESPONSE_BYTES + 1)
    monkeypatch.setattr(charts.requests, "get", lambda *_, **__: Response())
    assert charts._fetch("AAPL", "6M", "1d")[2] == "Price response exceeded the download limit."


def test_price_requests_use_fixed_host_timeouts_and_no_redirects(monkeypatch):
    captured = {}
    class Response:
        status_code = 403
        def __enter__(self): return self
        def __exit__(self, *_): pass
    def fetch(url, **options):
        captured.update(url=url, **options)
        return Response()
    monkeypatch.setattr(charts.requests, "get", fetch)
    charts._fetch("AAPL", "6M", "1d")
    assert (captured["url"], captured["timeout"], captured["allow_redirects"], captured["params"]["includePrePost"]) == (
        "https://query1.finance.yahoo.com/v8/finance/chart/AAPL", (3, 8), False, "false")


def test_max_history_uses_explicit_dates_so_yahoo_does_not_change_monthly_to_quarterly(monkeypatch):
    captured = {}
    class Response:
        status_code = 403
        def __enter__(self): return self
        def __exit__(self, *_): pass
    def fetch(_url, **options):
        captured.update(options["params"])
        return Response()
    monkeypatch.setattr(charts.requests, "get", fetch)
    charts._fetch("AAPL", "MAX", "1mo")
    assert ("range" in captured, captured["period2"] - captured["period1"], captured["interval"]) == (False, 3_122_064_000, "1mo")


def test_successful_history_reads_are_reused(monkeypatch):
    calls = []
    monkeypatch.setattr(charts, "_fetch", lambda *args: (calls.append(args) or deepcopy(source_payload()), CHECKED, None))
    charts._daily("AAPL", "6M", "1d")
    charts._daily("AAPL", "6M", "1d")
    assert len(calls) == 1


def test_real_filing_markers_keep_exact_accessions_and_only_earnings_8ks(live, monkeypatch):
    @contextmanager
    def connection(): yield object()
    base = {"accession": "0000320193-26-000001", "cik": 320193, "filing_date": date(2026, 9, 4), "primary_doc": "aapl.htm", "can_read": True}
    monkeypatch.setattr(charts.documents, "_connection", connection)
    monkeypatch.setattr(charts.documents, "_query", lambda *_: [dict(base, form="10-Q", items=""), dict(base, accession="earnings", form="8-K", items="2.02, 9.01"), dict(base, accession="other", form="8-K", items="5.02")])
    markers, _ = charts._filing_markers("AAPL", date(2026, 9, 1), date(2026, 9, 7))
    assert [(marker.id, marker.label) for marker in markers] == [(base["accession"], "Q"), ("earnings", "E")]


def test_synthetic_weekly_bars_aggregate_calendar_weeks():
    daily = charts._demo_bars("AAPL", "1M", "1d")
    weekly = charts._demo_bars("AAPL", "1M", "1wk")
    week = [bar for bar in daily if bar.session_date.isocalendar()[:2] == daily[0].session_date.isocalendar()[:2]]
    assert (weekly[0].open, weekly[0].high, weekly[0].low, weekly[0].close, weekly[0].volume) == (
        week[0].open, max(bar.high for bar in week), min(bar.low for bar in week), week[-1].close, sum(bar.volume for bar in week))


def test_monthly_dividend_adjustment_happens_before_aggregation(live, monkeypatch):
    payload = source_payload()
    payload["chart"]["result"][0]["indicators"]["adjclose"][0]["adjclose"] = [52, 108]
    monkeypatch.setattr(charts, "_daily", lambda *_: (payload, CHECKED, None))
    monkeypatch.setattr(charts, "_filing_markers", lambda *_: ([], "No registered filings."))
    result = charts.chart_view("AAPL", "1M", "1mo", "splits_and_dividends")
    assert (result.bars[0].open, result.bars[0].high, result.bars[0].low, result.bars[0].close, result.bars[0].volume) == (50, 110, 49.5, 108, 3000)


def test_aggregate_volume_stays_unknown_if_any_day_is_missing():
    bars = charts.parse_price_bars(source_payload(), "AAPL", "1d", "splits")[0]
    bars[0].volume = None
    assert charts.aggregate_price_bars(bars, "1wk")[0].volume is None


def test_weekly_markers_include_filings_through_the_last_observed_daily_bar(live, monkeypatch):
    payload = source_payload()
    captured = []
    monkeypatch.setattr(charts, "_daily", lambda *_: (payload, CHECKED, None))
    monkeypatch.setattr(charts, "_filing_markers", lambda *args: (captured.append(args) or [], "Registered filings."))
    charts.chart_view("AAPL", "1M", "1wk", "splits")
    assert captured[0][2] == date(2026, 9, 4)


def test_aggregated_chart_retains_the_last_actual_daily_observation(live, monkeypatch):
    monkeypatch.setattr(charts, "_daily", lambda *_: (source_payload(), CHECKED, None))
    monkeypatch.setattr(charts, "_filing_markers", lambda *_: ([], "Registered filings."))
    result = charts.chart_view("AAPL", "1M", "1mo", "splits")
    assert result.price_window_end == date(2026, 9, 4)
