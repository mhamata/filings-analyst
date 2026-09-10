from datetime import date, datetime, timezone

from api.runtime import Availability
from api.services import calendar_extra_sources as extra, calendar_sources as sources
from tests.api.test_calendar_extra_sources import DOL


def test_calendar_registers_michigan_notice_and_reports_blocked_ism_separately(monkeypatch):
    notice = '<p class="next_release_note">Next data release: Friday, September 11, 2026 for Preliminary September data at 10am ET</p>'
    stamp = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(sources, "fetch_schedule", lambda url: sources.ScheduleDocument(
        notice if url == extra.MICHIGAN_URL else '<form name="captcha_form"></form>', stamp, None, None))
    events, statuses = sources.economic_calendar(date(2026, 9, 7))
    feeds = {status.id: status for status in statuses}
    assert [(event.agency, event.date, event.time) for event in events] == [("University of Michigan", date(2026, 9, 11), "10:00")]
    assert "later releases are outside" in feeds["michigan"].message
    assert (feeds["michigan"].event_count, feeds["ism"].availability, feeds["ism"].event_count) == (1, Availability.UNAVAILABLE, 0)


def test_calendar_registers_dol_dated_exceptions_and_preserves_source_retrieval(monkeypatch):
    stamp = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(sources, "fetch_schedule", lambda url: sources.ScheduleDocument(
        DOL if url == extra.DOL_EXCEPTIONS_URL else '', stamp, "Mon, 07 Sep 2026 11:00:00 GMT", None))
    events, statuses = sources.economic_calendar(date(2026, 9, 7))
    status = next(value for value in statuses if value.id == "dol-exceptions")

    assert [(event.agency, event.date, event.time, event.retrieved_at) for event in events] == [
        ("DOL", date(2026, 11, 25), "08:30", stamp)]
    assert (status.availability, status.event_count, status.source_updated_at) == (
        Availability.HEALTHY, 1, "Mon, 07 Sep 2026 11:00:00 GMT")
    assert "regular weekly release dates are not included" in status.message


def test_dol_exception_feed_discloses_limited_coverage_when_no_dates_fall_in_window(monkeypatch):
    stamp = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(sources, "fetch_schedule", lambda _url: sources.ScheduleDocument(DOL, stamp, None, None))
    events, status = sources._read_source(
        ("dol-exceptions", "DOL", extra.DOL_EXCEPTIONS_URL, extra.parse_dol_exceptions), date(2026, 9, 7), date(2026, 10, 7))

    assert events == [] and status.availability == Availability.HEALTHY
    assert "Dated weekly-claims exceptions only" in status.message


def test_dol_exception_outage_remains_unavailable_and_keeps_coverage_limits(monkeypatch):
    stamp = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(sources, "fetch_schedule", lambda _url: sources.ScheduleDocument(None, stamp, None, 'Schedule unavailable (HTTP 403).'))
    events, status = sources._read_source(
        ("dol-exceptions", "DOL", extra.DOL_EXCEPTIONS_URL, extra.parse_dol_exceptions), date(2026, 9, 7), date(2026, 12, 7))

    assert events == [] and status.availability == Availability.UNAVAILABLE
    assert "HTTP 403" in status.message and "regular weekly release dates are not included" in status.message


def test_dol_changed_markup_does_not_report_a_successful_empty_schedule(monkeypatch):
    stamp = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(sources, "fetch_schedule", lambda _url: sources.ScheduleDocument('<form>Verification required</form>', stamp, None, None))
    events, status = sources._read_source(
        ("dol-exceptions", "DOL", extra.DOL_EXCEPTIONS_URL, extra.parse_dol_exceptions), date(2026, 9, 7), date(2026, 12, 7))

    assert events == [] and status.availability == Availability.UNAVAILABLE
    assert "regular weekly release dates are not included" in status.message
