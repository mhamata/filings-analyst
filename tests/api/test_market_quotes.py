"""Quote provenance comes from one provider response, without invented units or times."""
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api.routes.market import router
from api.services import charts, market

RETRIEVED = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
OBSERVED = datetime(2026, 9, 4, 20, tzinfo=timezone.utc)


def metadata(**changes):
    return {"symbol": "AAPL", "currency": "USD", "regularMarketPrice": 101.5,
            "previousClose": 100, "regularMarketTime": OBSERVED.timestamp(), **changes}


def test_quote_preserves_provider_observation_and_retrieval_as_distinct_times():
    result = market.quote_from_metadata(metadata(), "AAPL", RETRIEVED)
    assert (result["price"], result["observed_at"], result["retrieved_at"], result["change_pct"]) == (101.5, OBSERVED.isoformat(), RETRIEVED.isoformat(), pytest.approx(1.5))


@pytest.mark.parametrize("currency", [None, "", " dollars ", "US", 123])
def test_missing_or_invalid_currency_does_not_become_usd(currency):
    assert market.quote_from_metadata(metadata(currency=currency), "AAPL", RETRIEVED) is None


def test_quote_retains_pence_currency_case():
    assert market.quote_from_metadata(metadata(currency="GBp"), "AAPL", RETRIEVED)["currency"] == "GBp"


@pytest.mark.parametrize("change", [{"symbol": "MSFT"}, {"symbol": None}, {"regularMarketPrice": float("nan")}, {"regularMarketPrice": True}, {"previousClose": 0}, {"previousClose": float("inf")}])
def test_invalid_price_or_company_identity_makes_the_quote_unavailable(change):
    assert market.quote_from_metadata(metadata(**change), "AAPL", RETRIEVED) is None


@pytest.mark.parametrize("timestamp", [None, 0, True, "September 4", float("inf"), RETRIEVED.timestamp()+3600])
def test_unknown_quote_time_is_not_replaced_with_retrieval_or_bar_time(timestamp):
    assert market.quote_from_metadata(metadata(regularMarketTime=timestamp), "AAPL", RETRIEVED)["observed_at"] is None


def test_previous_close_can_come_from_the_explicit_chart_metadata_field():
    assert market.quote_from_metadata(metadata(previousClose=None, chartPreviousClose=100), "AAPL", RETRIEVED)["previous_close"] == 100


def test_live_quote_reuses_the_bounded_chart_read_and_its_original_retrieval_time(monkeypatch):
    calls = []
    def read(ticker, range_key, interval):
        calls.append((ticker, range_key, interval))
        return {"chart": {"result": [{"meta": metadata()}]}}, RETRIEVED, None
    monkeypatch.setattr(charts, "_intraday", read)
    result = market.live_quote("AAPL")
    assert (calls, result["retrieved_at"]) == ([("AAPL", "1D", "5m")], RETRIEVED.isoformat())


def test_provider_error_cannot_leak_a_stale_quote_payload(monkeypatch):
    monkeypatch.setattr(charts, "_intraday", lambda *_: ({"chart": {"result": [{"meta": metadata()}], "error": {"code": "error"}}}, RETRIEVED, None))
    assert market.live_quote("AAPL") is None


def test_invalid_symbols_do_not_reach_a_provider(monkeypatch):
    monkeypatch.setattr(charts, "_intraday", lambda *_: pytest.fail("Invalid symbols must not reach the provider"))
    assert market.live_quote("AAPL?url=other") is None


def test_live_route_returns_503_instead_of_default_currency(live, monkeypatch):
    monkeypatch.setattr(charts, "_intraday", lambda *_: ({"chart": {"result": [{"meta": metadata(currency=None)}]}}, RETRIEVED, None))
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        assert client.get("/api/market/AAPL/quote").status_code == 503


def test_live_route_serializes_only_verified_quote_timestamps(live, monkeypatch):
    monkeypatch.setattr(charts, "_intraday", lambda *_: ({"chart": {"result": [{"meta": metadata()}]}}, RETRIEVED, None))
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        body = client.get("/api/market/AAPL/quote").json()
    assert (body["observed_at"], body["retrieved_at"], body["is_synthetic"]) == ("2026-09-04T20:00:00Z", "2026-09-07T12:00:00Z", False)


def test_demo_quote_does_not_claim_live_observation_times(demo_client, monkeypatch):
    monkeypatch.setattr(charts, "_intraday", lambda *_: pytest.fail("Demo must remain offline"))
    body = demo_client.get("/api/market/AAPL/quote").json()
    assert (body["is_synthetic"], body["observed_at"], body["retrieved_at"]) == (True, None, None)
