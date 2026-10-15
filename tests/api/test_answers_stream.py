"""POST /api/answers: frame order, no draft text, the quota's charge and
refund, readiness before the stream, demo mode, and key hygiene."""
from __future__ import annotations

import logging
from types import SimpleNamespace

import anyio
import pytest

from api import session, sse, streaming
from api.schemas import AnswerRequest, AnswerResult
from api.services import answers
from fa.present import chat
from tests.api.conftest import (CONVERSATION, CSRF, FakeAnswerBackend, ask, events_of, only,
                                parse_frames, stream_text)
from tests.provider_helpers import KEY_TAIL, rejected_key_error

SEC_DOC = "https://www.sec.gov/Archives/edgar/data/320193/000032019326000079/aapl-20260627.htm"
FACT = {
    "n": "F1", "header": "Apple Inc. | 10-Q | Revenues",
    "snippet": "Revenues = 94,036,000,000 USD (period ended 2026-06-27; accession 0000320193-26-000079)",
    "url": SEC_DOC, "source_url": "javascript:alert(1)", "cik": 320193, "ticker": "AAPL",
    "company": "Apple Inc.", "form": "10-Q", "filed_date": "2026-07-31", "period": "Q3 2026",
    "period_end": "2026-06-27", "accession": "0000320193-26-000079", "section": None,
    "value": 94036000000, "unit": "USD", "tier": 1, "metric": "revenue", "period_label": "Q3 2026",
    "evidence_span": {"kind": "structured_fact", "concept": "Revenues", "value": 94036000000,
                      "unit": "USD", "period_end": "2026-06-27"},
}
CARD = {
    "text": "2026-08-01 · Apple reported record services revenue in the quarter [W1]",
    "sources": [{"n": 1, "title": "Reuters", "url": "https://www.reuters.com/apple-q3",
                 "domain": "reuters.com", "tier": "press"},
                {"n": 2, "title": "Odd", "url": "javascript:alert(1)", "domain": "odd.example",
                 "tier": "web"}],
    "tiers": ["press", "web"], "followups": [{"text": "What is Apple's services margin?", "kind": "filings"}],
    "dropped_units": 0,
}
PARTIAL = {
    "answer": "Revenue was $94.0 billion in the quarter ended June 27, 2026 [F1].",
    "route": "numeric", "tier": 1, "citations": [FACT],
    "suggestions": ["How has Apple's revenue trended over the last eight quarters?"],
    "enrichment": None, "selected_accessions": ["0000320193-26-000079"], "tickers": ["AAPL"],
    "latency_ms": 4210, "can_rate": True, "verification_failed": False,
    "evidence_unavailable": False, "outside_corpus_transcript": False, "error_code": None,
    "source_state": "tier_1_xbrl",
    "timings": {"nodes_ms": {"retrieve": 100}, "total_ms": 4210, "first_token_ms": 900},
    "usage": {"input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050,
              "cached_tokens": 200, "models": {"gpt-5": {"input_tokens": 1000}}},
    "cache_hit": False, "conversation_continuable": True, "omitted_sentences": 0,
    "omitted_details": [], "next_actions": [], "report": None,
}
FINAL = {
    **PARTIAL,
    "enrichment": {**CARD, "usage": {"model": "gpt-5", "web_search_calls": 2},
                   "dropped_examples": [{"reason": "no source", "unit": "x"}]},
    "rule_events": [{"rule": "figure", "decision": "pass"}],
    "cost_usd": 0.0123, "query_id": 77,
}
OUT_OF_SCOPE = {**PARTIAL, "answer": "That question does not match an ingested company.",
                "route": "out_of_scope", "tier": None, "citations": [],
                "source_state": "policy_refusal", "query_id": 78}
