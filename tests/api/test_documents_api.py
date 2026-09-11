"""Reader/search behaviors: source identity, bounded scope and honest coverage."""
from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import create_app
from api.routes.documents import router
from api.services import documents


@pytest.fixture
def workspace_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    application = create_app()
    if "/api/search" not in application.openapi()["paths"]:
        # The feature can be tested independently while another owner wires the
        # shared app factory; insert before its static-SPA catch-all route.
        application.router.routes[0:0] = router.routes
    with TestClient(application) as client:
        yield client


def test_latest_demo_document_uses_an_explicitly_synthetic_accession(workspace_client):
    result = workspace_client.get("/api/documents/AAPL/latest", params={"item": "1A"}).json()

    assert (result["filing"]["accession"], result["selected_section"], result["is_synthetic"],
            result["coverage"]["kind"], result["filing"]["source_url"]) == (
                "demo-AAPL-10-K-2025", "1A", True, "synthetic", None)


def test_historical_demo_document_does_not_substitute_the_latest_filing(workspace_client):
    result = workspace_client.get("/api/documents/AAPL/demo-AAPL-10-K-2024").json()

    assert result["filing"]["report_date"] == "2024-12-31"


@pytest.mark.parametrize("path", [
    "/api/documents/AAPL/demo-AAPL-10-K-2023",
    "/api/documents/MSFT/demo-AAPL-10-K-2025",
    "/api/documents/AAPL/0000320193-25-000079",
])
def test_missing_exact_filing_returns_not_found_instead_of_latest(workspace_client, path):
    assert workspace_client.get(path).status_code == 404


def test_an_unknown_item_does_not_open_a_different_section(workspace_client):
    assert workspace_client.get("/api/documents/AAPL/latest", params={"item": "9C"}).status_code == 404


def test_quarterly_part_labels_remain_distinct(workspace_client):
    result = workspace_client.get("/api/documents/AAPL/latest", params={"form": "10-Q", "item": "1A"}).json()

    assert result["selected_section"] == "PII-1A"


def test_table_blocks_keep_cell_text_and_units(workspace_client):
    result = workspace_client.get("/api/documents/AAPL/latest", params={"item": "8"}).json()
    table = next(block for block in result["blocks"] if block["kind"] == "table")

    assert table["table_rows"][-1][::2] == ["Diluted EPS", "USD per share"]


def test_paginated_blocks_have_stable_anchors_and_no_page_overlap(workspace_client):
    full = workspace_client.get("/api/documents/AAPL/latest", params={"item": "1A"}).json()
    first = workspace_client.get("/api/documents/AAPL/latest", params={"item": "1A", "limit": 2}).json()
    second = workspace_client.get("/api/documents/AAPL/latest", params={"item": "1A", "limit": 2, "offset": 2}).json()

    assert first["blocks"] + second["blocks"] == full["blocks"][:4]


def test_search_filters_company_form_and_item_without_widening(workspace_client):
    result = workspace_client.get("/api/search", params={"q": "tariffs", "tickers": "AAPL", "form": "10-K", "item": "1A"}).json()

    assert {(hit["filing"]["ticker"], hit["filing"]["form"], hit["section_label"])
            for hit in result["results"]} == {("AAPL", "10-K", "1A")}


def test_empty_watchlist_scope_does_not_search_all_companies(workspace_client):
    assert workspace_client.get("/api/search", params={"tickers": ""}).json()["results"] == []


def test_search_hit_opens_its_exact_document_and_requested_chunk(workspace_client):
    result = workspace_client.get("/api/search", params={"q": "tariffs", "tickers": "AAPL", "form": "10-K", "limit": 1, "offset": 1}).json()
    hit = result["results"][0]
    page = workspace_client.get(f"/api/documents/AAPL/{hit['filing']['accession']}",
        params={"document_id": hit["filing"]["document_id"], "chunk_id": hit["chunk_id"], "limit": 1}).json()

    assert (page["filing"]["accession"], page["selected_section"], page["focus_anchor"]) == (
        hit["filing"]["accession"], hit["section_label"], page["blocks"][0]["id"])


@pytest.mark.parametrize("parameters", [
    {"limit": 51}, {"offset": 1001}, {"tickers": "AAPL;DROP TABLE filings"},
    {"tickers": ",".join(f"T{i}" for i in range(51))}, {"q": "a" * 301},
    {"form": "invalid"}, {"item": "1A%"},
])
def test_search_rejects_unbounded_or_invalid_filters(workspace_client, parameters):
    assert workspace_client.get("/api/search", params=parameters).status_code == 422


