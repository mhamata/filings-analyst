"""An empty company view retains economic dates without any earnings reads."""
from datetime import date, datetime, timezone

import pytest

from api.calendar_schemas import CalendarFeedStatus, EconomicEvent
from api.runtime import Availability
from api.services import calendar as service, calendar_announcements, calendar_company_ir, calendar_earnings, calendar_sources


def test_economic_only_live_request_never_calls_any_earnings_source(live_client, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Empty company selection must not read earnings sources")

    for module, name in [(calendar_earnings, "earnings_calendar"), (calendar_announcements, "confirmed_earnings"),
                         (calendar_company_ir, "official_earnings")]:
        monkeypatch.setattr(module, name, forbidden)
    event = EconomicEvent(id="source-date", date=date(2026, 9, 10), time="08:30", title="Source contract",
        agency="Example agency", importance="medium", previous=None, description="Isolated fixture",
        topic="inflation", exposed_tickers=[], source_url="https://example.test/schedule")
    feed = CalendarFeedStatus(id="economic", name="Example source", source_url=event.source_url,
        availability=Availability.HEALTHY, event_count=1, checked_at=datetime.now(timezone.utc), message="Fixture")
    monkeypatch.setattr(calendar_sources, "economic_calendar", lambda today: ([event], [feed]))

    response = live_client.get("/api/calendar?include_earnings=false")
    assert (response.status_code, response.json()["earnings"], response.json()["economic"][0]["id"],
            response.json()["is_synthetic"], response.json()["feeds"][0]["id"]) == (200, [], "source-date", False, "economic")


def test_economic_only_demo_request_does_not_even_construct_earnings_fixtures(demo_client, monkeypatch):
    monkeypatch.setattr(service, "_demo_earnings", lambda: pytest.fail("No earnings fixture is needed"))
    body = demo_client.get("/api/calendar?include_earnings=false").json()
    assert (body["earnings"], body["is_synthetic"], len(body["economic"])) == ([], True, 21)


def test_economic_only_option_does_not_relax_the_twenty_symbol_input_bound(demo_client):
    assert demo_client.get("/api/calendar", params={"include_earnings": "false", "tickers": ",".join(f"CO{i}" for i in range(21))}).status_code == 422


def test_explicit_demo_company_page_contains_only_that_page(demo_client):
    body = demo_client.get("/api/calendar?tickers=MU,F").json()
    assert {event["ticker"] for event in body["earnings"]} == {"MU", "F"}
