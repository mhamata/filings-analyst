"""The write routes after the security review: signed cookies, server-decided
free re-asks, feedback bound to the session that asked, key checks that
need a session, ingest gates for bad keys and busy slots, redaction of
tracebacks, and error envelopes that echo nothing."""
from __future__ import annotations

import logging

import pytest

from api import session, runtime
from api.limits import RateLimiter
from api.services import answers as answer_service
from api.services import console, ingest as ingest_service, keys
from fa import config
from tests.ingestion_helpers import budget_settings
from tests.api.conftest import (CSRF, FakeAnswerBackend, ask, only, own_query, parse_frames,
                                session_id_of, stream_text)


# ------------------------------------------------------------ cookies --


def test_a_session_token_round_trips_and_a_tampered_one_is_rejected():
    session_id = session.new_session_id()
    token = session.session_token(session_id)
    assert session.parse_token(token) == session_id
    assert session.parse_token(session_id) is None  # unsigned id
    assert session.parse_token(token[:-1] + ("0" if token[-1] != "0" else "1")) is None
    assert session.parse_token(f"{'0' * 32}.{'0' * 32}") is None
    assert session.parse_token("") is None


def test_an_unsigned_cookie_value_is_replaced_with_a_signed_one(demo_client):
    forged = demo_client.__class__(demo_client.app, cookies={session.SESSION_COOKIE: "0" * 32})
    response = forged.get("/api/runtime")
    assert response.status_code == 200
    token = response.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    minted = session.parse_token(token)
    assert minted and minted != "0" * 32


# ------------------------------------------------------- free re-asks --


def _final(route: str = "narrative", **extra) -> dict:
    return {"answer": "Revenue was $94.0 billion [1].", "route": route, "citations": [],
            "suggestions": [], "tickers": ["AAPL"], "query_id": 41, **extra}


def test_a_free_re_ask_needs_a_token_the_previous_answer_granted(live, live_client):
    with_retry = live(FakeAnswerBackend(_final(next_actions=[{"kind": "retry"}])))
    first = only(ask(live_client), "done")[0]
    assert first["charged"] is True and first["questions_asked"] == 1

    live(FakeAnswerBackend(_final()))
    second = only(ask(live_client, charge=False), "done")[0]
    assert second["charged"] is False and second["questions_asked"] == 1

    third = only(ask(live_client, charge=False), "done")[0]
    assert third["charged"] is True and third["questions_asked"] == 2
    assert len(with_retry.calls) == 1


def test_query_ownership_is_recorded_when_the_answer_is_logged(live, live_client):
    live(FakeAnswerBackend(_final(query_id=77)))
    ask(live_client)
    assert session.query_owners.owns(session_id_of(live_client), 77)
    assert not session.query_owners.owns(session_id_of(live_client), 78)


# -------------------------------------------------------- feedback --


def test_rating_a_question_this_session_did_not_ask_is_a_404(live, live_client):
    calls: list = []
    live(type("Backend", (), {"rate": staticmethod(lambda *a, **k: calls.append((a, k)) or True)})())
    response = live_client.post("/api/answers/500/rating", json={"value": 1}, headers=CSRF)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_query"
    assert calls == []

    own_query(live_client, 500)
    response = live_client.post("/api/answers/500/rating", json={"value": 1}, headers=CSRF)
    assert response.status_code == 200 and response.json() == {"saved": True}
    assert len(calls) == 1


def test_background_ratings_need_ownership_too(live, live_client):
    live(type("Backend", (), {"record_background_rating": staticmethod(lambda *a, **k: None)})())
    response = live_client.post("/api/answers/9/background-rating", json={"value": 1}, headers=CSRF)
    assert response.status_code == 404


def test_feedback_writes_are_rate_limited_per_session(live, live_client, monkeypatch):
    monkeypatch.setattr(session, "write_limiter", RateLimiter(2, 60.0))
    live(type("Backend", (), {"rate": staticmethod(lambda *a, **k: True)})())
    own_query(live_client, 5)
    codes = [live_client.post("/api/answers/5/rating", json={"value": 1}, headers=CSRF).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429]