@pytest.fixture
def live_source(monkeypatch, tmp_path):
    status = runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
                                  runtime.Availability.HEALTHY, "LIVE", "ready", False)
    monkeypatch.setattr(runtime, "runtime_status", lambda: status)
    monkeypatch.setattr(runtime, "require_live_backend", lambda service: object())
    filing = dict(ticker="AAPL", company="Apple Inc.", cik=320193,
                  accession="0000320193-25-000079", form="10-K",
                  filing_date=date(2025, 10, 31), report_date=date(2025, 9, 27))
    url = "https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl.htm"
    text = ("Supplier concentration and export controls create risk. " * 7).strip()
    html = f"<html><body><p>Cover page kept in full source view.</p><h2>Item 1A. Risk Factors</h2><p>{text}</p><p>Additional paragraph not indexed.</p><table><tr><th>Metric</th><th>2025</th></tr><tr><td>Revenue</td><td>100</td></tr></table></body></html>".encode()
    document = dict(id=77, filename="aapl.htm", doc_type="primary", url=url,
                    content_sha256=hashlib.sha256(html).hexdigest(), char_len=600)
    chunks = [dict(id=901, section_label="1A", section_title="Risk Factors", ordinal=0, content=text)]
    monkeypatch.setattr(documents, "settings", SimpleNamespace(cache_dir=str(tmp_path)))

    @contextmanager
    def connection():
        yield object()

    def live_filing(connection, ticker, accession, form):
        if ticker != "AAPL" or (accession is not None and accession != filing["accession"]):
            raise LookupError("That indexed filing is not available for this company.")
        return dict(filing)

    monkeypatch.setattr(documents, "_connection", connection)
    monkeypatch.setattr(documents, "_live_filing", live_filing)
    monkeypatch.setattr(documents, "_live_documents", lambda connection, accession: [dict(document)])
    monkeypatch.setattr(documents, "_live_chunks", lambda connection, identifier: list(chunks))
    monkeypatch.setattr(documents, "_demo_sources", lambda: pytest.fail("Live mode accessed synthetic sources"))
    cache = tmp_path / hashlib.sha256(url.encode()).hexdigest()
    cache.write_bytes(html)
    metadata = cache.with_name(f"{cache.name}.meta.json")
    metadata.write_text(json.dumps(dict(url=url, status=200, sha256=hashlib.sha256(html).hexdigest())))
    return SimpleNamespace(filing=filing, document=document, chunks=chunks, cache=cache, metadata=metadata)


def test_live_reader_uses_full_cached_source_including_unindexed_text(workspace_client, live_source):
    result = workspace_client.get("/api/documents/AAPL/0000320193-25-000079", params={"item": "1A"}).json()

    assert (result["coverage"]["kind"], result["coverage"]["source_verified"],
            any("Additional paragraph not indexed" in block["text"] for block in result["blocks"])) == ("full_source", True, True)


def test_full_document_view_keeps_text_outside_detected_items(workspace_client, live_source):
    result = workspace_client.get("/api/documents/AAPL/0000320193-25-000079", params={"item": "ALL"}).json()

    assert result["blocks"][0]["text"] == "Cover page kept in full source view."


def test_missing_cached_source_reports_partial_indexed_coverage(workspace_client, live_source):
    live_source.cache.unlink()
    result = workspace_client.get("/api/documents/AAPL/0000320193-25-000079").json()

    assert (result["coverage"]["kind"], result["coverage"]["source_verified"], result["availability"],
            result["blocks"][0]["chunk_ids"]) == ("indexed_passages", False, "degraded", [901])


def test_corrupt_cache_is_left_untouched_and_never_called_complete(workspace_client, live_source):
    live_source.cache.write_bytes(b"not the document whose digest was recorded")
    before = live_source.cache.read_bytes()
    result = workspace_client.get("/api/documents/AAPL/0000320193-25-000079").json()

    assert (result["coverage"]["kind"], live_source.cache.read_bytes()) == ("indexed_passages", before)


def test_source_from_another_url_fails_integrity_verification(workspace_client, live_source):
    metadata = json.loads(live_source.metadata.read_text())
    metadata["url"] = "https://www.sec.gov/another-filing.htm"
    live_source.metadata.write_text(json.dumps(metadata))

    assert workspace_client.get("/api/documents/AAPL/0000320193-25-000079").json()["coverage"]["kind"] == "indexed_passages"


