"""GET /api/companies/{ticker}/coverage: contract, envelope and read-only reads."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import runtime
from api.main import create_app
from api.services import coverage as service
from fa import coverage as cov

LIVE = runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY, "LIVE", "ready", False)
CUTOFFS = {"acceptance": datetime(2026, 9, 8, 16, 31, tzinfo=timezone.utc), "filing_date": date(2026, 9, 8)}


def _view(ticker: str = "ACME", cache_status: str = "cached") -> dict:
    cells = {source: cov.cell("supported", "column_built", label="Q2 2026") for source in cov.PERIOD_SOURCES}
    cells["primary_document"] = cov.cell("unavailable", "missing_in_corpus", why="ingestion_failed:RateLimitError")
    record = {"ticker": ticker, "cik": 1, "name": "Acme Corp", "fiscal_year_end": "1231",
              "submissions_cache": {"status": cache_status, "fetched_at": "2026-09-09T02:50:18+00:00"},
              "periodic_facts_max_filed": "2026-08-05", "company_sources": cov.company_source_cells(),
              "analysis_error": None,
              "periods": [{"key": "Q:2026-06-30", "kind": "quarter", "end": "2026-06-30", "label": "Q2 2026",
                           "observed": True, "post_cutoff": False,
                           "report": {"accession": "0000000001-26-000001", "form": "10-Q", "filing_date": "2026-08-05",
                                      "acceptance": "2026-08-05T20:01:00+00:00"}, "cells": cells}]}
    filings = [{"accession": "0000000001-26-000001", "form": "10-Q", "filing_date": date(2026, 8, 5),
                "report_date": date(2026, 6, 30), "status": "failed", "error_code": "RateLimitError",
                "primary_chunks": 0, "ex99_chunks": 0}]
    return cov.coverage_view(record, filings, {}, CUTOFFS, date(2026, 10, 15))


@pytest.fixture
def demo_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    with TestClient(create_app()) as client:
        yield client


@pytest.fixture
def live_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.setattr(runtime, "runtime_status", lambda: LIVE)
    monkeypatch.setattr(runtime, "require_live_backend", lambda service="": object())
    monkeypatch.setattr(service, "_version", lambda: "2026-09-08T16:31:19+00:00:20178")
    service.clear_caches()
    with TestClient(create_app()) as client:
        yield client
    service.clear_caches()


def test_the_route_is_in_the_openapi_document(demo_client):
    assert "/api/companies/{ticker}/coverage" in demo_client.get("/api/openapi.json").json()["paths"]


def test_demo_mode_says_coverage_is_not_assessed(demo_client):
    body = demo_client.get("/api/companies/AAPL/coverage").json()
    assert (body["availability"], body["is_synthetic"]) == ("unavailable", True)


def test_demo_mode_names_the_reason(demo_client):
    assert "synthetic" in demo_client.get("/api/companies/AAPL/coverage").json()["message"]


def test_an_unknown_ticker_gets_the_404_envelope_in_demo_mode(demo_client):
    response = demo_client.get("/api/companies/ZZZZ/coverage")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")


def test_an_unknown_ticker_gets_the_404_envelope_in_live_mode(live_client, monkeypatch):
    def missing(conn, ticker, **_):
        raise LookupError(f"{ticker} is not in the filing corpus.")
    monkeypatch.setattr(service, "_live_coverage", lambda ticker, version, today: missing(None, ticker))
    response = live_client.get("/api/companies/ZZZZ/coverage")
    assert (response.status_code, response.json()["error"]) == (404, {"code": "not_found", "message": "ZZZZ is not in the filing corpus."})


def test_a_live_row_keeps_the_matrix_class_key(live_client, monkeypatch):
    monkeypatch.setattr(service, "_live_coverage", lambda ticker, version, today: _view(ticker))
    body = live_client.get("/api/companies/acme/coverage").json()
    assert body["periods"][0]["cells"][1] == {"source": "primary_document", "label": "Filing text indexed", "class": "unavailable",
                                               "rule": "missing_in_corpus", "reason": "Indexing failed on a rate limit; retry pending."}


def test_a_live_row_marks_each_filing(live_client, monkeypatch):
    monkeypatch.setattr(service, "_live_coverage", lambda ticker, version, today: _view(ticker))
    filing = live_client.get("/api/companies/ACME/coverage").json()["filings"][0]
    assert (filing["state"], filing["period_key"]) == ("not_indexed", "Q:2026-06-30")


def test_a_live_row_carries_its_as_of_dates(live_client, monkeypatch):
    monkeypatch.setattr(service, "_live_coverage", lambda ticker, version, today: _view(ticker))
    as_of = live_client.get("/api/companies/ACME/coverage").json()["as_of"]
    assert (as_of["corpus_max_filing_date"], as_of["periodic_facts_max_filed"]) == ("2026-09-08", "2026-08-05")


def test_an_uncached_calendar_is_the_message(live_client, monkeypatch):
    monkeypatch.setattr(service, "_live_coverage", lambda ticker, version, today: _view(ticker, "not_cached"))
    body = live_client.get("/api/companies/ACME/coverage").json()
    assert body["calendar"]["status"] == "unavailable" and body["message"] == body["calendar"]["reason"]


def test_a_database_failure_is_a_503_envelope(live_client, monkeypatch):
    def broken(ticker, version, today):
        raise OSError("connection refused")
    monkeypatch.setattr(service, "_live_coverage", broken)
    response = live_client.get("/api/companies/ACME/coverage")
    assert (response.status_code, response.json()["error"]["code"]) == (503, "unavailable")


def test_the_live_read_is_read_only_and_never_fetches_from_sec(live_client, monkeypatch, tmp_path):
    statements: list[str] = []

    class Conn:
        def execute(self, sql, params=None):
            statements.append(" ".join(sql.split()).lower())
            return self

        def close(self):
            pass

    def no_network(*_args, **_kwargs):
        raise AssertionError("an SEC request was made")

    monkeypatch.setattr("fa.edgar_client.EdgarClient.get_json", no_network)
    monkeypatch.setattr("requests.Session.request", no_network)
    monkeypatch.setattr(service.db, "connect", lambda: Conn())
    monkeypatch.setattr(service, "settings", SimpleNamespace(cache_dir=str(tmp_path)))
    monkeypatch.setattr(service.coverage, "company_coverage",
                        lambda conn, ticker, today, submissions_cache: (conn.execute("select 1"), _view(ticker))[1])
    assert live_client.get("/api/companies/ACME/coverage").status_code == 200
    assert statements[:2] == ["set transaction read only", "set local statement_timeout = '8s'"]
    assert all(sql.startswith(("select", "set ")) for sql in statements)