SERVICE_BUSY = {
    "answer": "The answer service is handling its maximum number of questions. Retry shortly.",
    "route": "service_busy", "tier": None, "citations": [], "suggestions": [],
    "enrichment": None, "selected_accessions": [], "latency_ms": 250, "query_id": None,
    "can_rate": False, "source_state": "unavailable", "verification_failed": False,
    "evidence_unavailable": False, "outside_corpus_transcript": False,
    "error_code": "concurrency_limit",
    "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "models": {}},
    "next_actions": [{"kind": "retry"}],
}
FULL_SCRIPT = [
    ("event", "Restating the question"),
    ("event", "Searching the filings"),
    ("token", " ".join(f"secretdraft{n}" for n in range(30))),
    ("event", "Drafting with citations"),
    ("event", "Verifying the numbers"),
    ("answer", PARTIAL),
    ("event", "Assembling citations"),
    ("background", {**CARD, "streaming": True}),
    ("event", "Searching the web for background"),
]


def _install(live, fake: FakeAnswerBackend) -> FakeAnswerBackend:
    live(SimpleNamespace(answer=fake.answer))
    return fake


def _session_id(client) -> str:
    # The cookie carries a signed token; the quota is keyed by the id inside it.
    return session.parse_token(client.cookies.get("fa_session"))


# ------------------------------------------------------------------ order --


def test_frames_arrive_in_contract_order_with_the_reading_status_first(live, live_client):
    fake = _install(live, FakeAnswerBackend(FINAL, script=FULL_SCRIPT))

    frames = ask(live_client, context_ticker="AAPL")

    assert events_of(frames) == ["status", "status", "status", "progress", "status", "status",
                                 "answer", "status", "background", "status", "done"]
    assert frames[0] == ("status", {"label": "Reading the filings", "node": "start", "draft": 0})
    names = events_of(frames)
    assert names.index("progress") < names.index("answer") < names.index("background") < names.index("done")
    assert len(fake.calls) == 1


def test_the_answer_frame_is_the_partial_and_done_is_the_final(live, live_client):
    _install(live, FakeAnswerBackend(FINAL, script=FULL_SCRIPT))

    frames = ask(live_client, context_ticker="AAPL")
    (answer,) = only(frames, "answer")
    (done,) = only(frames, "done")

    AnswerResult.model_validate(answer)
    AnswerResult.model_validate(done)
    assert (answer["query_id"], answer["cost_usd"], answer["enrichment"]) == (None, None, None)
    assert (done["query_id"], done["cost_usd"]) == (77, 0.0123)
    assert done["enrichment"]["text"].startswith("2026-08-01")
    assert done["presentation"]["badge"] == {"label": "NUMERIC · XBRL FACTS", "tone": "numeric"}
    assert done["presentation"]["web"]["sources"][0]["url"] == "https://www.reuters.com/apple-q3"


def test_server_only_keys_never_leave_and_urls_are_safe(live, live_client):
    _install(live, FakeAnswerBackend(FINAL, script=FULL_SCRIPT))

    frames = ask(live_client, context_ticker="AAPL")
    (done,) = only(frames, "done")
    (background,) = only(frames, "background")

    for key in ("rule_events", "context_blocks", "timings", "selected_accessions"):
        assert key not in done
    assert done["usage"] == {"input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050,
                             "cached_tokens": 200}
    assert "usage" not in done["enrichment"] and "dropped_examples" not in done["enrichment"]
    assert [source["url"] for source in done["enrichment"]["sources"]] == [
        "https://www.reuters.com/apple-q3", None]
    assert background["enrichment"]["streaming"] is True
    assert [source["url"] for source in background["enrichment"]["sources"]] == [
        "https://www.reuters.com/apple-q3", None]
    (citation,) = done["citations"]
    assert citation["url"] == SEC_DOC and citation["source_url"] is None


def test_draft_text_never_leaves_the_server_only_word_counts(live, live_client):
    script = [("token", " ".join(f"secretdraft{n}" for n in range(30))),
              ("token", " ".join(f"secretdraft{n}" for n in range(30, 55)))]
    _install(live, FakeAnswerBackend(FINAL, script=script))

    status, text = stream_text(live_client, "/api/answers",
                               {"question": "What was Apple's revenue?", "conversation_id": CONVERSATION})

    assert status == 200 and "secretdraft" not in text
    assert only(parse_frames(text), "progress") == [{"words": 30}, {"words": 55}]