def test_live_exact_missing_filing_does_not_use_demo_or_latest(workspace_client, live_source):
    assert workspace_client.get("/api/documents/AAPL/0000320193-24-000099").status_code == 404


def test_document_from_another_filing_is_not_opened(workspace_client, live_source):
    assert workspace_client.get("/api/documents/AAPL/0000320193-25-000079", params={"document_id": 78}).status_code == 404


def test_live_search_retains_source_and_chunk_identity(workspace_client, live_source, monkeypatch):
    row = {**live_source.filing, "document_id": 77, "filename": "aapl.htm", "doc_type": "primary",
           "url": live_source.document["url"], "chunk_id": 901, "section_label": "1A",
           "section_title": "Risk Factors", "content": live_source.chunks[0]["content"], "score": 0.7}
    monkeypatch.setattr(documents, "_query", lambda connection, sql, parameters: [row])
    result = workspace_client.get("/api/search", params={"q": "export controls", "tickers": "AAPL", "item": "1A"}).json()
    hit = result["results"][0]

    assert (result["is_synthetic"], hit["filing"]["accession"], hit["filing"]["document_id"],
            hit["chunk_id"], hit["section_label"], hit["filing"]["source_url"]) == (
                False, live_source.filing["accession"], 77, 901, "1A", live_source.document["url"])


def test_scoped_all_forms_search_keeps_ranking_pagination_and_exact_sources(workspace_client, live_source, monkeypatch):
    annual = {**live_source.filing, "document_id": 77, "filename": "aapl.htm", "doc_type": "primary",
              "url": live_source.document["url"], "chunk_id": 901, "section_label": "1A",
              "section_title": "Risk Factors", "content": 'Net revenue and export controls.', "score": 0.9}
    quarterly = {**annual, "accession": "0000320193-25-000090", "form": "10-Q", "document_id": 78,
                 "filename": "aapl-quarter.htm", "chunk_id": 902, "score": 0.8,
                 "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019325000090/aapl-quarter.htm"}
    calls = []

    def query(connection, sql, parameters):
        calls.append((connection, sql, parameters))
        if len(calls) == 1:
            # Primary and alternate symbols resolve to the same company.
            return [{"cik": 320193}, {"cik": 320193}]
        return [annual, quarterly, {**annual, "chunk_id": 903, "score": 0.7}]

    monkeypatch.setattr(documents, "_query", query)
    result = workspace_client.get('/api/search', params={
        'q': '"net revenue"', 'tickers': 'aapl-old,AAPL', 'limit': 2}).json()

    assert [(hit['filing']['accession'], hit['filing']['document_id'], hit['filing']['form'],
             hit['chunk_id'], hit['score'], hit['filing']['source_url']) for hit in result['results']] == [
        (annual['accession'], 77, '10-K', 901, 0.9, annual['url']),
        (quarterly['accession'], 78, '10-Q', 902, 0.8, quarterly['url']),
    ]
    assert result['form'] is None and result['has_more'] is True and result['is_synthetic'] is False
    assert len(calls) == 2 and calls[0][0] is calls[1][0]
    assert calls[0][2] == (['AAPL-OLD', 'AAPL'], ['AAPL-OLD', 'AAPL'])
    assert calls[1][2] == ['"net revenue"', '"net revenue"', [320193], 3, 0]
    # This is a query-plan invariant: filtering only the company join caused
    # the real All-forms LULU search to scan broadly and exceed its time limit.
    assert 'ch.cik = any(%s)' in calls[1][1] and 'f.cik = ch.cik' in calls[1][1]


def test_unknown_selected_company_returns_no_hits_without_searching_the_corpus(workspace_client, live_source, monkeypatch):
    calls = []

    def query(connection, sql, parameters):
        calls.append(sql)
        assert 'from chunks ch' not in sql
        return []

    monkeypatch.setattr(documents, '_query', query)
    result = workspace_client.get('/api/search', params={'q': 'revenue', 'tickers': 'UNKNOWN'}).json()

    assert (result['results'], result['availability'], result['has_more'], len(calls)) == ([], 'healthy', False, 1)


def test_unscoped_live_search_does_not_resolve_or_add_a_company_filter(workspace_client, live_source, monkeypatch):
    calls = []
    monkeypatch.setattr(documents, '_search_company_ciks', lambda *_args: pytest.fail('Unscoped search resolved a company'))
    monkeypatch.setattr(documents, '_query', lambda connection, sql, parameters: calls.append((sql, parameters)) or [])
    result = workspace_client.get('/api/search', params={'q': 'revenue'}).json()

    assert result['tickers'] is None and result['availability'] == 'healthy'
    assert len(calls) == 1 and calls[0][1] == ['revenue', 'revenue', 21, 0]
    assert 'ch.cik = any(%s)' not in calls[0][0]


