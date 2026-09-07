from datetime import date, datetime, timezone

from api.runtime import Availability
from api.services import calendar_extra_sources as extra, calendar_sources as sources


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