def test_a_second_draft_counts_up_and_words_start_over(live, live_client):
    script = [("token", " ".join(["w"] * 30)),
              ("event", "Drafting with citations"),
              ("event", "Verifying the numbers"),
              ("token", " ".join(["w"] * 26)),
              ("event", "Drafting with citations"),
              ("event", "Using a verified cached filing answer")]
    _install(live, FakeAnswerBackend(FINAL, script=script))

    frames = ask(live_client)

    assert only(frames, "status") == [
        {"label": "Reading the filings", "node": "start", "draft": 0},
        {"label": "Drafting with citations", "node": "generate", "draft": 1},
        {"label": "Verifying the numbers", "node": "verify", "draft": 1},
        {"label": "Drafting with citations", "node": "generate", "draft": 2},
        {"label": "Using a verified cached filing answer", "node": "node", "draft": 2},
    ]
    assert only(frames, "progress") == [{"words": 30}, {"words": 26}]


def test_a_keepalive_comment_appears_when_the_pipeline_is_quiet(live, live_client, monkeypatch):
    monkeypatch.setattr(streaming, "KEEPALIVE_SECONDS", 0.02)
    _install(live, FakeAnswerBackend(FINAL, script=[("sleep", 0.15)]))

    frames = ask(live_client)

    assert ("keepalive", None) in frames
    assert frames[-1][0] == "done"


@pytest.mark.anyio
async def test_a_client_disconnect_does_not_stop_the_pipeline(live):
    fake = _install(live, FakeAnswerBackend(FINAL, script=[("event", "Restating the question")]))
    fake.release.clear()
    session_id = "a" * 32
    request = AnswerRequest(question="What was Apple's revenue?", conversation_id=CONVERSATION,
                            context_ticker="AAPL")
    frames = answers.stream(request, session_id=session_id, api_key=None, keepalive=0.05)

    first = await frames.__anext__()
    await frames.aclose()  # the browser tab closed

    assert "Reading the filings" in first
    assert await anyio.to_thread.run_sync(fake.started.wait, 2)
    assert not fake.completed.is_set()
    fake.release.set()
    assert await anyio.to_thread.run_sync(fake.completed.wait, 2)
    await sse.drain_detached()
    # The question was answered and stays counted, exactly as if it had been read.
    assert session.quota.asked(session_id) == 1


# ------------------------------------------------------------------ quota --


def test_an_answer_counts_and_the_counter_is_in_the_done_frame(live, live_client):
    _install(live, FakeAnswerBackend(FINAL))

    (done,) = only(ask(live_client), "done")

    assert (done["charged"], done["questions_asked"], done["question_limit"]) == (True, 1, 40)
    assert session.quota.asked(_session_id(live_client)) == 1


def test_a_refusal_route_gives_the_question_back(live, live_client):
    _install(live, FakeAnswerBackend(OUT_OF_SCOPE))

    (done,) = only(ask(live_client), "done")

    assert done["route"] == "out_of_scope"
    assert (done["charged"], done["questions_asked"]) == (False, 0)
    assert session.quota.asked(_session_id(live_client)) == 0


def test_a_free_retry_is_not_counted(live, live_client):
    _install(live, FakeAnswerBackend(FINAL))
    # The previous answer offered the retry; the server holds the token.
    session.free_retries.grant(_session_id(live_client))

    (done,) = only(ask(live_client, charge=False), "done")

    assert (done["charged"], done["questions_asked"]) == (False, 0)
    assert session.quota.asked(_session_id(live_client)) == 0


def test_the_session_limit_is_one_error_frame_and_no_pipeline_call(live, live_client, monkeypatch):
    monkeypatch.setenv("SESSION_QUESTION_LIMIT", "1")
    fake = _install(live, FakeAnswerBackend(FINAL))

    first = ask(live_client)
    second = ask(live_client)

    assert first[-1][0] == "done" and first[-1][1]["question_limit"] == 1
    assert second == [("error", {
        "route": "quota_exceeded", "error_code": "session_question_limit",
        "message": "Session limit reached (1 questions). Start a new browser session later or "
                   "contact the operator for access."})]
    assert second[0][1]["message"] == chat.session_limit_message(1)
    assert len(fake.calls) == 1


