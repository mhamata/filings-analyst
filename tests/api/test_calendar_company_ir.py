"""Official IR confirmations retain their own identity and never borrow call times."""
from copy import deepcopy
from datetime import date, datetime, timezone
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from api import runtime
from api.calendar_schemas import EarningsEvent
from api.services import calendar_company_ir as company_ir
from api.services.calendar_sources import ScheduleDocument

TODAY = date(2026, 9, 7)
CHECKED = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
TITLE = "Micron Technology to Report Fiscal Fourth Quarter Results on September 30, 2026"
PATH = "/news/press-release/2026/Micron-Technology-to-Report-Fiscal-Fourth-Quarter-Results-on-September-30-2026/default.aspx"
BODY = "BOISE, Idaho, Aug. 26, 2026 (GLOBE NEWSWIRE) -- Micron Technology, Inc. (Nasdaq: MU) announced today that it will hold its fiscal fourth quarter earnings conference call on Wednesday, Sep. 30, 2026, at 2:30 p.m. Mountain time. The call will be webcast live."


def row(**change):
    return {"Headline": TITLE, "PressReleaseDate": "08/26/2026 16:01:00", "PressReleaseId": 4945, "LinkToDetailPage": PATH, **change}


def document(text):
    return ScheduleDocument(text, CHECKED, None, None)


def index(rows=None):
    return document(json.dumps({"GetPressReleaseListResult": rows if rows is not None else [row()]}))


def article(title=TITLE, published="August 26, 2026", body=BODY):
    return document(f'<h1>Press release</h1><h3 class="evergreen-news-title">{title}</h3><span class="evergreen-news-date-text">{published}</span><div class="evergreen-news-body">{body}</div>')


def event():
    source = index()
    return company_ir.parse_article(article(), company_ir.parse_index(source, TODAY)[0], source, TODAY)


@pytest.fixture(autouse=True)
def clear_cache():
    company_ir._live.clear()
    yield
    company_ir._live.clear()


def test_company_headline_confirms_a_date_without_turning_call_time_or_publication_year_into_results_context():
    item = event()
    assert (item.date, item.time, item.fiscal_period, item.status, item.announcement.source_kind,
        item.announcement.source.published_date, item.announcement.source.raw_publication_time,
        item.source_url, item.revenue_b, "timezone" in item.announcement.source.publication_timezone_note) == (
        date(2026, 9, 30), "Time unannounced", "Q4 (year unannounced)", "confirmed", "company_ir",
        date(2026, 8, 26), "08/26/2026 16:01:00", company_ir.ORIGIN+PATH, None, True)


def test_ir_sources_have_no_sec_identity_and_reject_invented_source_fields():
    raw = event().model_dump(mode="json")
    raw["announcement"]["source"]["accession"] = "0000000001-26-000001"
    with pytest.raises(ValidationError):
        EarningsEvent.model_validate(raw)


def test_ir_sources_reject_invented_chunk_fields():
    raw = event().model_dump(mode="json")
    raw["announcement"]["chunk_id"] = 1
    with pytest.raises(ValidationError):
        EarningsEvent.model_validate(raw)


def test_the_source_kind_discriminator_does_not_accept_an_ir_object_as_indexed_sec():
    raw = event().model_dump(mode="json")
    raw["announcement"]["source_kind"] = "indexed_sec"
    with pytest.raises(ValidationError):
        EarningsEvent.model_validate(raw)


@pytest.mark.parametrize("change", [
    {"LinkToDetailPage": "https://example.com/news/article"}, {"LinkToDetailPage": "//investors.micron.com.evil.test/article"},
    {"LinkToDetailPage": PATH+"?redirect=evil"}, {"LinkToDetailPage": "/news/other.htm"},
    {"PressReleaseDate": "09/08/2026 16:01:00"}, {"PressReleaseDate": "01/01/2020 16:01:00"},
    {"PressReleaseDate": "2026-08-26T16:01:00Z"}, {"PressReleaseId": None}, {"PressReleaseId": True},
])
def test_unverified_index_identity_dates_or_article_links_fail_closed(change):
    with pytest.raises(ValueError):
        company_ir.parse_index(index([row(**change)]), TODAY)


@pytest.mark.parametrize("headline", [
    "Micron Technology Announces Fiscal Fourth Quarter Results",
    "Micron Technology Sets Earnings Conference Call on September 30, 2026",
    "Other Company to Report Fiscal Fourth Quarter Results on September 30, 2026",
])
def test_the_index_never_promotes_reported_results_or_call_only_titles(headline):
    assert company_ir.parse_index(index([row(Headline=headline)]), TODAY) == []


