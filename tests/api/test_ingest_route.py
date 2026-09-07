"""POST /api/companies/{ticker}/ingest: the gates in order, the done frame
with attempt errors reduced to type and transience, a safe error frame,
and work that outlives the client."""
from __future__ import annotations

import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import anyio
import pytest

from api.services import keys

from api import sse, streaming
from api.schemas import IngestResult
from api.services import ingest as ingest_service
from tests.api.conftest import CSRF, parse_frames, stream_text
from tests.ingestion_helpers import budget_settings
from fa import config

PATH = "/api/companies/AAPL/ingest"
RESULT = {
    "ticker": "AAPL", "filings_registered": 6, "filings_ingested": 6, "failed": 1, "chunks": 1204,
    "fact_rows": 25135,
    "readiness": {"cik": 320193, "state": "ready", "filings_ingested": 6, "filings_processing": 0,
                  "filings_failed": 1, "chunks": 1204, "facts": 25135, "ready": True},
    "attempts": [
        {"accession": "0000320193-26-000079", "state": "ingested", "chunks": 300, "error": None},
        {"accession": "0000320193-26-000041", "state": "failed", "chunks": 0,
         "error": {"error_type": "EdgarRequestError", "message": "503 from sec.gov key sk-abcdefghij",
                   "transient": True}},
    ],
}


class FakeIngest:
    def __init__(self, result=RESULT, *, error=None, pause=0.0):
        self.result, self.error, self.pause = result, error, pause
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.completed = threading.Event()

    def ingest(self, ticker, api_key=None):
        self.started.set()
        self.calls.append((ticker, api_key))
        time.sleep(self.pause)
        self.release.wait(5)
        self.completed.set()
        if self.error is not None:
            raise self.error
        return dict(self.result)


@pytest.fixture
def public(live, monkeypatch):
    monkeypatch.setenv("ALLOW_PUBLIC_INGEST", "1")
    monkeypatch.setattr(config, "settings", budget_settings(config.settings))
    fake = FakeIngest()
    live(SimpleNamespace(ingest=fake.ingest))
    return fake


def test_demo_mode_is_operator_only(demo_client):
    response = demo_client.post(PATH, headers=CSRF)

    assert response.status_code == 503
    assert response.json() == {"error": {"code": "unavailable", "service": "ingestion",
                                         "message": "Ingestion is operator-only on this deployment."}}


def test_missing_embedding_budget_is_a_clear_prerequisite_before_ingestion(live, live_client, monkeypatch):
    monkeypatch.setenv("ALLOW_PUBLIC_INGEST", "1")
    monkeypatch.setattr(config, "settings", replace(budget_settings(), ingest_max_input_tokens=0))
    fake = FakeIngest()
    live(SimpleNamespace(ingest=fake.ingest))

    response = live_client.post(PATH, headers=CSRF)

    assert response.status_code == 503
    assert "embedding token limit" in response.json()["error"]["message"]
    assert fake.calls == []


def test_live_mode_without_the_flag_is_operator_only(live, live_client, monkeypatch):
    monkeypatch.delenv("ALLOW_PUBLIC_INGEST", raising=False)
    live(SimpleNamespace(ingest=lambda ticker, api_key=None: RESULT))

    assert live_client.post(PATH, headers=CSRF).status_code == 503
    # The operator gate comes before the directory gate.
    assert live_client.post("/api/companies/ZZZZ/ingest", headers=CSRF).status_code == 503


def test_an_unknown_ticker_is_a_404(public, live_client):
    response = live_client.post("/api/companies/zzzz/ingest", headers=CSRF)

    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Unknown ticker: ZZZZ"}}
    assert public.calls == []


def test_a_shared_deployment_needs_the_visitor_key(public, live_client, monkeypatch):
    monkeypatch.setenv("REQUIRE_USER_KEY", "1")
    # A visitor key is verified with OpenAI before any filing is touched.
    monkeypatch.setattr(keys, "validate", lambda key: (True, keys.VERIFIED_MESSAGE))

    status, text = stream_text(live_client, PATH)
    with_key = stream_text(live_client, PATH, headers={"X-OpenAI-Key": "sk-visitor-key-000000000000"})

    assert status == 200
    assert parse_frames(text) == [("error", {
        "error_code": "api_key_required",
        "message": "This shared deployment ingests new companies with your own OpenAI key; "
                   "add one in settings first."})]
    assert parse_frames(with_key[1])[-1][0] == "done"
    assert public.calls == [("AAPL", "sk-visitor-key-000000000000")]


def test_the_done_frame_carries_the_summary_without_error_messages(public, live_client):
    status, text = stream_text(live_client, "/api/companies/aapl/ingest")
    frames = parse_frames(text)

    assert status == 200 and "sk-abcdefghij" not in text and "503 from sec.gov" not in text
    assert frames[0] == ("status", {
        "label": "Ingesting AAPL",
        "detail": "Fetching filings, loading XBRL facts, embedding sections. A minute or three."})
    event, done = frames[-1]
    assert event == "done"
    assert done["label"] == "Ingested 6 filings, 1,204 chunks, 25,135 facts"
    assert done["attempts"][1]["error"] == {"error_type": "EdgarRequestError", "transient": True}
    assert done["attempts"][0]["error"] is None
    assert done["readiness"]["ready"] is True and done["failed"] == 1
    IngestResult.model_validate(done)
    assert public.calls == [("AAPL", None)]


def test_a_failing_ingestion_is_a_safe_error_frame(public, live_client):
    public.error = RuntimeError("psycopg lost connection; key sk-abcdefghijklmnop")

    status, text = stream_text(live_client, PATH)

    assert status == 200 and "psycopg" not in text and "sk-abcdefghijklmnop" not in text
    assert parse_frames(text)[-1] == ("error", {
        "error_code": "ingest_failed",
        "message": "Ingestion could not be completed. Retry later or contact the operator."})


def test_keepalives_keep_the_socket_warm_during_a_long_ingestion(public, live_client, monkeypatch):
    monkeypatch.setattr(streaming, "KEEPALIVE_SECONDS", 0.02)
    public.pause = 0.15

    frames = parse_frames(stream_text(live_client, PATH)[1])

    assert ("keepalive", None) in frames and frames[-1][0] == "done"


@pytest.mark.anyio
async def test_ingestion_finishes_after_the_client_leaves(public):
    public.release.clear()
    frames = ingest_service.stream("AAPL", backend=SimpleNamespace(ingest=public.ingest), api_key=None,
                                   keepalive=0.05)

    first = await frames.__anext__()
    await frames.aclose()

    assert "Ingesting AAPL" in first
    assert await anyio.to_thread.run_sync(public.started.wait, 2)
    assert not public.completed.is_set()
    public.release.set()
    assert await anyio.to_thread.run_sync(public.completed.wait, 2)
    await sse.drain_detached()


def test_ingestion_needs_the_csrf_header(demo_client):
    assert demo_client.post(PATH).status_code == 403


def test_sanitized_result_tolerates_a_minimal_backend_dict():
    done = ingest_service.sanitized_result({"filings_ingested": 0, "chunks": 0, "fact_rows": 0}, "AAPL")

    assert done["ticker"] == "AAPL" and done["attempts"] == [] and done["readiness"] == {}
    assert done["label"] == "Ingested 0 filings, 0 chunks, 0 facts"
    IngestResult.model_validate(done)
