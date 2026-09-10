"""Topic mentions retain exact indexed sources without becoming exposure assertions."""
from datetime import date
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.routes.economic_mentions import router
from api.services import economic_mentions as mentions


def row(**changes):
    return {"ticker": "EX", "company": "Example", "cik": 1, "accession": "0000000001-26-000001", "form": "10-K",
        "filing_date": date(2026, 2, 2), "report_date": date(2025, 12, 31), "document_id": 12, "filename": "annual.htm", "doc_type": "primary",
        "url": "https://www.sec.gov/Archives/edgar/data/1/annual.htm", "chunk_id": 22, "section_label": "7A", "section_title": "Market Risk",
        "content": "Changes in interest rates could affect the value of our investments.", "score": .2, **changes}


@pytest.fixture(autouse=True)
def clear_cache():
    mentions._live.clear()
    yield
    mentions._live.clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        yield client


def test_demo_associations_do_not_become_live_filing_mentions(client, monkeypatch):
    monkeypatch.setattr(mentions, "_read_mentions", lambda *_: pytest.fail("Demo must not read live sources"))
    result = client.get("/api/calendar/economic/mentions?topic=rates&tickers=EX").json()
    assert (result["is_synthetic"], result["mentions"]) == (True, [])


@pytest.mark.parametrize("topic", ["credit", "rates OR secrets", "", "none"])
def test_only_the_fixed_supported_topic_set_is_accepted(client, topic):
    assert client.get("/api/calendar/economic/mentions", params={"topic": topic, "tickers": "EX"}).status_code == 422


@pytest.mark.parametrize("symbols", ["", "EX,,AAPL", "../EX", ",".join(f"T{index}" for index in range(21))])
def test_topic_company_reads_are_bounded_and_validate_tickers(client, symbols):
    assert client.get("/api/calendar/economic/mentions", params={"topic": "rates", "tickers": symbols}).status_code == 422


def test_a_mention_opens_the_exact_source_document_and_chunk():
    hit = mentions.mention(row(), mentions.TOPICS["rates"][1])
    assert (hit.filing.accession, hit.filing.document_id, hit.chunk_id) == ("0000000001-26-000001", 12, 22)


def test_an_index_header_match_without_the_wording_in_the_passage_is_omitted():
    assert mentions.mention(row(content="This passage only discusses cybersecurity."), mentions.TOPICS["rates"][1]) is None


def test_the_snippet_contains_the_matched_wording_even_when_it_occurs_late():
    hit = mentions.mention(row(content="Earlier unrelated source text. " * 60 + "Higher interest rates affect borrowing."), mentions.TOPICS["rates"][1])
    assert "Higher interest rates" in hit.snippet


def test_a_live_mention_is_labelled_keyword_context_without_an_exposure_field(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    monkeypatch.setattr(mentions, "_read_mentions", lambda *_: [row()])
    result = client.get("/api/calendar/economic/mentions?topic=rates&tickers=EX").json()
    assert (len(result["mentions"]), "do not establish economic exposure" in result["message"], "exposed_tickers" in result) == (1, True, False)


def test_each_company_is_limited_to_two_displayed_passages(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    monkeypatch.setattr(mentions, "_read_mentions", lambda *_: [row(chunk_id=index) for index in range(3)])
    result = client.get("/api/calendar/economic/mentions?topic=rates&tickers=EX").json()
    assert (len(result["mentions"]), result["more_available"]) == (2, True)


def test_source_unavailability_is_distinct_from_no_matching_wording(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    monkeypatch.setattr(mentions, "_read_mentions", lambda *_: (_ for _ in ()).throw(runtime.DataUnavailable("test", "offline")))
    result = client.get("/api/calendar/economic/mentions?topic=rates&tickers=EX").json()
    assert (result["is_synthetic"], result["availability"], result["mentions"]) == (False, "unavailable", [])


def test_no_matches_is_a_successful_bounded_read_not_proof_of_no_exposure(client, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    monkeypatch.setattr(mentions, "_read_mentions", lambda *_: [])
    result = client.get("/api/calendar/economic/mentions?topic=rates&tickers=EX").json()
    assert (result["availability"], result["missing_tickers"]) == ("healthy", ["EX"])