def test_a_pipeline_error_route_is_still_a_done_frame_and_refunded(live, live_client):
    _install(live, FakeAnswerBackend(SERVICE_BUSY))

    frames = ask(live_client, context_ticker="AAPL")
    (done,) = only(frames, "done")

    assert "error" not in events_of(frames)
    assert (done["route"], done["error_code"], done["charged"]) == ("service_busy", "concurrency_limit", False)
    assert done["tickers"] == ["AAPL"]
    assert (done["omitted_sentences"], done["omitted_details"], done["report"]) == (0, [], None)
    assert (done["cache_hit"], done["conversation_continuable"], done["citations_repaired"]) == (False, True, 0)
    assert done["presentation"]["actions"][0]["label"] == "Retry this question"
    AnswerResult.model_validate(done)
    assert session.quota.asked(_session_id(live_client)) == 0


def test_a_raising_pipeline_becomes_a_safe_error_frame(live, live_client):
    _install(live, FakeAnswerBackend(FINAL, script=[("event", "Restating the question")],
                                     error=RuntimeError("boom sk-abcdefghijklmnop")))

    status, text = stream_text(live_client, "/api/answers",
                               {"question": "What was Apple's revenue?", "conversation_id": CONVERSATION})
    frames = parse_frames(text)

    assert status == 200 and "boom" not in text and "sk-abcdefghijklmnop" not in text
    assert frames[-1] == ("error", {
        "route": "service_error", "error_code": "answer_failed",
        "message": "The answer service could not complete this question. Please retry."})
    assert session.quota.asked(_session_id(live_client)) == 0


# ----------------------------------------------------------- rejected key --

VISITOR_KEY = {"X-OpenAI-Key": "sk-proj-visitortest0123456789abcdef"}


def _rejected_key_result(*, user_key: bool) -> dict:
    """What ``fa.pipeline`` returns when OpenAI rejects the key mid-graph."""
    failure = chat.provider_auth_failure(user_key=user_key)
    return {**SERVICE_BUSY, "answer": failure["message"], "route": failure["route"],
            "error_code": failure["error_code"], "latency_ms": 40,
            "next_actions": [{"kind": "retry"}] if user_key else []}


def test_a_rejected_server_key_is_a_done_frame_with_the_operators_words(live, live_client):
    _install(live, FakeAnswerBackend(_rejected_key_result(user_key=False)))

    frames = ask(live_client, context_ticker="AAPL")
    (done,) = only(frames, "done")

    assert "error" not in events_of(frames)
    assert (done["route"], done["error_code"], done["answer"]) == (
        "service_error", "provider_auth",
        "The answer service's model key was rejected; the operator needs to update it.")
    AnswerResult.model_validate(done)


def test_a_rejected_server_key_card_has_no_retry_button(live, live_client):
    _install(live, FakeAnswerBackend(_rejected_key_result(user_key=False)))

    (done,) = only(ask(live_client, context_ticker="AAPL"), "done")

    assert done["presentation"]["actions"] == []


def test_a_rejected_server_key_refunds_and_grants_no_free_retry(live, live_client):
    _install(live, FakeAnswerBackend(_rejected_key_result(user_key=False)))

    ask(live_client, context_ticker="AAPL")
    sid = _session_id(live_client)

    assert (session.quota.asked(sid), session.free_retries.consume(sid)) == (0, False)


def test_a_rejected_visitor_key_is_the_visitors_setup_with_a_retry(live, live_client):
    _install(live, FakeAnswerBackend(_rejected_key_result(user_key=True)))

    (done,) = only(ask(live_client, context_ticker="AAPL", headers=VISITOR_KEY), "done")

    assert (done["route"], done["error_code"], done["answer"]) == (
        "setup_required", "provider_auth", "Your API key was rejected; check it and try again.")
    assert done["presentation"]["badge"]["label"] == "SETUP REQUIRED"
    assert [action["label"] for action in done["presentation"]["actions"]] == ["Retry this question"]


