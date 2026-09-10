"""The next refunding date must be printed in its index section and linked statement."""
from datetime import date, datetime, timezone

import pytest

from api.runtime import Availability
from api.services import calendar_extra_sources as extra, calendar_sources as sources

TODAY = date(2026, 9, 7)
STAMP = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
ARTICLE_URL = 'https://home.treasury.gov/news/press-releases/sb0590'
NOTICE = 'The next quarterly refunding announcement will take place on Wednesday, November 4, 2026.'
INDEX = '''<div id="block-hamilton-page-title"><h2 class="uswds-page-title">Most Recent Quarterly Refunding Documents</h2></div>
<div class="field--name-field-page-body">
<h3>DOCUMENTS RELEASED at 3:00 PM Monday, August 3, 2026</h3>
<p><a href="/news/press-releases/sb0585">Economic Policy Statements to TBAC: 2026 - 3rd Quarter</a></p>
<p>(The next release is scheduled for November 2, 2026)</p>
<h3>DOCUMENTS RELEASED at 8:30 AM Wednesday, August 5, 2026</h3>
<p><a href="/news/press-releases/sb0590">Policy Statement: 2026 - 3rd Quarter</a><br>
<a href="/news/press-releases/sb0591">TBAC Report to Secretary: 2026 - 3rd Quarter</a></p>
<h4>TBAC Discussion Charts:</h4><p><a href="/system/files/221/test.pdf">Auction Schedule: PDF Format</a></p>
<p>(The next release is scheduled for November 4<strong>,</strong> 2026)</p>
<h3>DOCUMENTS RELEASED at 12:00 PM Friday, July 17, 2026</h3>
<p><a href="/system/files/221/agenda.pdf">Primary Dealer Meeting Agenda: 2026 - 3rd Quarter</a></p>
<p>(The next release is scheduled for October 16, 2026)</p></div>'''
ARTICLE = f'''<div id="block-hamilton-page-title"><h2 class="uswds-page-title">Quarterly Refunding Statement of Deputy Assistant Secretary for Federal Finance Brian Smith</h2></div>
<article about="/news/press-releases/sb0590/" data-news-date="2026-08-05">
<div class="field--name-field-news-publication-date"><time datetime="2026-08-05T08:30:00-04:00">August 5, 2026</time></div>
<div class="field--name-field-news-body"><p>WASHINGTON — The U.S. Department of the Treasury is offering securities.</p>
<p>The note will be auctioned at 1:00 p.m. EDT on Tuesday, August 11, 2026.</p>
<p>Treasury continues to evaluate potential future changes to auction sizes.</p>
<p>The upcoming refunding quarter includes buybacks.</p><p>{NOTICE}</p><p>###</p></div></article>'''


def parse(index=INDEX, article=ARTICLE, today=TODAY):
    return extra.parse_treasury_refunding(extra.treasury_refunding_notice(index), article, today=today)


def test_treasury_binds_only_the_policy_statement_date_without_borrowing_a_clock():
    event = parse()[0]
    assert (event.date, event.time, event.title, event.previous, event.actual, event.exposed_tickers) == (
        date(2026, 11, 4), None, 'Treasury Quarterly Refunding Announcement', None, None, [])


def test_treasury_preserves_both_source_identities_and_the_exact_announcement_sentence():
    event = parse()[0]
    assert event.source_url == extra.TREASURY_REFUNDING_URL and ARTICLE_URL in event.data_note and NOTICE == event.description


def test_treasury_discovers_the_current_article_instead_of_hardcoding_its_identifier():
    notice = extra.treasury_refunding_notice(INDEX.replace('sb0590', 'sb0999'))
    assert notice.statement_url.endswith('/sb0999') and parse(INDEX.replace('sb0590', 'sb0999'), ARTICLE.replace('sb0590', 'sb0999'))[0].date == date(2026, 11, 4)


@pytest.mark.parametrize('url', ['https://evil.example/news/press-releases/sb0590', '//evil.example/x',
    'https://home.treasury.gov.evil.example/news/press-releases/sb0590',
    'https://user@home.treasury.gov/news/press-releases/sb0590',
    '/news/press-releases/sb0590?redirect=other', '/news/press-releases/sb0590#date',
    'http://home.treasury.gov/news/press-releases/sb0590', '/system/files/221/statement.pdf', ''])
def test_treasury_rejects_an_unapproved_statement_destination(url):
    with pytest.raises(ValueError):
        extra.treasury_refunding_notice(INDEX.replace('href="/news/press-releases/sb0590"', f'href="{url}"'))


