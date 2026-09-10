"""The in-app ingest click must leave a company completely queryable."""
from dataclasses import replace
from datetime import date

from fa.public_ingestion import ingestion_policy, five_years_ago

import fa.ingest
from fa import pipeline
from fa.config import settings
from tests.ingestion_helpers import budget_settings


def _capture(captured):
    def fake_ingest_ticker(ticker, since=None, limit="unset", api_key=None, budget=None, **kwargs):
        captured.update(ticker=ticker, since=since, limit=limit, budget=budget)
        return {"filings_ingested": 0, "chunks": 0, "fact_rows": 0}
    return fake_ingest_ticker


def test_ingest_click_covers_every_discovered_filing_by_default(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(fa.ingest, "ingest_ticker", _capture(captured))
    monkeypatch.setattr(pipeline, "_effective_key", lambda key: "sk-test")
    monkeypatch.setattr(pipeline, "settings", budget_settings(settings))

    pipeline.ingest("F", api_key="sk-test", policy=ingestion_policy(pipeline.settings))

    assert captured["limit"] is None
    assert captured["since"] == five_years_ago()


def test_ingest_click_honors_a_configured_shared_deployment_cap(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(fa.ingest, "ingest_ticker", _capture(captured))
    monkeypatch.setattr(pipeline, "_effective_key", lambda key: "sk-test")
    monkeypatch.setattr(
        pipeline, "settings", replace(budget_settings(settings), public_ingest_filing_limit=4))

    pipeline.ingest("F", api_key="sk-test", policy=ingestion_policy(pipeline.settings))

    assert captured["limit"] == 4
