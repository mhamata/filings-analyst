from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from api.services import charts, market, market_context


NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)


def epoch(day):
    return datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()


def test_estimated_earnings_keeps_both_endpoints_and_does_not_claim_confirmation():
    result = market_context.estimated_earnings({"earningsTimestampStart": epoch("2026-09-29"), "earningsTimestampEnd": epoch("2026-10-01")}, NOW)
    assert (result["date"], result["date_end"], "unverified" in result["note"]) == ("2026-09-29", "2026-10-01", True)


@pytest.mark.parametrize("info", [
    {"earningsTimestampStart": epoch("2026-09-29")},
    {"earningsTimestampEnd": epoch("2026-09-29")},
    {"earningsTimestampStart": epoch("2026-10-01"), "earningsTimestampEnd": epoch("2026-09-29")},
    {"earningsTimestamp": epoch("2026-08-29")},
    {"earningsTimestamp": True}, {"earningsTimestamp": float("inf")},
])
def test_missing_reversed_stale_or_invalid_dates_never_become_upcoming_earnings(info):
    assert market_context.estimated_earnings(info, NOW) is None


def test_an_explicit_single_estimated_date_remains_a_single_date():
    assert market_context.estimated_earnings({"earningsTimestamp": epoch("2026-09-29")}, NOW)["date_end"] is None


def test_ranges_retain_the_statistics_quote_without_clamping_its_value():
    assert market_context.quote_ranges({"regularMarketPrice": 110, "dayLow": 90, "dayHigh": 105}, "GBp") == [
        {"label": "Day range", "low": 90, "high": 105, "value": 110, "currency": "GBp"}]


@pytest.mark.parametrize("info,currency", [({"regularMarketPrice": 100, "dayLow": 105, "dayHigh": 90}, "USD"),
    ({"regularMarketPrice": 100, "dayLow": 90, "dayHigh": float("nan")}, "USD"),
    ({"regularMarketPrice": 100, "dayLow": 90, "dayHigh": 105}, None)])
def test_ambiguous_price_ranges_are_not_drawn(info, currency):
    assert market_context.quote_ranges(info, currency) == []


def volume_fixture(monkeypatch, *, missing=False, duplicate=False, provider_error=False):
    # The quote session is Sep4; the current day's enormous volume must never
    # inflate the prior-session denominator or be borrowed as the numerator.
    end = datetime(2026, 9, 4, 13, 30, tzinfo=timezone.utc)
    moments = [end - timedelta(days=day) for day in range(20, -1, -1)]
    volumes = [100.] * 20 + [999_999.]
    if missing:
        volumes[0] = None
    if duplicate:
        moments[1] = moments[0]
    payload = {"chart": {"result": [{"meta": {"symbol": "AAPL", "dataGranularity": "1d", "currency": "USD", "exchangeTimezoneName": "America/New_York"},
        "timestamp": [moment.timestamp() for moment in moments], "indicators": {"quote": [{"open": [1.] * 21, "high": [1.] * 21,
        "low": [1.] * 21, "close": [1.] * 21, "volume": volumes}]}}]}}
    if provider_error:
        payload["chart"]["error"] = {"code": "Not Found"}
    monkeypatch.setattr(charts, "_daily", lambda *args: (payload, NOW, None))


def test_relative_volume_uses_twenty_prior_sessions_and_the_dated_quote_volume(monkeypatch):
    volume_fixture(monkeypatch)
    result = market_context.volume_context("AAPL", {"observed_at": "2026-09-04T16:00:00+00:00"}, 250)
    assert (result["average"], result["current"], result["relative"], result["sessions"], result["to_date"]) == (100, 250, 2.5, 20, "2026-09-03")


@pytest.mark.parametrize("options", [{"missing": True}, {"duplicate": True}, {"provider_error": True}])
def test_missing_or_duplicate_volume_sessions_withhold_the_average(monkeypatch, options):
    volume_fixture(monkeypatch, **options)
    assert market_context.volume_context("AAPL", {"observed_at": "2026-09-04T16:00:00+00:00"}, 250)["average"] is None


def test_undated_quote_does_not_trigger_a_history_request(monkeypatch):
    monkeypatch.setattr(charts, "_daily", lambda *args: pytest.fail("Requested history for an undated quote"))
    assert market_context.volume_context("AAPL", {}, 250)["relative"] is None


@pytest.mark.parametrize("payload", [[], {"chart": []}, {"chart": None}])
def test_malformed_history_json_withholds_volume_instead_of_crashing(monkeypatch, payload):
    monkeypatch.setattr(charts, "_daily", lambda *args: (payload, NOW, None))
    assert market_context.volume_context("AAPL", {"observed_at": "2026-09-04T16:00:00+00:00"}, 250)["relative"] is None


def stats_result(monkeypatch, **values):
    monkeypatch.setattr(market, "HAVE_YFINANCE", True)
    monkeypatch.setattr(market, "_yf", SimpleNamespace(Ticker=lambda ticker: SimpleNamespace(info={"symbol": ticker, **values})))
    return market.stats.__wrapped__("AAPL")


def test_statistics_quote_time_is_distinct_from_retrieval_and_short_interest_date(monkeypatch):
    result = stats_result(monkeypatch, regularMarketTime=epoch("2026-09-04"), dateShortInterest=epoch("2026-08-15"), sharesShort=12345, shortPercentOfFloat=.123)
    assert (result["quote_observed_at"], result["retrieved_at"] != result["quote_observed_at"], result["rows"][-1]) == (
        "2026-09-04T00:00:00+00:00", True, {"label": "Short interest / float · as of 2026-08-15", "value": "12.30%"})


def test_short_interest_without_a_source_date_is_not_displayed(monkeypatch):
    assert stats_result(monkeypatch, sharesShort=12345, shortPercentOfFloat=.123)["rows"] == []


def test_statistics_for_another_symbol_are_rejected(monkeypatch):
    assert stats_result(monkeypatch, symbol="MSFT", regularMarketPrice=100) is None


def test_demo_dollar_change_recomputes_from_the_same_prior_close():
    quote = market.demo_quote("AAPL")
    assert quote["change"] == pytest.approx(quote["price"] - quote["previous_close"])


def test_demo_statistics_reuse_chart_volume_without_external_requests(monkeypatch):
    monkeypatch.setattr(charts, "_daily", lambda *args: pytest.fail("Demo requested market history"))
    result = market_context.demo_statistics("AAPL")
    assert result["volume_context"]["current"] == charts._demo_bars("AAPL", "3M", "1d")[-1].volume