@pytest.mark.parametrize(('old', 'new'), [
    ('Most Recent Quarterly Refunding Documents', 'Archived Refunding Documents'),
    ('Policy Statement: 2026 - 3rd Quarter', 'Policy Statement: revised'),
    ('Wednesday, August 5, 2026', 'Monday, August 5, 2026'),
    ('8:30 AM Wednesday', '8:90 AM Wednesday'),
    ('November 4<strong>,</strong> 2026', 'November 4'),
    ('November 4<strong>,</strong> 2026', 'August 4, 2026'),
    ('(The next release is scheduled for November 4<strong>,</strong> 2026)', '(The next release may be scheduled for November 4, 2026)'),
])
def test_treasury_withholds_unqualified_index_identity_dates_and_geometry(old, new):
    with pytest.raises(ValueError):
        parse(INDEX.replace(old, new))


@pytest.mark.parametrize('addition', [
    '<p>(The next release is scheduled for November 5, 2026)</p>',
    '<p>(The next release is scheduled for November 4, 2026)</p>',
    '<p>The release will now be at another time.</p>',
    '<p>The quarterly refunding announcement has moved to November 5, 2026.</p>',
    '<p><a href="/news/press-releases/sb1000">Policy Statement: 2026 - 3rd Quarter</a></p>',
])
def test_treasury_withholds_duplicate_or_qualified_index_notices(addition):
    with pytest.raises(ValueError):
        parse(INDEX.replace('<h3>DOCUMENTS RELEASED at 12:00', addition + '<h3>DOCUMENTS RELEASED at 12:00'))


@pytest.mark.parametrize('tag', ['del', 's', 'strike'])
def test_treasury_rejects_withdrawn_dates_and_source_ancestors(tag):
    with pytest.raises(ValueError):
        parse(f'<{tag}>{INDEX}</{tag}>')
    with pytest.raises(ValueError):
        parse(article=ARTICLE.replace(NOTICE, f'<{tag}>{NOTICE}</{tag}>'))


@pytest.mark.parametrize(('old', 'new'), [
    ('Wednesday, November 4, 2026', 'Thursday, November 4, 2026'),
    ('Wednesday, November 4, 2026', 'Thursday, November 5, 2026'),
    ('Wednesday, November 4, 2026', 'November 4, 2026'),
    ('Wednesday, November 4, 2026.', 'Wednesday, November 4, 2026 at 8:30 AM.'),
    ('will take place', 'may take place'),
    ('will take place', 'will not take place'),
    ('sb0590/', 'sb9999/'),
    ('2026-08-05T08:30:00-04:00', '2026-08-06T08:30:00-04:00'),
    ('2026-08-05T08:30:00-04:00', '2026-08-05T08:30:00'),
    ('data-news-date="2026-08-05"', 'data-news-date="2026-08-06"'),
    ('>August 5, 2026</time>', '>August 6, 2026</time>'),
    ('Quarterly Refunding Statement of', 'Financing Estimates Statement of'),
])
def test_treasury_requires_exact_statement_source_date_and_publication_agreement(old, new):
    with pytest.raises(ValueError):
        parse(article=ARTICLE.replace(old, new))


@pytest.mark.parametrize('notice', [
    NOTICE,
    'The quarterly refunding announcement has been cancelled.',
    'The release will now be on November 5, 2026.',
    'Quarterly refunding has been postponed.',
    'The next quarterly refunding announcement will take place on Thursday, November 5, 2026.',
])
def test_treasury_scans_the_full_bounded_statement_for_late_contradictions(notice):
    with pytest.raises(ValueError):
        parse(article=ARTICLE.replace('<p>###</p>', '<p>Additional details.</p>' * 100 + f'<p>{notice}</p>'))


def test_treasury_does_not_use_a_statement_published_after_the_requested_current_date():
    with pytest.raises(ValueError):
        parse(today=date(2026, 8, 4))


def test_treasury_keeps_the_next_explicit_date_but_never_generates_later_quarters():
    assert parse(today=date(2026, 11, 5)) == []


def test_treasury_rejects_an_overlong_source_before_reading_its_dates():
    with pytest.raises(ValueError):
        parse(index='x' * (sources.MAX_RESPONSE_BYTES + 1))