def test_a_missing_release_year_is_not_inferred_from_the_index_publication_date():
    with pytest.raises(ValueError, match="ambiguous"):
        company_ir.parse_index(index([row(Headline=TITLE.replace(", 2026", ""))]), TODAY)


def test_past_results_announcements_are_not_fetched_as_upcoming_dates():
    assert company_ir.parse_index(index([row(Headline=TITLE.replace("September 30", "June 24"))]), TODAY) == []


@pytest.mark.parametrize("rows", [[row()]*21, [row(), row(LinkToDetailPage=PATH.replace("Fourth", "Third"))]])
def test_unbounded_or_conflicting_index_rows_are_not_selected(rows):
    with pytest.raises(ValueError):
        company_ir.parse_index(index(rows), TODAY)


def test_duplicate_identical_index_entries_do_not_duplicate_article_reads():
    assert len(company_ir.parse_index(index([row(), row()]), TODAY)) == 1


def test_a_newer_index_change_notice_withholds_an_older_positive_announcement():
    notice = row(Headline="Micron Technology Postpones Fiscal Fourth Quarter Results", PressReleaseDate="09/01/2026 09:00:00",
        PressReleaseId=5000, LinkToDetailPage="/news/press-release/2026/Micron-Technology-Postpones-Fiscal-Fourth-Quarter-Results/default.aspx")
    with pytest.raises(ValueError, match="older date is withheld"):
        company_ir.parse_index(index([row(), notice]), TODAY)


def test_an_older_change_notice_does_not_erase_a_subsequent_explicit_company_date():
    notice = row(Headline="Micron Technology Postpones Fiscal Fourth Quarter Results", PressReleaseDate="08/01/2026 09:00:00",
        PressReleaseId=4900, LinkToDetailPage="/news/press-release/2026/Micron-Technology-Postpones-Fiscal-Fourth-Quarter-Results/default.aspx")
    assert len(company_ir.parse_index(index([notice, row()]), TODAY)) == 1


def test_a_cancellation_only_index_keeps_a_cross_feed_review_flag(monkeypatch):
    notice = row(Headline="Micron Technology Postpones Fiscal Fourth Quarter Results", PressReleaseDate="09/01/2026 09:00:00",
        PressReleaseId=5000, LinkToDetailPage="/news/press-release/2026/Micron-Technology-Postpones-Fiscal-Fourth-Quarter-Results/default.aspx")
    monkeypatch.setattr(company_ir, "_fetch", lambda *_: index([notice]))
    events, feed = company_ir._live(TODAY)
    assert (events, feed.confirmation_conflicts) == ([], ["MU"])


@pytest.mark.parametrize("change", [
    {"title": TITLE.replace("September 30", "October 1")}, {"published": "August 27, 2026"},
    {"body": BODY.replace("Aug. 26", "Aug. 27")}, {"body": BODY.replace("Micron Technology", "Other Company")},
    {"body": BODY.replace("fourth quarter", "third quarter")},
    {"body": BODY+" Micron has postponed its financial results."},
    {"body": BODY+" Micron Technology will report its financial results on October 1, 2026."},
    {"body": BODY+" Additional details. "*100+" Micron Technology has cancelled its fourth quarter financial results release."},
])
def test_article_identity_publication_period_and_results_date_must_match_the_index(change):
    source = index()
    with pytest.raises(ValueError):
        company_ir.parse_article(article(**change), company_ir.parse_index(source, TODAY)[0], source, TODAY)


def test_an_ambiguous_article_layout_does_not_choose_the_first_title():
    source = index()
    duplicate = document(article().text+f'<h3 class="evergreen-news-title">{TITLE}</h3>')
    with pytest.raises(ValueError):
        company_ir.parse_article(duplicate, company_ir.parse_index(source, TODAY)[0], source, TODAY)


def test_the_digest_tracks_the_whole_selected_article_and_index():
    source = index()
    item = company_ir.parse_article(article(), company_ir.parse_index(source, TODAY)[0], source, TODAY)
    changed = company_ir.parse_article(document(article().text+"<!-- revised -->"), company_ir.parse_index(source, TODAY)[0], source, TODAY)
    assert (item.announcement.source.source_sha256 != changed.announcement.source.source_sha256,
        item.announcement.source.index_sha256 == changed.announcement.source.index_sha256) == (True, True)


def test_dynamic_discovery_uses_the_selected_index_link_and_caches_the_result(monkeypatch):
    calls = []
    def fetch(url, _deadline):
        calls.append(url)
        return index() if "GetPressReleaseList" in url else article()
    monkeypatch.setattr(company_ir, "_fetch", fetch)
    first = company_ir._live(TODAY)
    second = company_ir._live(TODAY)
    assert (len(first[0]), first == second, calls) == (1, True, [company_ir.index_url(TODAY), company_ir.ORIGIN+PATH])