def test_a_raised_server_key_rejection_is_a_provider_auth_error_frame(live, live_client):
    _install(live, FakeAnswerBackend(FINAL, error=rejected_key_error()))

    status, text = stream_text(live_client, "/api/answers",
                               {"question": "What was Apple's revenue?", "conversation_id": CONVERSATION})
    frames = parse_frames(text)

    assert status == 200 and KEY_TAIL not in text
    assert frames[-1] == ("error", {
        "route": "service_error", "error_code": "provider_auth",
        "message": "The answer service's model key was rejected; the operator needs to update it."})
    assert session.quota.asked(_session_id(live_client)) == 0


def test_a_raised_visitor_key_rejection_names_the_visitors_key(live, live_client):
    _install(live, FakeAnswerBackend(FINAL, error=rejected_key_error()))

    frames = ask(live_client, headers=VISITOR_KEY)

    assert frames[-1] == ("error", {
        "route": "setup_required", "error_code": "provider_auth",
        "message": "Your API key was rejected; check it and try again."})


def test_a_raised_key_rejection_is_logged_without_the_key_or_a_traceback(live, live_client, caplog):
    _install(live, FakeAnswerBackend(FINAL, error=rejected_key_error()))

    with caplog.at_level(logging.WARNING, logger="api.services.answers"):
        ask(live_client)

    (record,) = [r for r in caplog.records if "rejected" in r.getMessage()]
    assert "rejected the operator key" in record.getMessage()
    assert record.exc_info is None and KEY_TAIL not in caplog.text


# -------------------------------------------------------------- readiness --


def test_readiness_failure_is_a_409_before_any_stream(live, live_client, monkeypatch):
    monkeypatch.setenv("REQUIRE_USER_KEY", "1")
    fake = _install(live, FakeAnswerBackend(FINAL))
    body = {"question": "What was Apple's revenue?", "conversation_id": CONVERSATION}

    refused = live_client.post("/api/answers", json=body, headers=CSRF)
    accepted = ask(live_client, headers={"X-OpenAI-Key": "sk-visitor-key-000000000000"})

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "api_key_required"
    assert "OpenAI API key" in refused.json()["error"]["message"]
    assert session.quota.asked(_session_id(live_client)) == 1  # only the accepted one counted
    assert accepted[-1][0] == "done" and fake.calls[0]["api_key"] == "sk-visitor-key-000000000000"


def test_every_post_needs_the_csrf_header(live_client):
    response = live_client.post("/api/answers", json={"question": "x", "conversation_id": CONVERSATION})
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "csrf",
                                         "message": "Missing the X-Requested-With: filings-analyst header."}}


@pytest.mark.parametrize("body", [
    {"question": "   ", "conversation_id": CONVERSATION},
    {"question": "x" * 2001, "conversation_id": CONVERSATION},
    {"question": "Revenue?", "conversation_id": "short"},
    {"question": "Revenue?", "conversation_id": "has spaces in it"},
    {"question": "Revenue?", "conversation_id": CONVERSATION, "web_tiers": "everything"},
])
def test_malformed_requests_are_rejected_before_any_work(live, live_client, body):
    fake = _install(live, FakeAnswerBackend(FINAL))
    assert live_client.post("/api/answers", json=body, headers=CSRF).status_code == 422
    assert fake.calls == []


# ------------------------------------------------------------------- demo --


def test_demo_mode_streams_status_answer_done_with_the_synthetic_prefix(demo_client):
    frames = ask(demo_client)
    (done,) = only(frames, "done")

    assert events_of(frames) == ["status", "answer", "done"]
    assert frames[0][1] == {"label": "Reading the filings", "node": "start", "draft": 0}
    assert done["answer"].startswith("Synthetic demo fixture — not company-reported or SEC-sourced.\n\n")
    assert (done["is_synthetic"], done["query_id"], done["can_rate"]) == (True, None, False)
    assert done["presentation"]["badge"] == {"label": "NUMERIC DEMO · SYNTHETIC", "tone": "numeric"}
    assert done["presentation"]["trust_line"] == "Demo answer on synthetic data · not company-reported"
    assert (done["charged"], done["questions_asked"]) == (True, 1)
    AnswerResult.model_validate(done)