def test_treasury_registry_uses_two_reads_and_preserves_both_retrieval_times(monkeypatch):
    calls = []
    article_stamp = STAMP.replace(second=2)
    def fetch(url):
        calls.append(url)
        return sources.ScheduleDocument(INDEX if url == extra.TREASURY_REFUNDING_URL else ARTICLE,
            STAMP if url == extra.TREASURY_REFUNDING_URL else article_stamp, 'Mon, 07 Sep 2026 11:00:00 GMT', None)
    monkeypatch.setattr(sources, 'fetch_schedule', fetch)
    events, feed = sources._read_source(('treasury-refunding', 'Treasury', extra.TREASURY_REFUNDING_URL, extra.treasury_refunding_notice), TODAY, date(2026, 12, 7), today=TODAY)
    assert calls == [extra.TREASURY_REFUNDING_URL, ARTICLE_URL]
    assert (events[0].retrieved_at, feed.checked_at, feed.availability, feed.event_count) == (article_stamp, article_stamp, Availability.HEALTHY, 1)
    assert STAMP.isoformat() in events[0].data_note and article_stamp.isoformat() in events[0].data_note and 'release time' in feed.message


@pytest.mark.parametrize('failure', ['index', 'statement', 'mismatch'])
def test_treasury_unavailable_or_disagreeing_sources_never_leave_a_confirmed_date(monkeypatch, failure):
    def fetch(url):
        first = url == extra.TREASURY_REFUNDING_URL
        failed = first and failure == 'index' or not first and failure == 'statement'
        content = INDEX if first else ARTICLE.replace('November 4', 'November 5') if failure == 'mismatch' else ARTICLE
        return sources.ScheduleDocument(None if failed else content, STAMP, None, 'Unavailable (HTTP 403).' if failed else None)
    monkeypatch.setattr(sources, 'fetch_schedule', fetch)
    events, feed = sources._read_source(('treasury-refunding', 'Treasury', extra.TREASURY_REFUNDING_URL, extra.treasury_refunding_notice), TODAY, date(2026, 12, 7), today=TODAY)
    assert events == [] and feed.availability == Availability.UNAVAILABLE and 'later quarterly dates are not supplied' in feed.message


def test_treasury_invalid_index_does_not_dispatch_a_second_source_read(monkeypatch):
    calls = []
    def fetch(url):
        calls.append(url)
        return sources.ScheduleDocument('<form>Verification required</form>', STAMP, None, None)
    monkeypatch.setattr(sources, 'fetch_schedule', fetch)
    sources._read_source(('treasury-refunding', 'Treasury', extra.TREASURY_REFUNDING_URL, extra.treasury_refunding_notice), TODAY, date(2026, 12, 7), today=TODAY)
    assert calls == [extra.TREASURY_REFUNDING_URL]


def test_treasury_registered_calendar_counts_only_the_verified_announcement(monkeypatch):
    def fetch(url):
        text = INDEX if url == extra.TREASURY_REFUNDING_URL else ARTICLE if url == ARTICLE_URL else ''
        return sources.ScheduleDocument(text, STAMP, None, None)
    monkeypatch.setattr(sources, 'fetch_schedule', fetch)
    events, feeds = sources.economic_calendar(TODAY)
    feed = next(item for item in feeds if item.id == 'treasury-refunding')
    assert [(event.agency, event.date, event.time) for event in events] == [('Treasury', date(2026, 11, 4), None)]
    assert feed.event_count == 1 and sum(item.event_count for item in feeds) == 1


@pytest.mark.parametrize('wrapper', ['blockquote', 'table', 'div'])
def test_treasury_does_not_confirm_a_quoted_or_wrapped_announcement(wrapper):
    with pytest.raises(ValueError):
        parse(article=ARTICLE.replace(f'<p>{NOTICE}</p>', f'<{wrapper}><p>{NOTICE}</p></{wrapper}>'))


@pytest.mark.parametrize('postscript', [
    '<p>The date above has been postponed to November 5, 2026.</p>',
    '<p>It will instead be on November 5, 2026.</p>',
    'The date above is subject to confirmation.',
    '<div>The date above is tentative.</div>',
])
def test_treasury_withholds_any_new_postscript_qualifying_its_closing_date(postscript):
    with pytest.raises(ValueError):
        parse(article=ARTICLE.replace('<p>###</p>', '<p>###</p>' + postscript))


def test_treasury_keeps_the_prototype_editorial_importance_separate_from_source_claims():
    assert (parse()[0].importance, parse()[0].importance_basis) == ('medium', 'editorial')