# ---------------------------------------------------- console views --


def test_console_views_for_unknown_symbols_are_not_recorded(live, live_client):
    recorded: list[str] = []
    live(type("Backend", (), {"record_console_view": staticmethod(recorded.append)})())
    assert live_client.post("/api/console/view", json={"ticker": "zzzz"}, headers=CSRF).json() == {"recorded": False}
    assert live_client.post("/api/console/view", json={"ticker": "aapl"}, headers=CSRF).json() == {"recorded": True}
    assert recorded == ["AAPL"]


# ------------------------------------------------------- key checks --


def test_a_key_check_needs_an_established_session(demo_client, monkeypatch):
    monkeypatch.setattr(keys, "validate", lambda key: (True, keys.VERIFIED_MESSAGE))
    fresh = demo_client.__class__(demo_client.app)  # no cookie yet
    response = fresh.post("/api/keys/validate", json={"key": "sk-" + "a" * 30}, headers=CSRF)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "session_required"

    demo_client.get("/api/runtime")  # the SPA's first request mints the cookie
    response = demo_client.post("/api/keys/validate", json={"key": "sk-" + "a" * 30}, headers=CSRF)
    assert response.status_code == 200 and response.json()["ok"] is True


def test_key_checks_share_a_process_wide_ceiling(demo_client, monkeypatch):
    monkeypatch.setattr(keys, "validate", lambda key: (True, keys.VERIFIED_MESSAGE))
    monkeypatch.setattr(keys, "global_limiter", RateLimiter(2, 60.0))
    demo_client.get("/api/runtime")
    codes = [demo_client.post("/api/keys/validate", json={"key": "sk-" + "a" * 30}, headers=CSRF).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429]


# ------------------------------------------------------------ ingest --


@pytest.fixture
def public(live, monkeypatch):
    monkeypatch.setenv("ALLOW_PUBLIC_INGEST", "1")
    # Key/slot checks run after the explicit ingestion budget prerequisite.
    # This fixture exercises those gates with a fake backend, never a provider.
    monkeypatch.setattr(config, "settings", budget_settings(config.settings))
    return live


def _ingest_backend(calls: list):
    def ingest(ticker: str, api_key=None, **kwargs) -> dict:
        calls.append((ticker, api_key))
        return {"ticker": ticker, "filings_registered": 1, "filings_ingested": 1, "failed": 0,
                "chunks": 10, "fact_rows": 100, "readiness": {"ready": True}, "attempts": []}
    return type("Backend", (), {"ingest": staticmethod(ingest)})()


def test_a_malformed_key_never_reaches_the_ingester(public, live_client):
    calls: list = []
    public(_ingest_backend(calls))
    _status, text = stream_text(live_client, "/api/companies/AAPL/ingest", body={"policy_id": runtime.ingestion_policy()["policy_id"]}, headers={"X-OpenAI-Key": "x"})
    frames = parse_frames(text)
    assert only(frames, "error") == [{"error_code": "api_key_invalid", "message": keys.FORMAT_MESSAGE}]
    assert calls == []


def test_a_key_openai_rejects_never_reaches_the_ingester(public, live_client, monkeypatch):
    calls: list = []
    public(_ingest_backend(calls))
    monkeypatch.setattr(keys, "validate", lambda key: (False, keys.REJECTED_MESSAGE))
    _status, text = stream_text(live_client, "/api/companies/AAPL/ingest", body={"policy_id": runtime.ingestion_policy()["policy_id"]},
                                headers={"X-OpenAI-Key": "sk-" + "b" * 30})
    assert only(parse_frames(text), "error")[0]["message"] == keys.REJECTED_MESSAGE
    assert calls == []


