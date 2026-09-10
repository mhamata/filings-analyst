"""Source-shaped economic schedules and unavailable-source behavior."""
from datetime import date, datetime, timezone

import pytest
import requests

from api.services import calendar_sources as sources
from api.runtime import Availability

STAMP = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
BEA = '''<table><thead><tr><th>Year 2026</th></tr></thead><tbody>
<tr><td class="scheduled-date"><div class="release-date">September 30</div><small>8:30 AM</small></td>
<td class="release-title">GDP (Third Estimate), 2nd Quarter 2026</td></tr>
<tr><td class="scheduled-date"><small>To Be Announced<br>2026</small></td>
<td class="release-title">Unscheduled release</td></tr></tbody></table>'''
CENSUS = '''<table><tr><th>Indicator</th><th>Release Date</th><th>Time</th><th>Period Covered</th></tr>
<tr><td><a href="/retail/">Advance Monthly Sales for Retail and Food Services</a></td>
<td sorttable_customkey="202601140830">September 16, 2026</td><td>8:30 AM</td><td>August 2026</td></tr>
<tr><td><a href="/steel/">Steel imports</a></td><td>Suspended</td><td>10:00 AM</td><td>August 2026</td></tr>
<tr><td><a href="/foreign-trade/">U.S. International Trade in Goods and Services</a></td>
<td>September 3, 2026</td><td>8:30 AM</td><td>July 2026</td></tr></table>'''
FED = '''<div class="row-title"><h4>September 2026</h4></div>
<div class="panel-body"><div class="row"><div class="col-xs-2"><p>2:30 p.m.</p></div>
<div class="col-xs-7"><p>FOMC Press Conference</p></div><div class="col-xs-3"><p>16</p></div></div></div>
<div class="panel-body"><div class="row"><div class="col-xs-2"><p>2:00 p.m.</p></div>
<div class="col-xs-7"><p>FOMC Meeting</p><p>Two-day meeting, September 15 - 16</p></div>
<div class="col-xs-3"><p>16</p></div></div></div>'''


@pytest.fixture(autouse=True)
def fresh_source_cache():
    sources.fetch_schedule.clear()
    yield
    sources.fetch_schedule.clear()


def test_bea_uses_the_published_release_date_instead_of_the_reporting_period():
    event = sources.parse_bea(BEA)[0]

    assert (event.date, event.time, event.title) == (
        date(2026, 9, 30), "08:30", "GDP (Third Estimate), 2nd Quarter 2026")


def test_bea_does_not_invent_a_date_for_unannounced_releases():
    assert len(sources.parse_bea(BEA)) == 1


def test_census_respects_the_visible_rescheduled_date_and_omits_suspended_releases():
    events = sources.parse_census(CENSUS)

    assert [(event.date, event.time, event.topic) for event in events] == [
        (date(2026, 9, 16), "08:30", "consumer"), (date(2026, 9, 3), "08:30", "other")]


def test_fed_keeps_the_press_conference_separate_from_the_policy_release():
    events = sources.parse_fed(FED, "https://www.federalreserve.gov/newsevents/2026-september.htm")

    assert [(event.title, event.date, event.time) for event in events] == [
        ("FOMC Press Conference", date(2026, 9, 16), "14:30"),
        ("FOMC Meeting", date(2026, 9, 16), "14:00")]


@pytest.mark.parametrize(("start", "expected_date", "expected_time"), [
    ("20261015T123000Z", date(2026, 10, 15), "08:30"),
    ("20261115T133000Z", date(2026, 11, 15), "08:30"),
    ("20260910T003000Z", date(2026, 9, 9), "20:30"),
])
def test_bls_utc_dates_convert_to_eastern_with_daylight_saving_time(start, expected_date, expected_time):
    text = f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART:{start}\r\nSUMMARY:Consumer Price Index\r\nEND:VEVENT\r\nEND:VCALENDAR"
    event = sources.parse_bls(text)[0]

    assert (event.date, event.time) == (expected_date, expected_time)


def test_bls_unfolds_lines_and_recognizes_named_eastern_time():
    text = '''BEGIN:VEVENT
DTSTART;TZID=America/New_York:20260910T083000
SUMMARY:Consumer Price Index\\, August
  2026
END:VEVENT'''

    assert sources.parse_bls(text)[0].title == "Consumer Price Index, August 2026"


@pytest.mark.parametrize("line", ["STATUS:CANCELLED\nDTSTART:20260910T123000Z", "DTSTART;VALUE=DATE:20260910"])
def test_bls_omits_cancelled_and_untimed_events(line):
    assert sources.parse_bls(f"BEGIN:VEVENT\n{line}\nSUMMARY:CPI\nEND:VEVENT") == []


