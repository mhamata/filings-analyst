"""The read-side HTTP contract in demo mode: no database, no keys, no network."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import deps
from api.main import app
from api.services import console
from fa import demo_data


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.delenv("ALLOW_PUBLIC_INGEST", raising=False)
    console.clear_caches()
    deps.reset()
    with TestClient(app) as test_client:
        yield test_client
    console.clear_caches()
    deps.reset()


def test_liveness_answers_without_touching_the_backend(client):
    assert client.get("/api/health/live").json() == {"status": "ok"}


def test_readiness_and_runtime_report_the_demo_mode(client):
    ready = client.get("/api/health/ready").json()
    runtime_info = client.get("/api/runtime").json()

    assert (ready["ready"], ready["code"]) == (True, "demo")
    assert runtime_info["mode"] == "demo" and runtime_info["is_synthetic"] is True
    assert runtime_info["can_ingest"] is False
    assert runtime_info["question_limit"] == 40


def test_symbols_are_compact_rows_with_a_day_of_caching(client):
    first = client.get("/api/symbols")
    rows = first.json()

    assert ["AAPL", demo_data.COMPANIES["AAPL"].name] in rows
    assert first.headers["cache-control"] == "public, max-age=86400"
    again = client.get("/api/symbols", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304


def test_company_summary_carries_examples_and_synthetic_provenance(client):
    body = client.get("/api/companies/aapl").json()

    assert body["ticker"] == "AAPL" and body["ingested"] is True
    assert body["is_synthetic"] is True
    assert body["examples"][0].startswith("What was Apple")
    assert client.get("/api/companies/ZZZZ").status_code == 404


def test_overview_and_metrics_never_present_fixtures_as_filed_facts(client):
    overview = client.get("/api/companies/AAPL/overview").json()
    series = client.get("/api/companies/AAPL/metrics/revenue").json()

    assert overview["source"] == "SYNTHETIC EXAMPLE" and overview["is_synthetic"] is True
    assert series["source"] == "SYNTHETIC EXAMPLE"
    assert [point["period"] for point in series["points"]] == list(demo_data.QUARTERS)
    assert client.get("/api/companies/AAPL/metrics/share_price").status_code == 404


def test_filings_and_the_feed_are_labelled_synthetic(client):
    filings = client.get("/api/companies/AAPL/filings").json()
    feed = client.get("/api/filings/recent", params={"ticker": "AAPL"}).json()

    assert filings["is_synthetic"] is True and filings["source"] == "DEMO · SYNTHETIC"
    assert all(row["url"] is None or row["url"].startswith("https://") for row in filings["filings"])
    assert feed["is_synthetic"] is True
    assert feed["filings"][0]["freshness_state"] == "synthetic"


def test_market_context_in_demo_mode_is_synthetic_and_offline(client):
    quote = client.get("/api/market/AAPL/quote").json()
    history = client.get("/api/market/AAPL/history", params={"range": "1M"}).json()
    stats = client.get("/api/market/AAPL/stats").json()

    assert quote["live"] is False and quote["is_synthetic"] is True
    assert len(history["points"]) == 40 and history["is_synthetic"] is True
    assert stats["is_synthetic"] is True
    assert client.get("/api/market/AAPL/history", params={"range": "2W"}).status_code == 422


def test_unavailable_services_return_a_safe_503(client, monkeypatch):
    def broken(_ticker):
        raise console.DataUnavailable("XBRL facts", "Structured financial facts are unavailable.")

    monkeypatch.setattr(console, "overview", broken)

    response = client.get("/api/companies/AAPL/overview")

    assert response.status_code == 503
    assert response.json()["error"]["service"] == "XBRL facts"