def test_selected_company_search_preserves_form_item_and_requested_page(monkeypatch):
    connection = object()
    calls = []

    def query(selected_connection, sql, parameters):
        assert selected_connection is connection
        calls.append((sql, parameters))
        return [{'cik': 789019}, {'cik': 320193}, {'cik': 320193}] if len(calls) == 1 else []

    monkeypatch.setattr(documents, '_query', query)
    documents._live_search(connection, 'tariffs', ['AAPL', 'MSFT', 'AAPL-OLD'], '10-K', '1A', 20, 7)

    assert calls[1][1] == ['tariffs', 'tariffs', [320193, 789019], '10-K', '1A', '%-1A', 8, 20]
    assert "f.status = 'ingested'" in calls[1][0] and 'f.form = %s' in calls[1][0]


def test_empty_company_resolution_does_not_access_the_database(monkeypatch):
    monkeypatch.setattr(documents, '_query', lambda *_args: pytest.fail('An empty company selection accessed the database'))

    assert documents._live_search(object(), 'revenue', [], None, None, 0, 20) == []


def test_empty_live_watchlist_never_queries_the_whole_corpus(workspace_client, live_source, monkeypatch):
    monkeypatch.setattr(documents, "_live_search", lambda *args: pytest.fail("Empty scope widened to the corpus"))

    assert workspace_client.get("/api/search", params={"q": "tariffs", "tickers": ""}).json()["results"] == []


def test_blank_live_search_prompts_for_keywords_without_scanning_the_corpus(workspace_client, live_source, monkeypatch):
    monkeypatch.setattr(documents, "_live_search", lambda *args: pytest.fail("Blank search scanned the corpus"))
    result = workspace_client.get("/api/search", params={"q": "   "}).json()

    assert (result["results"], result["message"]) == ([], "Enter keywords to search indexed filing passages.")


def test_live_chunk_focus_paginates_to_its_unique_source_block(workspace_client, live_source):
    result = workspace_client.get("/api/documents/AAPL/0000320193-25-000079",
        params={"document_id": 77, "chunk_id": 901, "item": "1A", "limit": 1}).json()

    assert (result["offset"], result["blocks"][0]["chunk_ids"], result["focus_anchor"]) == (1, [901], result["blocks"][0]["id"])


@pytest.mark.parametrize("path", ["/api/documents/AAPL/latest", "/api/search?q=tariffs"])
def test_live_database_failure_is_unavailable_without_synthetic_fallback(workspace_client, monkeypatch, path):
    status = runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE,
                                  runtime.Availability.UNAVAILABLE, "LIVE", "offline", False)
    monkeypatch.setattr(runtime, "runtime_status", lambda: status)
    monkeypatch.setattr(documents, "_demo_sources", lambda: pytest.fail("Live mode accessed synthetic sources"))

    assert workspace_client.get(path).status_code == 503


def test_database_transaction_is_read_only_and_returned_on_search_error(monkeypatch):
    calls = []

    class Connection:
        def execute(self, statement):
            calls.append(statement)
        def rollback(self):
            calls.append("rollback")
        def close(self):
            calls.append("close")

    monkeypatch.setattr(documents.db, "connect", lambda: Connection())
    with pytest.raises(runtime.DataUnavailable):
        with documents._connection():
            raise psycopg.OperationalError("private database failure details")

    assert calls == ["set transaction read only", "set local statement_timeout = '5000ms'", "rollback", "close"]


def test_the_reader_parses_a_verified_source_once_and_reuses_the_text(monkeypatch, live_source):
    # Parsing the HTML is the reader's whole cost; a second open of the same
    # verified document must not parse again.
    calls = []
    original = documents.parse.html_to_text
    monkeypatch.setattr(documents.parse, "html_to_text", lambda html: calls.append(1) or original(html))
    first = documents._source_text(live_source.document)
    second = documents._source_text(live_source.document)
    assert first and first == second and len(calls) == 1


def test_a_rewritten_cache_file_is_read_again_instead_of_served_from_memory(live_source):
    assert documents._source_text(live_source.document)
    live_source.cache.write_bytes(b"<html><body><p>Replaced bytes with a different digest.</p></body></html>")
    assert documents._source_text(live_source.document) is None

