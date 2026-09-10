"""Source-shaped explicit schedules never become recurrence estimates."""
from datetime import date, datetime, timezone

import pytest

from api.runtime import Availability
from api.services import calendar_extra_sources as extra
from api.services import calendar_sources as sources

MICHIGAN = """<title>Surveys of Consumers</title><main id="content">
<h1>Final Results for August 2026</h1><table><tr><td>51.7</td></tr></table>
<div class="next_release_note">
Next data release: Friday, September 11, 2026 for Preliminary September data at 10am ET
</div></main>"""

# The official annual table is visible via web research. The application's
# direct fetch currently receives a captcha, covered separately below; this
# fixture proves parser behavior, not successful live retrieval from ISM.
ISM = """<h1>Release Dates for the ISM Manufacturing and Services PMI® Reports</h1>
<p>The ISM Manufacturing PMI® Report is released on the first business day of the month at 10:00 a.m. (EST).</p>
<p>The ISM Services PMI® Report is released on the third business day of the month at 10:00 a.m. (EST).</p>
<h3>2026 ISM PMI® Reports Release Dates</h3>
<table><tr><th>Month</th><th>Manufacturing PMI®</th><th>Services PMI®</th></tr>
<tr><td>January 2026</td><td>5</td><td>7</td></tr>
<tr><td>ISM Supply Chain Planning Forecast</td><td>June 17***</td><td>June 17***</td></tr>
<tr><td>July 2026</td><td>1</td><td>6<sup>**</sup></td></tr>
<tr><td>October 2026</td><td>1</td><td>5</td></tr>
<tr><td>December 2026</td><td>1</td><td>3</td></tr></table>
<p>**Services PMI moved due to 4th of July holiday observed on July 3, 2026.</p>"""

# Captures the actual archive's small exception table; the separate 2025
# calendar and recurring prose are intentionally present as source adversaries.
DOL = """<title>Office of Workforce Security, Employment &amp; Training Administration (ETA) - U.S. Department of Labor</title>
<div id="content">
<p>The most recent UI Weekly Claims News Release will always be available at the following URL:
<a href="https://www.dol.gov/ui/data.pdf">https://www.dol.gov/ui/data.pdf</a>.</p>
<p>Publication Schedule: The UI Weekly Claims News Release is published each week on Thursday morning at 8:30am EST.
Exceptions to this schedule occur when a Thursday falls on a Federal Holiday. The following is a list of dates when the
weekly news release will be published on a day other than Thursday:</p>
<table><thead><tr><th>Release Date</th><th>Release Time</th></tr></thead>
<tbody><tr><td>Wednesday, November 25, 2026</td><td>8:30 AM EST</td></tr></tbody></table>
<table class="calendar"><tr><td>2025</td></tr><tr><td>January</td><td><a href="archive.pdf">2</a></td></tr></table>
</div>"""


def test_michigan_uses_the_next_notice_instead_of_current_results_or_index_values():
    event = extra.parse_michigan_next(MICHIGAN)[0]

    assert (event.date, event.time, event.title, event.source_url) == (
        date(2026, 9, 11), "10:00", "Consumer sentiment · September preliminary", extra.MICHIGAN_URL)


def test_michigan_keeps_final_release_stage_and_the_actual_release_month():
    text = MICHIGAN.replace("Friday, September 11, 2026 for Preliminary September", "Friday, October 2, 2026 for Final September")
    event = extra.parse_michigan_next(text)[0]

    assert (event.date, event.title) == (date(2026, 10, 2), "Consumer sentiment · September final")


def test_michigan_discloses_next_release_only_without_inventing_other_releases_or_readings():
    events = extra.parse_michigan_next(MICHIGAN)

    assert len(events) == 1 and events[0].previous is None and events[0].actual is None and events[0].exposed_tickers == [] and "next-release notice only" in events[0].data_note


@pytest.mark.parametrize("old,new", [
    ("Friday", "Thursday"), ("September 11", "September 31"),
    ("10am ET", "25am ET"), ("10am ET", "10:99am ET"), ("10am ET", "10am EST"),
])
def test_michigan_rejects_a_conflicting_weekday_date_or_clock(old, new):
    with pytest.raises(ValueError):
        extra.parse_michigan_next(MICHIGAN.replace(old, new))