def test_bls_keeps_the_latest_schedule_revision_even_when_the_feed_is_out_of_order():
    newer = "BEGIN:VEVENT\nUID:cpi-august\nSEQUENCE:2\nDTSTART:20260911T123000Z\nSUMMARY:CPI\nEND:VEVENT"
    older = "BEGIN:VEVENT\nUID:cpi-august\nSEQUENCE:1\nDTSTART:20260910T123000Z\nSUMMARY:CPI\nEND:VEVENT"

    assert [event.date for event in sources.parse_bls(newer + "\n" + older)] == [date(2026, 9, 11)]


def test_bls_a_later_cancellation_removes_an_earlier_scheduled_revision():
    scheduled = "BEGIN:VEVENT\nUID:cpi\nSEQUENCE:1\nDTSTART:20260910T123000Z\nSUMMARY:CPI\nEND:VEVENT"
    cancelled = "BEGIN:VEVENT\nUID:cpi\nSEQUENCE:2\nSTATUS:CANCELLED\nEND:VEVENT"

    assert sources.parse_bls(scheduled + "\n" + cancelled) == []


def test_bls_recurrence_rules_are_rejected_instead_of_showing_only_one_occurrence():
    with pytest.raises(ValueError, match="recurrence-aware"):
        sources.parse_bls("BEGIN:VEVENT\nRRULE:FREQ=MONTHLY\nDTSTART:20260910T123000Z\nSUMMARY:CPI\nEND:VEVENT")


def test_live_schedule_does_not_invent_readings_or_company_disclosure_exposures():
    event = sources.parse_bea(BEA)[0]

    assert (event.previous, event.actual, event.exposed_tickers, event.importance_basis,
            bool(event.previous_reason), bool(event.actual_reason)) == (None, None, [], "editorial", True, True)


def test_a_changed_source_is_unavailable_instead_of_a_healthy_empty_calendar(monkeypatch):
    monkeypatch.setattr(sources, "fetch_schedule", lambda _url: sources.ScheduleDocument("<h1>New page</h1>", STAMP, None, None))
    _events, status = sources._read_source(("bea", "BEA", sources.BEA_URL, sources.parse_bea), date(2026, 9, 1), date(2026, 12, 1))

    assert status.availability is Availability.UNAVAILABLE


def test_an_unavailable_source_does_not_hide_successful_agency_schedules(monkeypatch):
    def fetch(url):
        return sources.ScheduleDocument(BEA if url == sources.BEA_URL else None, STAMP, None,
                                        None if url == sources.BEA_URL else "Schedule unavailable (HTTP 403).")

    monkeypatch.setattr(sources, "fetch_schedule", fetch)
    events, statuses = sources.economic_calendar(date(2026, 9, 7))

    assert ([event.date for event in events], statuses[0].availability,
            statuses[2].availability, events[0].retrieved_at) == (
        [date(2026, 9, 30)], Availability.HEALTHY, Availability.UNAVAILABLE, STAMP)


def test_joint_trade_releases_are_available_from_census_when_bea_fails(monkeypatch):
    monkeypatch.setattr(sources, "fetch_schedule", lambda url: sources.ScheduleDocument(
        CENSUS if url == sources.CENSUS_URL else None, STAMP, None,
        None if url == sources.CENSUS_URL else "Unavailable"))
    events, _statuses = sources.economic_calendar(date(2026, 9, 7))

    assert any(event.title.startswith("U.S. International Trade") for event in events)


def test_joint_releases_are_deduplicated_without_overstating_source_counts(monkeypatch):
    trade = BEA.replace("September 30", "September 3").replace("GDP (Third Estimate), 2nd Quarter 2026",
                                                            "U.S. International Trade in Goods and Services, July 2026")
    def fetch(url):
        text = trade if url == sources.BEA_URL else CENSUS if url == sources.CENSUS_URL else None
        return sources.ScheduleDocument(text, STAMP, None, None if text else "Unavailable")

    monkeypatch.setattr(sources, "fetch_schedule", fetch)
    events, statuses = sources.economic_calendar(date(2026, 9, 7))

    assert (len(events), sum(status.event_count for status in statuses)) == (2, 2)


def test_network_failures_return_safe_source_status_and_are_cached(monkeypatch):
    calls = []

    def fail(*args, **kwargs):
        calls.append(args)
        raise requests.Timeout("internal connection details")

    monkeypatch.setattr(sources.requests, "get", fail)
    first = sources.fetch_schedule(sources.BEA_URL)
    second = sources.fetch_schedule(sources.BEA_URL)

    assert (len(calls), first == second, first.text, "internal" in first.error) == (1, True, None, False)


def test_oversized_source_responses_are_rejected(monkeypatch):
    class Response:
        status_code = 200
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def iter_content(self, _size):
            yield b"x" * (sources.MAX_RESPONSE_BYTES + 1)

    monkeypatch.setattr(sources.requests, "get", lambda *_args, **_kwargs: Response())

    assert sources.fetch_schedule(sources.BEA_URL).text is None
