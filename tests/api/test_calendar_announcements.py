"""Company-confirmed dates require exact indexed release wording and identity."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib

import pytest

from api import runtime
from api.calendar_schemas import CalendarFeedStatus, EarningsEvent
from api.services import calendar_announcements as announcements

TODAY = date(2026, 7, 3)
CHECKED = datetime(2026, 7, 3, 12, tzinfo=timezone.utc)
RELEASE = "Tesla will post its financial results for the second quarter of 2026 after market close on Wednesday, July 22, 2026. Tesla will host a conference call at 5:30 p.m. Eastern time."


def block(content=RELEASE, **change):
    return {"ticker": "TSLA", "company": "Tesla, Inc.", "cik": 1318605,
        "accession": "0001628280-26-046717", "form": "8-K", "filing_date": date(2026, 7, 2), "report_date": date(2026, 6, 30),
        "document_id": 26, "filename": "exhibit99111111.htm", "doc_type": "ex99",
        "url": "https://www.sec.gov/Archives/edgar/data/1318605/000162828026046717/exhibit99111111.htm",
        "chunk_id": 109970, "ordinal": 0, "content": content, "content_length": len(content), **change}


def parsed(content=RELEASE, **change):
    return announcements.parse_announcements(block(content, **change), TODAY, CHECKED)


def test_a_company_release_date_retains_exact_filing_passage_and_printed_period():
    item = parsed()[0]
    assert (item.release_date, item.release_session, item.fiscal_period, item.source.filing_date,
            item.source.document_id, item.chunk_id, item.source_sha256, item.source_excerpt in RELEASE) == (
        date(2026, 7, 22), "After close", "Q2 2026", date(2026, 7, 2), 26, 109970,
        hashlib.sha256(RELEASE.encode()).hexdigest(), True)


@pytest.mark.parametrize("text", [
    "Tesla will host its second-quarter earnings conference call on July 22, 2026.",
    "Tesla will announce an earnings conference call on July 22, 2026.",
    "Tesla will release financial results. The conference call will be on July 22, 2026.",
    "Tesla will release financial results and host a conference call on July 22, 2026.",
    "Tesla reported its financial results on July 22, 2026.",
    "Tesla will not release its financial results on July 22, 2026.",
    "Tesla no longer will release its financial results on July 22, 2026.",
    "Tesla previously announced it will release financial results on July 22, 2026.",
    "Apple will release financial results on July 22, 2026.",
    "Tesla announced Apple will release financial results on July 22, 2026.",
    "Tesla will release its financial results for the quarter ended June 30, 2026.",
    "Tesla will release financial results on July 22.",
    "Tesla will release financial results on February 30, 2026.",
    "Tesla will release financial results on June 22, 2026.",
    "Tesla will release financial results on November 22, 2026.",
    "Tesla will release financial results not on July 22, 2026.",
    "Tesla will release no financial results on July 22, 2026.",
    "Tesla will release financial results on July 22, 2026 if the audit finishes.",
    "Tesla will release financial results on July 22, 2026 or July 23, 2026.",
    "Tesla will release financial results on July 22, 2026 through July 23, 2026.",
    "Tesla will release product survey results on July 22, 2026.",
    "A subsidiary of Tesla will release its financial results on July 22, 2026.",
    "Tesla announced a supplier agreement with Apple. It will release financial results on July 22, 2026.",
    "It is not true that Tesla will release financial results on July 22, 2026.",
    "Tesla will release financial results for the quarter ending on July 22, 2026.",
    "Tesla will announce its earnings release date on July 22, 2026.",
    "Tesla will release its earnings calendar on July 22, 2026.",
    "Tesla will announce its earnings guidance on July 22, 2026.",
    "Tesla will announce its earnings forecast on July 22, 2026.",
    "Tesla will release financial results on July 22, 2026 or 23.",
    "Tesla will release financial results on July 22, 2026 or later.",
    "Tesla will release financial results on Monday, July 22, 2026.",
])
def test_calls_other_issuers_period_ends_negation_and_outside_dates_do_not_confirm_results(text):
    assert parsed(text) == []


def test_a_call_time_does_not_donate_a_release_session():
    text = "Tesla will release second-quarter financial results on July 22, 2026. Tesla will host its earnings call after market close on July 22, 2026."
    item = parsed(text)[0]
    assert (item.release_session, item.fiscal_period) == ("Time unannounced", "Q2 (year unannounced)")


def test_an_ended_period_date_is_not_the_results_date():
    item = parsed("Tesla will publish financial results for the second quarter ended June 30, 2026, on July 22, 2026.")[0]
    assert item.release_date == date(2026, 7, 22)


@pytest.mark.parametrize(("text", "period"), [
    ("Tesla will publish fiscal year 2026 fourth-quarter financial results before market open on July 22, 2026.", "Q4 FY2026"),
    ("Tesla will publish Q2 FY2026 results before market open on July 22, 2026.", "Q2 FY2026"),
    ("Tesla will publish financial results before market open on July 22, 2026.", None),
])
def test_only_a_printed_fiscal_year_is_part_of_the_scheduled_period(text, period):
    item = parsed(text)[0]
    assert (item.release_session, item.fiscal_period) == ("Before open", period)


@pytest.mark.parametrize("change", [
    {"cik": 1}, {"accession": "0001628280-26-999999"}, {"filename": "other.htm"},
    {"url": "https://www.sec.gov.example.com/Archives/edgar/data/1318605/000162828026046717/exhibit99111111.htm"},
    {"url": "https://www.sec.gov/Archives/edgar/data/1/000162828026046717/exhibit99111111.htm"},
    {"form": "10-Q"}, {"filing_date": date(2026, 7, 4)}, {"filing_date": date(2025, 1, 1)}, {"chunk_id": 0},
])
def test_unbound_company_document_or_filing_chronology_withholds_confirmation(change):
    assert parsed(**change) == []


def test_conflicting_dates_in_one_document_are_withheld():
    text = RELEASE + " Tesla will release its second quarter 2026 financial results on July 23, 2026."
    assert announcements._events([block(text)], TODAY, CHECKED) == ([], ["TSLA"])


def test_duplicate_overlapping_passages_do_not_duplicate_announcements():
    events, conflicts = announcements._events([block(), block(chunk_id=109971, ordinal=1)], TODAY, CHECKED)
    assert (len(events), conflicts, events[0].announcement.chunk_id) == (1, [], 109970)


def test_a_newer_cancellation_withholds_an_older_future_confirmation():
    cancelled = block("Tesla has postponed its financial results release previously scheduled for July 22, 2026.",
        chunk_id=109972, filing_date=TODAY)
    assert announcements._events([block(), cancelled], TODAY, CHECKED) == ([], ["TSLA"])


@pytest.mark.parametrize("verb", ["moved", "moving", "moves", "shift", "shifted", "shifts", "shifting", "changed", "changing", "withdrawn"])
def test_a_newer_changed_release_notice_does_not_leave_an_old_confirmation(verb):
    changed = block(f"Tesla has {verb} its financial results release to July 23, 2026.", chunk_id=109972, filing_date=TODAY)
    assert announcements._events([block(), changed], TODAY, CHECKED) == ([], ["TSLA"])


@pytest.mark.parametrize("results", ["financial\nresults", "second-quarter results"])
def test_changed_date_notices_use_the_same_results_qualification_as_announcements(results):
    changed = block(f"Tesla has moved its {results} release to July 23, 2026.", chunk_id=109972, filing_date=TODAY)
    assert announcements._events([block(), changed], TODAY, CHECKED) == ([], ["TSLA"])


def test_a_cancellation_only_source_keeps_a_cross_feed_review_flag():
    changed = block("Tesla has cancelled its second-quarter financial results release on July 22, 2026.")
    assert announcements._events([changed], TODAY, CHECKED) == ([], ["TSLA"])


def test_an_unambiguous_new_date_does_not_silently_override_a_previous_announcement():
    changed = block(RELEASE.replace("July 22", "July 23").replace("Wednesday", "Thursday"), chunk_id=109973, filing_date=TODAY)
    assert announcements._events([block(), changed], TODAY, CHECKED) == ([], ["TSLA"])


def estimate():
    return EarningsEvent(id="provider-TSLA", ticker="TSLA", company="Tesla", date=date(2026, 7, 21),
        time="Time unannounced", fiscal_period="Period unannounced", status="expected", context_period="Quarter ended 2026-03-31",
        revenue_b=25, revenue_yoy=None, eps=1.25, growth_streak=None, new_risks=None, expected_filings=None,
        source_url="https://finance.yahoo.com/quote/TSLA/", source_name="Yahoo Finance via yfinance", retrieved_at=CHECKED)


def test_merge_preserves_a_conflicting_provider_date_and_reuses_context_without_changing_sources():
    original = estimate()
    snapshot = deepcopy(original)
    confirmed, _ = announcements._events([block()], TODAY, CHECKED)
    event = announcements.merge_upcoming([original], confirmed)[0]
    assert (event.date, event.status, event.provider_estimate.date, event.revenue_b, event.context_period,
            event.source_url, "differs" in event.data_note, original == snapshot) == (
        date(2026, 7, 22), "confirmed", date(2026, 7, 21), 25, original.context_period, block()["url"], True, True)


def test_confirmation_survives_provider_outage_with_financial_context_unavailable():
    confirmed, _ = announcements._events([block()], TODAY, CHECKED)
    event = announcements.merge_upcoming([], confirmed)[0]
    assert (event.status, event.revenue_b, event.provider_estimate) == ("confirmed", None, None)


def test_no_confirmation_preserves_the_provider_estimate():
    assert announcements.merge_upcoming([estimate()], []) == [estimate()]


@pytest.fixture(autouse=True)
def clear_cache():
    announcements._live.clear()
    yield
    announcements._live.clear()


def test_live_source_outage_has_no_synthetic_confirmation(monkeypatch):
    monkeypatch.setattr(announcements, "_read_sources", lambda *_: (_ for _ in ()).throw(runtime.DataUnavailable("test", "unavailable")))
    events, feed = announcements._live(("TSLA",), TODAY)
    assert (events, feed.availability) == ([], runtime.Availability.UNAVAILABLE)


def test_zero_confirmations_explains_limited_indexed_coverage(monkeypatch):
    monkeypatch.setattr(announcements, "_read_sources", lambda *_: ([], [], False))
    events, feed = announcements._live(("TSLA",), TODAY)
    assert (events, "No match does not establish" in feed.message, "Item 7.01-only" in feed.message) == ([], True, True)


@pytest.mark.parametrize("tickers", [(), tuple(f"T{index}" for index in range(21)), ("INVALID SYMBOL",)])
def test_invalid_or_unbounded_selections_never_read_the_corpus(monkeypatch, tickers):
    monkeypatch.setattr(announcements, "_read_sources", lambda *_: pytest.fail("must not read"))
    with pytest.raises(ValueError):
        announcements.confirmed_earnings(tickers, TODAY)


def test_demo_never_reads_live_announcement_documents(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.DEMO, runtime.AppMode.DEMO,
        runtime.Availability.HEALTHY, "DEMO", "demo", True))
    monkeypatch.setattr(announcements, "_read_sources", lambda *_: pytest.fail("must not read"))
    assert announcements.confirmed_earnings(("TSLA",), TODAY)[0] == []


def test_source_reads_bound_filings_documents_chunks_and_aliases(monkeypatch):
    calls = []
    @contextmanager
    def connection():
        yield object()
    def query(_connection, sql, parameters):
        calls.append((sql, parameters))
        if len(calls) == 1:
            return [{"ticker": "TSLA", "cik": 1318605, "name": "Tesla, Inc."}]
        if len(calls) == 2:
            return [{key: block()[key] for key in ("cik", "accession", "form", "filing_date", "report_date")}]
        return [block(document_id=identifier, chunk_id=identifier*10+ordinal, ordinal=ordinal)
            for identifier in range(1, 5) for ordinal in range(4)]
    monkeypatch.setattr(announcements.documents, "_connection", connection)
    monkeypatch.setattr(announcements.documents, "_query", query)
    rows, missing, more = announcements._read_sources(("TSLA", "UNKNOWN"), TODAY)
    assert (len(calls), len(rows), missing, more, calls[1][1][-1], calls[2][1][-2:]) == (
        3, 9, ["UNKNOWN"], True, 9, (4, 4))


def test_oversized_passages_cannot_advertise_a_partial_digest_as_the_full_source():
    assert parsed(RELEASE + " " * announcements.MAX_CHARS) == []


def test_alias_selection_is_deduplicated_before_the_bounded_read(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
        runtime.Availability.HEALTHY, "LIVE", "ready", False))
    seen = []
    def read(tickers, _today):
        seen.append(tickers)
        return [], [], False
    monkeypatch.setattr(announcements, "_read_sources", read)
    announcements.confirmed_earnings(("TSLA", "AAPL", "TSLA"), TODAY)
    assert seen == [("AAPL", "TSLA")]


def test_calendar_keeps_independent_provider_and_indexed_announcement_status(monkeypatch):
    from api.services import calendar as calendar_service, calendar_earnings, calendar_sources
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
        runtime.Availability.HEALTHY, "LIVE", "ready", False))
    confirmed, _ = announcements._events([block()], TODAY, CHECKED)
    provider_feed = CalendarFeedStatus(id="yahoo-earnings", name="Yahoo", source_url="https://finance.yahoo.com/",
        availability=runtime.Availability.UNAVAILABLE, event_count=0, checked_at=CHECKED, message="Provider unavailable")
    announcement_feed = provider_feed.model_copy(update={"id": "indexed-earnings-announcements", "availability": runtime.Availability.HEALTHY, "event_count": 1})
    economic_feed = provider_feed.model_copy(update={"id": "bea", "availability": runtime.Availability.HEALTHY})
    monkeypatch.setattr(calendar_earnings, "earnings_calendar", lambda *_: ([], provider_feed))
    monkeypatch.setattr(calendar_sources, "economic_calendar", lambda *_: ([], [economic_feed]))
    monkeypatch.setattr(announcements, "confirmed_earnings", lambda *_: (confirmed, announcement_feed))
    monkeypatch.setattr(calendar_earnings, "_financial_context", lambda *_: pytest.fail("must reuse context rather than load again"))
    body = calendar_service.calendar_view(("TSLA",)).model_dump(mode="json")
    assert (body["earnings"][0]["status"], body["earnings"][0]["announcement"]["chunk_id"],
        body["earnings"][0]["revenue_b"], [(feed["id"], feed["availability"]) for feed in body["feeds"]]) == (
        "confirmed", 109970, None, [("yahoo-earnings", "unavailable"), ("indexed-earnings-announcements", "healthy"), ("micron-company-announcements", "healthy"), ("bea", "healthy")])