@pytest.mark.parametrize("old,new", [
    (", 2026", ""), ("10am ET", "10am"), ("10am ET", "10am or 11am ET"),
    ("Next data release:", "Next data release postponed:"), ("Preliminary", "Tentative Preliminary"),
    ("next_release_note", "unrelated_note"),
])
def test_michigan_does_not_infer_missing_ambiguous_or_changed_notice_details(old, new):
    assert extra.parse_michigan_next(MICHIGAN.replace(old, new)) == []


def test_michigan_rejects_duplicate_notices_instead_of_choosing_one():
    assert extra.parse_michigan_next(MICHIGAN + MICHIGAN.replace("September 11", "September 18")) == []


def test_michigan_ignores_hidden_template_and_script_notices():
    assert extra.parse_michigan_next(f"<template>{MICHIGAN}</template><div hidden>{MICHIGAN}</div><script>{MICHIGAN}</script>") == []


def test_michigan_keeps_the_explicit_new_year_and_winter_eastern_clock():
    text = MICHIGAN.replace("Friday, September 11, 2026 for Preliminary September data at 10am ET",
                            "Friday, January 8, 2027 for Preliminary January data at 10:15am EST")
    event = extra.parse_michigan_next(text)[0]

    assert (event.date, event.time) == (date(2027, 1, 8), "10:15")


def test_ism_uses_explicit_holiday_dates_instead_of_computing_business_days():
    events = extra.parse_ism(ISM)

    assert [(event.title, event.date) for event in events[:4]] == [
        ("ISM Manufacturing PMI", date(2026, 1, 5)), ("ISM Services PMI", date(2026, 1, 7)),
        ("ISM Manufacturing PMI", date(2026, 7, 1)), ("ISM Services PMI", date(2026, 7, 6)),
    ]


def test_ism_withholds_ambiguous_summer_clocks_instead_of_reinterpreting_est():
    events = extra.parse_ism(ISM)

    assert {(event.date.month, event.time) for event in events} == {(1, "10:00"), (7, None), (10, None), (12, "10:00")}


def test_ism_preserves_the_printed_clock_qualifier_when_time_is_unavailable():
    event = next(event for event in extra.parse_ism(ISM) if event.date == date(2026, 7, 6))

    assert event.time is None and "10:00 EST" in event.data_note and "printed release date is retained" in event.data_note


def test_ism_uses_explicit_et_across_summer_and_winter_dates():
    assert {event.time for event in extra.parse_ism(ISM.replace("(EST)", "(ET)"))} == {"10:00"}


def test_ism_withholds_edt_during_winter_without_shifting_the_printed_release_date():
    event = extra.parse_ism(ISM.replace("(EST)", "(EDT)"))[0]

    assert (event.date, event.time) == (date(2026, 1, 5), None)


def test_ism_omits_the_planning_forecast_and_does_not_infer_reporting_periods():
    events = extra.parse_ism(ISM)

    assert len(events) == 8 and all("does not state the reporting period" in event.description for event in events)


def test_ism_preserves_source_and_editorial_categories_without_inventing_readings():
    events = extra.parse_ism(ISM)

    assert {(event.source_url, event.previous, event.actual, event.topic, event.importance) for event in events} == {
        (extra.ISM_URL, None, None, "manufacturing", "medium"), (extra.ISM_URL, None, None, "consumer", "medium"),
    }


@pytest.mark.parametrize("old,new", [
    ("<td>January 2026</td>", "<td>January</td>"),
    ("<td>January 2026</td>", "<td>January 2027</td>"),
    ("<td>5</td>", "<td>32</td>"), ("<td>5</td>", "<td>TBA</td>"),
    ("<td>5</td>", "<td>5 or 6</td>"), ("<td>5</td>", "<td><del>2</del>5</td>"),
    ("2026 ISM PMI® Reports Release Dates", "ISM PMI® Reports Release Dates"),
])
def test_ism_withholds_ambiguous_calendar_dates_or_years(old, new):
    with pytest.raises(ValueError):
        extra.parse_ism(ISM.replace(old, new))