def test_non_micron_selection_performs_no_official_source_read(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
        runtime.Availability.HEALTHY, "LIVE", "ready", False))
    monkeypatch.setattr(company_ir, "_fetch", lambda *_: pytest.fail("must not fetch"))
    assert company_ir.official_earnings(("AAPL",), TODAY)[0] == []


def test_demo_selection_performs_no_official_source_read(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.DEMO, runtime.AppMode.DEMO,
        runtime.Availability.HEALTHY, "DEMO", "demo", True))
    monkeypatch.setattr(company_ir, "_fetch", lambda *_: pytest.fail("must not fetch"))
    assert company_ir.official_earnings(("MU",), TODAY)[0] == []


def test_an_official_source_outage_has_no_confirmation_or_synthetic_substitute(monkeypatch):
    monkeypatch.setattr(company_ir, "_fetch", lambda *_: (_ for _ in ()).throw(ValueError("Source unavailable")))
    events, feed = company_ir._live(TODAY)
    assert (events, feed.availability, feed.confirmation_conflicts) == ([], runtime.Availability.UNAVAILABLE, [])


def test_an_expired_deadline_never_starts_a_download(monkeypatch):
    monkeypatch.setattr(company_ir, "fetch_schedule", lambda *_: pytest.fail("must not fetch"))
    with pytest.raises(ValueError, match="deadline"):
        company_ir._fetch(company_ir.NEWS_URL, time.monotonic()-1)


def test_a_timed_out_read_retains_its_admission_until_the_http_worker_finishes(monkeypatch):
    started, release = threading.Event(), threading.Event()
    slots = threading.BoundedSemaphore(1)
    def fetch(_url):
        started.set()
        release.wait(1)
        return index()
    monkeypatch.setattr(company_ir, "_READ_SLOTS", slots)
    monkeypatch.setattr(company_ir, "fetch_schedule", fetch)
    with ThreadPoolExecutor(max_workers=1) as workers:
        monkeypatch.setattr(company_ir, "_READ_WORKERS", workers)
        try:
            with pytest.raises(ValueError, match="deadline"):
                company_ir._fetch(company_ir.NEWS_URL, time.monotonic()+0.03)
            assert (started.is_set(), slots.acquire(blocking=False)) == (True, False)
        finally:
            release.set()
    assert slots.acquire(blocking=False)


def test_conflicting_company_announcements_do_not_win_by_source_order():
    original = event()
    changed = original.model_copy(update={"date": date(2026, 10, 1)})
    assert company_ir.reconcile_confirmations([changed, original]) == ([], ["MU"])


def test_an_observed_cancellation_vetoes_another_sources_surviving_old_confirmation():
    assert company_ir.reconcile_confirmations([event()], ["MU"]) == ([], ["MU"])


@pytest.mark.parametrize("conflicting_source", ["indexed", "official"])
def test_calendar_preserves_provider_estimates_when_either_company_source_reports_a_change(monkeypatch, conflicting_source):
    from api.services import calendar as calendar_service, calendar_announcements, calendar_earnings, calendar_sources
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
        runtime.Availability.HEALTHY, "LIVE", "ready", False))
    confirmed = event()
    provider = confirmed.model_copy(update={"status": "expected", "announcement": None, "id": "provider-MU"})
    healthy = company_ir._feed(runtime.Availability.HEALTHY, "ready", 1)
    changed = company_ir._feed(runtime.Availability.DEGRADED, "Changed announcement; confirmation withheld", conflicts=["MU"])
    monkeypatch.setattr(calendar_earnings, "earnings_calendar", lambda *_: ([provider], healthy))
    monkeypatch.setattr(calendar_sources, "economic_calendar", lambda *_: ([], []))
    monkeypatch.setattr(calendar_announcements, "confirmed_earnings", lambda *_: ([], changed) if conflicting_source == "indexed" else ([confirmed], healthy))
    monkeypatch.setattr(company_ir, "official_earnings", lambda *_: ([], changed) if conflicting_source == "official" else ([confirmed], healthy))
    response = calendar_service.calendar_view(("MU",))
    assert [(item.status, item.announcement, "confirmation withheld" in item.data_note) for item in response.earnings] == [("expected", None, True)]


def test_duplicate_agreeing_confirmations_keep_one_complete_source_without_mutation():
    original = event()
    before = deepcopy(original)
    assert (company_ir.reconcile_confirmations([original, original]), original == before) == (([original], []), True)
