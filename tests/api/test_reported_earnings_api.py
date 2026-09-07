"""Historical earnings dates require explicit source wording, never fiscal-date guesses."""
from datetime import date
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.routes.reported_earnings import router
from api.services import reported_earnings as earnings

TODAY = date(2026, 9, 7)
OPENING = "Example Reports Second Quarter 2026 Results\n\nCITY, Calif. — July 29, 2026 — Example Inc. today announced financial results for its second quarter ended June 30, 2026."


def block(content=OPENING, **changes):
    return {"ticker": "EX", "company": "Example Inc.", "cik": 123,
        "accession": "0000000123-26-000001", "form": "8-K", "filing_date": date(2026, 7, 30), "report_date": date(2026, 6, 30),
        "document_id": 42, "filename": "ex99.htm", "doc_type": "ex99", "url": "https://www.sec.gov/Archives/edgar/data/123/000000012326000001/ex99.htm",
        "chunk_id": 99, "ordinal": 0, "content": content, **changes}


@pytest.fixture(autouse=True)
def clear_caches():
    earnings._live.clear()
    yield
    earnings._live.clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        yield client


def test_a_printed_release_date_stays_separate_from_the_sec_filing_date():
    event = earnings.parse_event([block()], TODAY)
    assert (event.release_date, event.filing_date, event.date_basis) == (date(2026, 7, 29), date(2026, 7, 30), "release_date")


def test_a_missing_dateline_uses_an_explicitly_labelled_filing_date():
    event = earnings.parse_event([block(OPENING.replace("July 29, 2026 — ", ""))], TODAY)
    assert (event.release_date, event.date, event.date_basis) == (None, date(2026, 7, 30), "filing_date")


def test_a_fiscal_period_end_is_not_reused_as_the_release_date():
    event = earnings.parse_event([block(OPENING.replace("July 29, 2026 — ", ""))], TODAY)
    assert event.release_date is None


def test_a_conference_call_date_does_not_establish_the_release_date():
    text = OPENING.replace("July 29, 2026 — ", "") + "\n\nThe company will hold a conference call on July 29, 2026 at 5 p.m. Eastern."
    assert earnings.parse_event([block(text)], TODAY).release_date is None


def test_a_filename_does_not_establish_the_release_date():
    event = earnings.parse_event([block(OPENING.replace("July 29, 2026 — ", ""), filename="release-july-29-2026.htm")], TODAY)
    assert event.release_date is None


@pytest.mark.parametrize("text", [
    "Tesla Second Quarter 2026 Production, Deliveries & Deployments. We produced 450,000 vehicles. Tesla will post its financial results for the second quarter on July 22, 2026.",
    "Example will report second quarter results on July 29, 2026.",
    "Example Announces Date for Second Quarter 2026 Results. CITY — July 20, 2026 — Example today announced the date of its financial results for the second quarter.",
    "Item 2.02 Results of Operations and Financial Condition. Item 9.01 Exhibits.",
])
def test_future_announcements_and_non_earnings_item_202_updates_are_excluded(text):
    assert earnings.parse_event([block(text)], TODAY) is None


def test_a_conference_call_notice_is_not_a_completed_earnings_announcement():
    text = "Example Announces Second Quarter 2026 Financial Results Conference Call. CITY — July 20, 2026 — Example today announced financial results conference call details for its second quarter. Results will be released on July 29, 2026."
    assert earnings.parse_event([block(text)], TODAY) is None


@pytest.mark.parametrize("duration", ["fiscal year", "six months", "first half"])
def test_the_opening_reported_duration_is_not_relabelled_as_a_quarter(duration):
    text = f"CITY — July 29, 2026 — Example today announced financial results for the {duration} ended June 30, 2026. Fourth quarter revenue was 10 million."
    assert earnings.parse_event([block(text)], TODAY).fiscal_period == f"{duration} ended June 30, 2026"


def test_a_dated_shareholder_letter_can_establish_its_release_date():
    event = earnings.parse_event([block("Exhibit 99.1\n\nJuly 16, 2026\n\nFellow shareholders,\n\nQ2 revenue grew 13% year over year.")], TODAY)
    assert (event.release_date, event.fiscal_period) == (date(2026, 7, 16), None)


