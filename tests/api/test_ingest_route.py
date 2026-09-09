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

from api import sse, streaming, runtime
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

    def ingest(self, ticker, api_key=None, *, policy=None, progress=None):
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
    monkeypatch.delenv("CORPUS_TRANSFER_ACTIVE", raising=False)
    monkeypatch.setattr(keys, "validate", lambda key: (True, keys.VERIFIED_MESSAGE))
    monkeypatch.setattr(config, "settings", budget_settings(config.settings))
    fake = FakeIngest()
    live(SimpleNamespace(ingest=fake.ingest))
    return fake



VISITOR_KEY = "sk-visitor-key-000000000000"

def reviewed_body():
    return {"policy_id": runtime.ingestion_policy()["policy_id"]}

def reviewed_stream(client, path=PATH):
    return stream_text(client, path, body=reviewed_body(), headers={"X-OpenAI-Key": VISITOR_KEY})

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
    response = live_client.post("/api/companies/zzzz/ingest", headers=CSRF, json=reviewed_body())

    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Unknown ticker: ZZZZ"}}
    assert public.calls == []


def test_a_shared_deployment_needs_the_visitor_key(public, live_client, monkeypatch):
    monkeypatch.setenv("REQUIRE_USER_KEY", "1")
    # A visitor key is verified with OpenAI before any filing is touched.
    monkeypatch.setattr(keys, "validate", lambda key: (True, keys.VERIFIED_MESSAGE))

    status, text = stream_text(live_client, PATH, body=reviewed_body())
    with_key = reviewed_stream(live_client)

    assert status == 200
    assert parse_frames(text) == [("error", {
        "error_code": "api_key_required",
        "message": "This shared deployment ingests new companies with your own OpenAI key; "
                   "add one in settings first."})]
    assert parse_frames(with_key[1])[-1][0] == "done"
    assert public.calls == [("AAPL", "sk-visitor-key-000000000000")]


def test_the_done_frame_carries_the_summary_without_error_messages(public, live_client):
    status, text = reviewed_stream(live_client, "/api/companies/aapl/ingest")
    frames = parse_frames(text)

    assert status == 200 and "sk-abcdefghij" not in text and "503 from sec.gov" not in text
    assert frames[0] == ("status", {
        "label": "Ingesting AAPL",
        "detail": "Discovering five years of supported filings, loading XBRL facts, and indexing within the reviewed allowance."})
    event, done = frames[-1]
    assert event == "done"
    assert done["label"] == "Ingested 6 filings, 1,204 chunks, 25,135 facts"
    assert done["attempts"][1]["error"] == {"error_type": "EdgarRequestError", "transient": True}
    assert done["attempts"][0]["error"] is None
    assert done["readiness"]["ready"] is True and done["failed"] == 1
    IngestResult.model_validate(done)
    assert public.calls == [("AAPL", VISITOR_KEY)]


def test_a_failing_ingestion_is_a_safe_error_frame(public, live_client):
    public.error = RuntimeError("psycopg lost connection; key sk-abcdefghijklmnop")

    status, text = reviewed_stream(live_client)

    assert status == 200 and "psycopg" not in text and "sk-abcdefghijklmnop" not in text
    assert parse_frames(text)[-1] == ("error", {
        "error_code": "ingest_failed",
        "message": "Ingestion could not be completed. Retry later or contact the operator."})


def test_keepalives_keep_the_socket_warm_during_a_long_ingestion(public, live_client, monkeypatch):
    monkeypatch.setattr(streaming, "KEEPALIVE_SECONDS", 0.02)
    public.pause = 0.15

    frames = parse_frames(reviewed_stream(live_client)[1])

    assert ("keepalive", None) in frames and frames[-1][0] == "done"


@pytest.mark.anyio
async def test_ingestion_finishes_after_the_client_leaves(public):
    public.release.clear()
    frames = ingest_service.stream("AAPL", backend=SimpleNamespace(ingest=public.ingest), api_key=VISITOR_KEY,
                                   policy=runtime.ingestion_policy(), keepalive=0.05)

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


def test_missing_or_stale_policy_refuses_before_key_or_directory_reads(public, live_client, monkeypatch):
    monkeypatch.setattr(keys, 'validate', lambda key: pytest.fail('key validation ran'))
    monkeypatch.setattr(ingest_service.console, 'directory', lambda: pytest.fail('directory read ran'))
    for body in (None, {'policy_id':'0'*64}):
        response=live_client.post(PATH, json=body, headers={**CSRF,'X-OpenAI-Key':VISITOR_KEY})
        assert response.status_code==409 and 'Review' in response.json()['error']['message']
    assert public.calls==[]


def test_transfer_maintenance_keeps_policy_visible_but_refuses_all_ingestion(public, live_client, monkeypatch):
    monkeypatch.setenv('CORPUS_TRANSFER_ACTIVE','1')
    monkeypatch.setattr(keys,'validate',lambda key:pytest.fail('key validation ran'))
    monkeypatch.setattr(ingest_service.console,'directory',lambda:pytest.fail('directory read ran'))
    posture=live_client.get('/api/runtime').json()
    response=live_client.post(PATH,json=reviewed_body(),headers={**CSRF,'X-OpenAI-Key':VISITOR_KEY})
    assert posture['can_ingest'] is False and posture['ingestion_policy']['requires_user_key'] is True
    assert response.status_code==503 and 'transferred' in response.json()['error']['message']
    assert public.calls==[]


def test_operator_answer_key_setting_never_authorizes_public_ingestion(public, live_client, monkeypatch):
    monkeypatch.setenv('REQUIRE_USER_KEY','0')
    monkeypatch.setattr(keys,'validate',lambda key:pytest.fail('key validation ran'))
    status,text=stream_text(live_client,PATH,body=reviewed_body())
    assert status==200 and parse_frames(text)[0][1]['error_code']=='api_key_required'
    assert public.calls==[]


def test_partial_done_keeps_cost_and_scope_gaps_with_safe_attempt_errors(public, live_client):
    public.result={**RESULT,'filings_ingested':1,'failed':1,'scope_gaps':7,'scoped_filings':10,'indexed_filings':3,
                   'protected_filings':2,'remaining_filings':4,'since_date':'2021-09-08','stopped_reason':'embedding_budget',
                   'embedding_budget':{'max_usd':'1','reserved_usd':'0.99','reserved_input_tokens':49_500_000,'dispatches':2}}
    status,text=reviewed_stream(live_client)
    done=parse_frames(text)[-1][1]
    assert (done['scope_gaps'],done['remaining_filings'],done['embedding_budget']['reserved_usd'],done['stopped_reason'])==(7,4,'0.99','embedding_budget')
    assert 'sk-abcdefghij' not in text
    IngestResult.model_validate(done)


def test_backend_progress_is_streamed_without_waiting_for_done(public, live_client, monkeypatch):
    original=public.ingest
    def progressing(ticker,**kwargs):
        kwargs['progress']('Indexing filing 1 of 2','0000320193-26-000079')
        return original(ticker,**kwargs)
    monkeypatch.setattr(runtime, 'require_live_backend', lambda service:SimpleNamespace(ingest=progressing))
    frames=parse_frames(reviewed_stream(live_client)[1])
    assert ('status',{'label':'Indexing filing 1 of 2','detail':'0000320193-26-000079'}) in frames
