"""Calendar behavior and the boundary between fixture and live data."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import deps
from api.main import app
from api.calendar_schemas import CalendarFeedStatus
from api.services import calendar_announcements, calendar_company_ir, calendar_earnings, calendar_sources
from api.runtime import Availability
from fa import demo_data


def test_demo_calendar_labels_its_source_and_fixed_reference_date(demo_client):
    response = demo_client.get("/api/calendar")
    body = response.json()

    assert (response.status_code, body["source"], body["availability"],
            body["is_synthetic"], body["as_of"], body["timezone"]) == (
        200, "DEMO · SYNTHETIC", "healthy", True, "2026-09-06", "America/New_York")


def test_demo_calendar_explains_that_dates_and_figures_are_unverified(demo_client):
    assert "not verified live data" in demo_client.get("/api/calendar").json()["message"]


def test_earnings_calendar_includes_every_company_from_the_prototype(demo_client):
    rows = demo_client.get("/api/calendar").json()["earnings"]

    assert {row["ticker"] for row in rows if row["status"] != "reported"} == {
        "MU", "NFLX", "TSLA", "GOOGL", "F", "MSFT", "META", "HOOD", "AAPL", "AMZN", "NVDA"}


def test_earnings_calendar_distinguishes_confirmed_and_expected_demo_dates(demo_client):
    rows = demo_client.get("/api/calendar").json()["earnings"]

    assert {row["ticker"]: (row["date"], row["time"], row["status"])
            for row in rows if row["ticker"] in {"MU", "F"}} == {
        "MU": ("2026-09-23", "After close", "confirmed"),
        "F": ("2026-10-27", "Before open", "expected"),
    }


@pytest.mark.parametrize("ticker", list(demo_data.COMPANIES))
def test_earnings_context_matches_the_company_console_with_its_own_period(demo_client, ticker):
    rows = demo_client.get("/api/calendar").json()["earnings"]
    event = next(row for row in rows if row["ticker"] == ticker and row["status"] != "reported")
    overview = demo_client.get(f"/api/companies/{ticker}/overview").json()

    assert (event["revenue_b"], event["revenue_yoy"], event["eps"], event["context_period"]) == (
        overview["revenue_b"], overview["revenue_yoy"], overview["eps"], overview["period"])


@pytest.mark.parametrize("ticker", ["MU", "F", "HOOD"])
def test_missing_company_context_remains_unknown_instead_of_zero(demo_client, ticker, monkeypatch):
    # These companies now have complete samples; remove one explicitly to keep
    # testing the unknown-context behavior rather than the old fixture inventory.
    monkeypatch.delitem(demo_data.COMPANIES, ticker)
    rows = demo_client.get("/api/calendar").json()["earnings"]
    event = next(row for row in rows if row["ticker"] == ticker)

    assert [event[field] for field in (
            "revenue_b", "revenue_yoy", "eps", "growth_streak", "new_risks", "context_period")] == [None] * 6


def test_recent_earnings_use_the_existing_synthetic_release_dates(demo_client):
    rows = demo_client.get("/api/calendar").json()["earnings"]
    expected = {
        ticker: datetime.strptime(next(filing["date"] for filing in demo_data.filings_for(ticker)
                                       if filing["form"] == "8-K"), "%b %d, %Y").date().isoformat()
        for ticker in demo_data.COMPANIES
    }

    assert {row["ticker"]: row["date"] for row in rows if row["status"] == "reported"} == expected


def test_economic_calendar_preserves_the_prototype_release_schedule(demo_client):
    rows = demo_client.get("/api/calendar").json()["economic"]

    assert (len(rows), rows[0]["date"], rows[0]["title"], rows[-1]["date"], rows[-1]["title"]) == (
        21, "2026-09-10", "Consumer Price Index · August", "2026-11-06", "Employment situation · October")


def test_rate_events_carry_the_company_exposures_used_by_watchlist_filters(demo_client):
    rows = demo_client.get("/api/calendar").json()["economic"]
    event = next(row for row in rows if row["title"] == "FOMC decision, projections and press conference")

    assert (event["time"], event["importance"], event["topic"], event["exposed_tickers"]) == (
        "14:00", "high", "rates", ["HOOD", "F", "TSLA", "AAPL"])


def test_missing_previous_readings_are_null(demo_client):
    rows = demo_client.get("/api/calendar").json()["economic"]

    assert next(row for row in rows if row["title"] == "FOMC minutes · September meeting")["previous"] is None


def test_demo_events_never_present_an_external_link_as_evidence(demo_client):
    body = demo_client.get("/api/calendar").json()

    assert all(event["source_url"] is None for event in [*body["earnings"], *body["economic"]])


def test_calendar_event_ids_are_unique(demo_client):
    body = demo_client.get("/api/calendar").json()
    identifiers = [event["id"] for event in [*body["earnings"], *body["economic"]]]

    assert len(identifiers) == len(set(identifiers))


@pytest.mark.parametrize(("mode", "database_healthy"), [("live", True), ("live", False), ("auto", True)])
def test_effective_live_mode_keeps_calendars_unavailable_without_leaking_fixtures(monkeypatch, mode, database_healthy):
    monkeypatch.setenv("APP_MODE", mode)
    monkeypatch.setattr(deps, "backend", lambda: SimpleNamespace(readiness=lambda: database_healthy))

    def fixture_access_is_forbidden(_ticker):
        raise AssertionError("Live calendars must never read demo figures")

    monkeypatch.setattr(demo_data, "overview", fixture_access_is_forbidden)
    failed_feed = CalendarFeedStatus(id="test", name="Unavailable provider", source_url="https://www.bea.gov/news/schedule",
                                    availability=Availability.UNAVAILABLE, event_count=0,
                                    checked_at=datetime.now(timezone.utc), message="Provider unavailable")
    monkeypatch.setattr(calendar_sources, "economic_calendar", lambda _today: ([], [failed_feed]))
    monkeypatch.setattr(calendar_earnings, "earnings_calendar", lambda _tickers, _today: ([], failed_feed))
    monkeypatch.setattr(calendar_announcements, "confirmed_earnings", lambda _tickers, _today: ([], failed_feed))
    monkeypatch.setattr(calendar_company_ir, "official_earnings", lambda _tickers, _today: ([], failed_feed))
    with TestClient(app) as client:
        response = client.get("/api/calendar")
        body = response.json()

    # Live adapters replace the old disconnected-feed placeholder; failures still never leak demo data.
    assert (response.status_code, body["earnings"], body["economic"],
            body["availability"], body["is_synthetic"]) == (200, [], [], "unavailable", False)


def test_auto_fallback_uses_the_runtime_demo_decision_with_calendar_specific_availability(monkeypatch):
    monkeypatch.setenv("APP_MODE", "auto")
    monkeypatch.setattr(deps, "backend", lambda: None)
    with TestClient(app) as client:
        runtime_info = client.get("/api/runtime").json()
        calendar = client.get("/api/calendar").json()

    assert (runtime_info["mode"], runtime_info["availability"], calendar["is_synthetic"],
            calendar["availability"], len(calendar["economic"])) == (
        "demo", "degraded", True, "healthy", 21)


def test_calendar_query_normalizes_and_filters_requested_tickers(demo_client):
    rows = demo_client.get("/api/calendar", params={"tickers": "aapl, msft,AAPL"}).json()["earnings"]

    assert {row["ticker"] for row in rows} == {"AAPL", "MSFT"}


@pytest.mark.parametrize("tickers", ["AAPL,", "../AAPL", ",", "LONGSYMBOL1234", ",".join(f"T{index}" for index in range(21))])
def test_calendar_rejects_invalid_or_excessive_ticker_queries(demo_client, tickers):
    assert demo_client.get("/api/calendar", params={"tickers": tickers}).status_code == 422


def test_live_calendars_work_independently_of_filing_database_health(monkeypatch):
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.setattr(deps, "backend", lambda: None)
    checked_at = datetime.now(timezone.utc)
    event = calendar_sources._event("BEA", "GDP", checked_at, calendar_sources.BEA_URL)
    published = CalendarFeedStatus(id="bea", name="BEA", source_url=calendar_sources.BEA_URL,
                                   availability=Availability.HEALTHY, event_count=1,
                                   checked_at=checked_at, message="Published schedule retrieved")
    failed = published.model_copy(update={"id": "yahoo", "event_count": 0, "availability": Availability.UNAVAILABLE})
    monkeypatch.setattr(calendar_sources, "economic_calendar", lambda _today: ([event], [published]))
    monkeypatch.setattr(calendar_earnings, "earnings_calendar", lambda _tickers, _today: ([], failed))
    with TestClient(app) as client:
        body = client.get("/api/calendar", params={"tickers": "AAPL"}).json()

    assert (body["availability"], body["is_synthetic"], body["economic"][0]["source_url"],
            [feed["availability"] for feed in body["feeds"]]) == (
        "degraded", False, calendar_sources.BEA_URL, ["unavailable", "unavailable", "healthy", "healthy"])