def test_a_prior_year_comparative_is_not_used_as_the_release_fiscal_period():
    text = "EXAMPLE ANNOUNCES SECOND QUARTER RESULTS\n\nCITY — July 29, 2026 — Example today announced financial results for its second quarter ended June 30, 2026. Revenue rose from the second quarter 2025."
    assert earnings.parse_event([block(text)], TODAY).fiscal_period == "Quarter ended June 30, 2026"


def test_a_later_annual_comparative_does_not_replace_the_opening_current_quarter():
    text = "Example Reports Second Quarter 2026 Results\n\nCITY — July 29, 2026 — Example today announced financial results for its second quarter ended June 30, 2026. For the fiscal year ended December 31, 2025, revenue was 20 million."
    assert earnings.parse_event([block(text)], TODAY).fiscal_period == "Second Quarter 2026"


def test_a_results_deck_without_a_dateline_keeps_the_release_date_unknown():
    text = "Q2 2026 Update\n\nFinancial Summary\n\nProfitability $1B GAAP net income for the current quarter."
    assert earnings.parse_event([block(text)], TODAY).release_date is None


@pytest.mark.parametrize("dateline", ["SEATTLE—(BUSINESS WIRE) July 29, 2026—", "BOISE, Idaho, July 29, 2026 –", "SANTA CLARA, Calif.—Jul. 29, 2026―"])
def test_source_datelines_accept_printed_month_abbreviations_and_wire_formats(dateline):
    text = "Example Reports Second Quarter 2026 Results\n\n" + dateline + "Example Inc. today announced financial results for the quarter ended June 30, 2026."
    assert earnings.parse_event([block(text)], TODAY).release_date == date(2026, 7, 29)


def test_conflicting_printed_datelines_do_not_choose_one_release_date():
    event = earnings.parse_event([block(), block(OPENING.replace("July 29", "July 28"), ordinal=1, chunk_id=100)], TODAY)
    assert event.release_date is None


def test_repeated_identical_datelines_are_not_treated_as_a_conflict():
    event = earnings.parse_event([block(), block(ordinal=1, chunk_id=100)], TODAY)
    assert event.release_date == date(2026, 7, 29)


def test_a_date_after_the_sec_filing_is_not_a_verified_release_date():
    assert earnings.parse_event([block(OPENING.replace("July 29", "July 31"))], TODAY).release_date is None


def test_an_invalid_printed_date_does_not_crash_the_history():
    assert earnings.parse_event([block(OPENING.replace("July 29", "February 30"))], TODAY).release_date is None


def test_the_reader_target_retains_the_exact_document_and_date_passage():
    event = earnings.parse_event([block("EX-99.1"), block(OPENING, ordinal=1, chunk_id=100)], TODAY)
    assert (event.source.accession, event.source.document_id, event.chunk_id) == ("0000000123-26-000001", 42, 100)


def test_demo_history_never_reads_the_live_index(client, monkeypatch):
    monkeypatch.setattr(earnings, "_read_sources", lambda *_: pytest.fail("Demo must not read live sources"))
    payload = client.get("/api/calendar/earnings/reported?tickers=EX").json()
    assert (payload["is_synthetic"], payload["events"], payload["availability"]) == (True, [], "unavailable")


@pytest.mark.parametrize("tickers", ["", "EX,,AAPL", "../EX", ",".join(f"T{index}" for index in range(21))])
def test_the_route_rejects_invalid_or_excessive_company_scopes(client, tickers):
    assert client.get("/api/calendar/earnings/reported", params={"tickers": tickers}).status_code == 422


def test_the_route_normalizes_and_deduplicates_tickers(client):
    assert client.get("/api/calendar/earnings/reported?tickers=msft,AAPL,aapl").json()["tickers"] == ["AAPL", "MSFT"]


def test_live_source_failures_do_not_leak_demo_events(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    monkeypatch.setattr(earnings, "_read_sources", lambda *_: (_ for _ in ()).throw(runtime.DataUnavailable("test", "offline")))
    payload = client.get("/api/calendar/earnings/reported?tickers=EX").json()
    assert (payload["is_synthetic"], payload["events"], payload["availability"]) == (False, [], "unavailable")


def test_the_reported_view_does_not_copy_current_financial_values_to_old_events(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    monkeypatch.setattr(earnings, "_read_sources", lambda *_: ([block()], [], False))
    event = client.get("/api/calendar/earnings/reported?tickers=EX").json()["events"][0]
    assert not {"revenue_b", "revenue_yoy", "eps", "growth_streak"}.intersection(event)