def test_ism_rejects_conflicting_dates_for_the_same_month_and_series():
    extra_row = "<tr><td>January 2026</td><td>6</td><td>7</td></tr>"
    with pytest.raises(ValueError, match="conflicting dates"):
        extra.parse_ism(ISM.replace("</table>", extra_row + "</table>"))


@pytest.mark.parametrize("replacement", [
    '<td colspan="2">5</td>', '<td rowspan="2">5</td>', '<td><table><tr><td>5</td></tr></table></td>',
    '<td><del>5</del></td>', '<td><s>5</s></td>', '<td><strike>5</strike></td>',
])
def test_ism_rejects_unsupported_geometry_and_withdrawn_dates(replacement):
    with pytest.raises(ValueError):
        extra.parse_ism(ISM.replace("<td>5</td>", replacement, 1))


@pytest.mark.parametrize("tag", ["del", "s", "strike"])
def test_ism_rejects_a_withdrawn_calendar_ancestor(tag):
    with pytest.raises(ValueError):
        extra.parse_ism(f"<{tag}>{ISM}</{tag}>")


def test_ism_rejects_a_withdrawn_clock_without_reviving_its_printed_time():
    text = ISM.replace("at 10:00 a.m. (EST).", "at <del>10:00 a.m. (EST).</del>", 1)
    with pytest.raises(ValueError, match="clock is withdrawn"):
        extra.parse_ism(text)


def test_ism_rejects_a_withdrawn_year_heading():
    with pytest.raises(ValueError, match="year is withdrawn"):
        extra.parse_ism(ISM.replace("<h3>", "<h3><del>").replace("</h3>", "</del></h3>"))


@pytest.mark.parametrize("note", [
    "**Services PMI will be released at 11:00 a.m. ET on July 6, 2026.",
    "**The July Services PMI release has been cancelled.",
    "**Services PMI moved to July 7, 2026.", "", "**Different policy applies.",
])
def test_ism_does_not_strip_an_unsupported_or_missing_referenced_footnote(note):
    prior = "**Services PMI moved due to 4th of July holiday observed on July 3, 2026."
    with pytest.raises(ValueError, match="footnote"):
        extra.parse_ism(ISM.replace(prior, note))


@pytest.mark.parametrize("tag", ["del", "s", "strike"])
def test_michigan_withholds_a_withdrawn_notice_or_ancestor(tag):
    assert extra.parse_michigan_next(f"<{tag}>{MICHIGAN}</{tag}>") == []


def test_michigan_withholds_withdrawn_notice_text_in_the_current_source_node():
    text = MICHIGAN.replace("Next data release:", "<del>Next data release:").replace("10am ET", "10am ET</del>")

    assert extra.parse_michigan_next(text) == []


def test_ism_does_not_read_recurring_prose_without_a_published_table():
    assert extra.parse_ism(ISM.split("<h3>")[0]) == []


def test_ism_does_not_invent_release_time_if_its_clock_is_absent():
    assert extra.parse_ism(ISM.replace("10:00 a.m. (EST)", "time to be announced")) == []


def test_ism_rejects_conflicting_release_clocks():
    paragraph = "<p>The ISM Services PMI® Report is released on the third business day of the month at 11:00 a.m. (EST).</p>"
    with pytest.raises(ValueError, match="conflicting release clocks"):
        extra.parse_ism(ISM + paragraph)


def test_an_ism_http_200_verification_page_remains_an_unavailable_calendar(monkeypatch):
    challenge = '<html><form name="captcha_form" action="/captcha_resp"><input name="rtoken"></form><script>grecaptcha.ready()</script></html>'
    monkeypatch.setattr(sources, "fetch_schedule", lambda _url: sources.ScheduleDocument(challenge, datetime.now(timezone.utc), None, None))
    events, status = sources._read_source(("ism", "ISM", extra.ISM_URL, extra.parse_ism), date(2026, 9, 1), date(2026, 12, 1))

    assert events == [] and status.availability is Availability.UNAVAILABLE