def test_a_verified_key_ingests(public, live_client, monkeypatch):
    calls: list = []
    public(_ingest_backend(calls))
    monkeypatch.setattr(keys, "validate", lambda key: (True, keys.VERIFIED_MESSAGE))
    _status, text = stream_text(live_client, "/api/companies/AAPL/ingest", body={"policy_id": runtime.ingestion_policy()["policy_id"]},
                                headers={"X-OpenAI-Key": "sk-" + "b" * 30})
    assert only(parse_frames(text), "done")[0]["filings_ingested"] == 1
    assert calls == [("AAPL", "sk-" + "b" * 30)]
    assert ingest_service.slots.running() == set()


def test_a_running_symbol_and_a_full_house_are_refused(public, live_client, monkeypatch):
    calls: list = []
    public(_ingest_backend(calls))
    monkeypatch.setattr(ingest_service, "slots", ingest_service.IngestSlots(limit=1))
    monkeypatch.setattr(keys, "validate", lambda key: (True, keys.VERIFIED_MESSAGE))
    assert ingest_service.slots.acquire("AAPL") == "ok"
    _status, text = stream_text(live_client, "/api/companies/AAPL/ingest", body={"policy_id": runtime.ingestion_policy()["policy_id"]}, headers={"X-OpenAI-Key": "sk-" + "b" * 30})
    assert only(parse_frames(text), "error")[0]["message"] == ingest_service.DUPLICATE_MESSAGE.format(ticker="AAPL")
    _status, text = stream_text(live_client, "/api/companies/MSFT/ingest", body={"policy_id": runtime.ingestion_policy()["policy_id"]}, headers={"X-OpenAI-Key": "sk-" + "b" * 30})
    assert only(parse_frames(text), "error")[0]["message"] == ingest_service.BUSY_MESSAGE
    assert calls == []


def test_an_overlong_ticker_path_is_rejected_before_any_gate(demo_client):
    response = demo_client.post("/api/companies/" + "A" * 40 + "/ingest", headers=CSRF)
    assert response.status_code == 422
    assert "input" not in response.text


# --------------------------------------------------------- redaction --


def test_tracebacks_and_exception_text_are_redacted(caplog):
    from api import redaction

    redaction.install()
    key = "sk-proj-" + "c" * 24
    logger = logging.getLogger("fa.pipeline")
    with caplog.at_level(logging.WARNING):
        try:
            raise RuntimeError(f"invalid api key {key}")
        except RuntimeError:
            logger.exception("answer execution failed")
        logger.warning("object %r", {"authorization": f"Bearer {key}"})
    assert key not in caplog.text
    assert "sk-***" in caplog.text


# ---------------------------------------------------------- envelopes --


def test_validation_errors_wear_the_envelope_without_the_input(demo_client):
    response = demo_client.post("/api/answers", json={"question": "", "conversation_id": "x"}, headers=CSRF)
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "invalid_request"
    assert {field["loc"][-1] for field in body["error"]["fields"]} >= {"question", "conversation_id"}
    assert "input" not in response.text


def test_a_key_error_in_a_route_is_a_generic_500_not_a_404(demo_client, monkeypatch):
    def broken(ticker: str) -> dict:
        raise KeyError("name")
    monkeypatch.setattr(console, "company_summary", broken)
    response = demo_client.get("/api/companies/AAPL")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "name" not in response.json()["error"]["message"]


def test_oversized_bodies_are_refused(demo_client):
    response = demo_client.post("/api/answers", json={"question": "x" * 100_000, "conversation_id": "conv-12345678"},
                                headers=CSRF)
    assert response.status_code == 413


def test_report_source_links_pass_the_sec_allowlist():
    result = answer_service.normalize_result(
        {"answer": "x", "route": "analysis", "citations": [],
         "report": {"sources": [{"evidence_id": "F1", "url": "javascript:alert(1)"},
                                {"evidence_id": "F2", "url": "https://www.sec.gov/Archives/edgar/data/1/2/index.htm"}]}},
        context_ticker="AAPL", is_synthetic=False, charged=True, questions_asked=1, question_limit=40)
    urls = [row["url"] for row in result["report"]["sources"]]
    assert urls == [None, "https://www.sec.gov/Archives/edgar/data/1/2/index.htm"]