def test_demo_questions_are_scoped_to_the_console_symbol(demo_client):
    (done,) = only(ask(demo_client, "What was revenue last quarter?", context_ticker="aapl"), "done")
    assert done["tickers"] == ["AAPL"] and "Apple" in done["answer"]

    (named,) = only(ask(demo_client, "What was Microsoft's revenue last quarter?", context_ticker="AAPL"), "done")
    assert named["tickers"] == ["MSFT"] and "Microsoft" in named["answer"]


def test_demo_refunds_by_route_like_live(demo_client):
    # The demo's advice refusal is the twin of a live out_of_scope refusal:
    # neither answered anything, so neither costs a question.
    (refused,) = only(ask(demo_client, "Should I buy Apple before earnings?"), "done")
    assert refused["route"] == "refusal" and refused["charged"] is False

    (unknown,) = only(ask(demo_client, "What is the weather like?"), "done")
    assert unknown["route"] == "out_of_scope" and unknown["charged"] is False
    assert session.quota.asked(_session_id(demo_client)) == 0

    (answered,) = only(ask(demo_client, "What was Apple's revenue last quarter?"), "done")
    assert answered["charged"] is True
    assert session.quota.asked(_session_id(demo_client)) == 1


# ------------------------------------------------------------------- keys --


def test_the_header_key_reaches_the_pipeline_but_never_the_logs_or_the_stream(live, live_client, caplog):
    raw_key = "sk-proj-visitorsecret0123456789abcdef"
    calls = []

    def answer(question, **kwargs):
        # A stray log line from the pipeline must come out masked.
        logging.getLogger("fa.pipeline").info("answering with key %s", kwargs["api_key"])
        calls.append({"question": question, **kwargs})
        kwargs["on_event"]("Restating the question")
        return dict(FINAL)

    live(SimpleNamespace(answer=answer))
    with caplog.at_level(logging.INFO):
        status, text = stream_text(live_client, "/api/answers",
                                   {"question": "What was Apple's revenue?", "conversation_id": CONVERSATION,
                                    "context_ticker": "aapl", "enrich": None},
                                   headers={"X-OpenAI-Key": raw_key})

    assert status == 200
    assert raw_key not in text
    assert raw_key not in caplog.text and "sk-***" in caplog.text
    (call,) = calls
    assert call["api_key"] == raw_key
    assert call["session_id"] == f"{_session_id(live_client)}:{CONVERSATION}"
    assert (call["context_ticker"], call["web_tiers"], call["enrich"]) == ("AAPL", "all", False)


@pytest.mark.parametrize(("deployment_default", "requested", "expected"), [
    ("1", None, True), ("0", None, False), ("1", False, False), ("0", True, True),
])
def test_web_background_is_always_an_explicit_choice(live, live_client, monkeypatch,
                                                     deployment_default, requested, expected):
    monkeypatch.setenv("WEB_ENRICH", deployment_default)
    fake = _install(live, FakeAnswerBackend(FINAL))

    ask(live_client, enrich=requested, web_tiers="press")

    assert fake.calls[0]["enrich"] is expected
    assert fake.calls[0]["web_tiers"] == "press"


# -------------------------------------------------------------- normalize --


def test_normalize_result_fills_what_an_error_result_lacks():
    normalized = answers.normalize_result(
        SERVICE_BUSY, context_ticker="HOOD", is_synthetic=False, charged=False,
        questions_asked=3, question_limit=40)

    assert normalized["tickers"] == ["HOOD"]
    assert normalized["usage"] == {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    assert "selected_accessions" not in normalized
    assert (normalized["charged"], normalized["questions_asked"], normalized["question_limit"]) == (False, 3, 40)
    assert normalized["presentation"]["badge"]["label"] == "SERVICE BUSY"


def test_normalize_result_survives_junk_and_an_unknown_shape():
    normalized = answers.normalize_result(
        {"citations": ["not a dict", {"n": 1, "url": "http://insecure.sec.gov/x"}],
         "enrichment": "nope", "usage": "nope", "tickers": "AAPL"},
        context_ticker=None, is_synthetic=False, charged=True, questions_asked=1, question_limit=40)

    assert normalized["citations"] == [{"n": 1, "url": None, "source_url": None}]
    assert normalized["enrichment"] is None and normalized["tickers"] == []
    AnswerResult.model_validate(normalized)