def test_michigan_shared_reader_keeps_source_retrieval_time_and_requested_window(monkeypatch):
    stamp = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(sources, "fetch_schedule", lambda _url: sources.ScheduleDocument(MICHIGAN, stamp, None, None))
    events, status = sources._read_source(("michigan", "University of Michigan", extra.MICHIGAN_URL, extra.parse_michigan_next), date(2026, 9, 7), date(2026, 10, 7))

    assert len(events) == 1 and events[0].retrieved_at == stamp and status.availability is Availability.HEALTHY


@pytest.mark.parametrize("parser", [extra.parse_michigan_next, extra.parse_ism, extra.parse_dol_exceptions])
def test_oversized_schedule_text_is_rejected_before_parsing(parser):
    with pytest.raises(ValueError, match="parser limit"):
        parser(" " * (sources.MAX_RESPONSE_BYTES + 1))


def test_dol_reads_only_the_explicit_holiday_exception_without_using_archive_or_recurrence():
    events = extra.parse_dol_exceptions(DOL)

    assert [(event.date, event.time, event.title, event.source_url) for event in events] == [
        (date(2026, 11, 25), "08:30", "Initial jobless claims · weekly", extra.DOL_EXCEPTIONS_URL)]


def test_dol_preserves_unknown_measured_period_readings_and_exposure():
    event = extra.parse_dol_exceptions(DOL)[0]

    assert (event.actual, event.previous, event.exposed_tickers, event.topic, event.importance) == (
        None, None, [], "employment", "low")
    assert "measured week is not stated" in event.description
    assert "regular weekly release dates are not included" in event.data_note


def test_dol_does_not_borrow_the_recurring_clock_when_the_exception_clock_is_missing():
    with pytest.raises(ValueError, match="explicit release date"):
        extra.parse_dol_exceptions(DOL.replace("8:30 AM EST", "Time to be announced"))


def test_dol_does_not_generate_thursdays_when_the_explicit_table_is_absent():
    start, end = DOL.index("<table>"), DOL.index("</table>") + len("</table>")

    assert extra.parse_dol_exceptions(DOL[:start] + DOL[end:]) == []


@pytest.mark.parametrize("old,new", [
    ("Wednesday", "Thursday"), ("November 25", "November 31"),
    ("8:30 AM EST", "00:30 AM EST"), ("8:30 AM EST", "8:60 AM EST"),
    ("8:30 AM EST", "8:30 AM EDT"), ("November 25, 2026", "November 25"),
    ("8:30 AM EST", "8:30 AM"), ("8:30 AM EST", "8:30 AM UTC"),
    ("8:30 AM EST", "8:30 AM EST or 9:30 AM EST"),
    ("Wednesday, November 25, 2026", "Wednesday, November 25, 2026*"),
])
def test_dol_rejects_missing_or_conflicting_date_weekday_year_and_timezone(old, new):
    with pytest.raises(ValueError):
        extra.parse_dol_exceptions(DOL.replace(old, new))


def test_dol_accepts_an_explicit_summer_date_and_matching_eastern_qualifier():
    text = DOL.replace("Wednesday, November 25, 2026", "Wednesday, June 16, 2027").replace("8:30 AM EST", "9:15 AM EDT")

    assert [(event.date, event.time) for event in extra.parse_dol_exceptions(text)] == [(date(2027, 6, 16), "09:15")]


@pytest.mark.parametrize("replacement", [
    '<td colspan="2">Wednesday, November 25, 2026</td>',
    '<td rowspan="2">Wednesday, November 25, 2026</td>',
    '<td><table><tr><td>Wednesday, November 25, 2026</td></tr></table></td>',
    '<td>Wednesday, November 25, 2026</td><td>Correction</td>',
])
def test_dol_rejects_unsupported_exception_table_geometry(replacement):
    with pytest.raises(ValueError):
        extra.parse_dol_exceptions(DOL.replace("<td>Wednesday, November 25, 2026</td>", replacement))


@pytest.mark.parametrize("tag", ["del", "s", "strike", "ins"])
def test_dol_rejects_withdrawn_or_corrected_source_cells(tag):
    text = DOL.replace("8:30 AM EST", f"<{tag}>8:30 AM EST</{tag}>")
    with pytest.raises(ValueError, match="withdrawn or corrected"):
        extra.parse_dol_exceptions(text)


@pytest.mark.parametrize("tag", ["del", "s", "strike"])
def test_dol_rejects_a_withdrawn_schedule_ancestor(tag):
    with pytest.raises(ValueError, match="withdrawn or corrected"):
        extra.parse_dol_exceptions(f"<{tag}>{DOL}</{tag}>")


@pytest.mark.parametrize("notice", [
    "The November 25 release was cancelled.", "Correction: use November 24 instead.",
    "The release has been moved to 9:30 AM EST.", "The release is postponed.",
    "The release is moving to 9:30 AM EST.", "The November 25 release time will change to 9:30 AM EST.",
    "The release has shifted to 9:30 AM EST.",
])
def test_dol_does_not_keep_an_old_table_when_the_notice_is_corrected(notice):
    with pytest.raises(ValueError, match="withdrawn or corrected"):
        extra.parse_dol_exceptions(DOL.replace('</div>', f'<p>{notice}</p></div>'))


@pytest.mark.parametrize("notice", [
    '<p>The release will now be at 9:30 AM EST.</p>',
    '<div>The release will now be at 9:30 AM EST.</div>',
    'The release will now be at 9:30 AM EST.',
])
def test_dol_withholds_unknown_added_notices_instead_of_reusing_the_old_clock(notice):
    with pytest.raises(ValueError, match="additional schedule text"):
        extra.parse_dol_exceptions(DOL.replace('</div>', f'{notice}</div>'))


@pytest.mark.parametrize("clock", ["8:30 AM EST", "9:30 AM EST"])
def test_dol_rejects_repeated_release_dates_instead_of_selecting_a_clock(clock):
    row = f'<tr><td>Wednesday, November 25, 2026</td><td>{clock}</td></tr>'
    with pytest.raises(ValueError, match="repeats a release date"):
        extra.parse_dol_exceptions(DOL.replace('</tbody>', row + '</tbody>'))


def test_dol_rejects_a_second_exception_table_instead_of_selecting_one_version():
    first_table = DOL[DOL.index('<table>'):DOL.index('</table>') + len('</table>')]
    with pytest.raises(ValueError):
        extra.parse_dol_exceptions(DOL.replace('</div>', first_table + '</div>'))


def test_dol_does_not_lose_a_new_table_caption_that_qualifies_the_clock():
    with pytest.raises(ValueError, match="unsupported notes"):
        extra.parse_dol_exceptions(DOL.replace('<table>', '<table><caption>The release will now be at 9:30 AM EST.</caption>', 1))


@pytest.mark.parametrize("old,new", [
    ('id="content"', 'id="unrelated"'),
    ('UI Weekly Claims News Release is published', 'Unrelated Report is published'),
    ('Release Date</th>', 'Observation Date</th>'),
])
def test_dol_requires_the_weekly_claims_exception_context_and_exact_headers(old, new):
    assert extra.parse_dol_exceptions(DOL.replace(old, new)) == []


def test_dol_rejects_a_different_source_url():
    with pytest.raises(ValueError, match="official weekly-claims archive URL"):
        extra.parse_dol_exceptions(DOL, "https://example.test/unemploy/archive.asp")


def test_dol_ignores_hidden_and_template_source_lookalikes():
    assert extra.parse_dol_exceptions(f'<template>{DOL}</template><div hidden>{DOL}</div>') == []


def test_dol_bounds_the_number_of_explicit_exception_rows():
    row = '<tr><td>Wednesday, November 25, 2026</td><td>8:30 AM EST</td></tr>'
    with pytest.raises(ValueError, match="row limit"):
        extra.parse_dol_exceptions(DOL.replace('</tbody>', row * 17 + '</tbody>'))
