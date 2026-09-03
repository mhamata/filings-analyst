"""Every refusal or failure carries a way forward, and nothing the user did
not get an answer for costs a question."""
from __future__ import annotations

from contextlib import nullcontext

from fa import graph, pipeline
from ui import chat_state, components, data
from ui.data import QueryReadiness

INGESTED = {"AAPL": 320193, "MSFT": 789019, "TSLA": 1318605}


def _refuse(analysis: dict, question: str = "what about it?", context: str | None = None):
    return graph.refuse({"standalone_question": question, "analysis": analysis,
                         "context_ticker": context})


def test_console_redirect_offers_to_switch_the_console(monkeypatch):
    monkeypatch.setattr(graph, "_ingested_tickers", lambda: INGESTED)

    result = _refuse({"route": "out_of_scope", "console_ticker": "TSLA",
                      "console_redirect": ["NVDA"], "tickers": []},
                     "What are NVDA's risks?")

    assert result["next_actions"] == [{"kind": "switch_ticker", "ticker": "NVDA"}]
    assert result["suggestions_override"] == []


def test_a_company_that_is_not_ingested_offers_ingestion_and_indexed_examples(monkeypatch):
    monkeypatch.setattr(graph, "_ingested_tickers", lambda: INGESTED)

    result = _refuse({"route": "out_of_scope", "not_ingested_ticker": "NVDA", "tickers": []},
                     "What was revenue?", context="NVDA")

    assert result["next_actions"][0] == {"kind": "ingest", "ticker": "NVDA"}
    assert {"kind": "switch_ticker", "ticker": "AAPL"} in result["next_actions"]
    assert result["suggestions_override"] == [
        "What was AAPL's revenue in the most recent quarter?",
        "What was MSFT's revenue in the most recent quarter?",
        "What was TSLA's revenue in the most recent quarter?",
    ]


def test_a_transcript_refusal_points_at_the_filed_earnings_release(monkeypatch):
    monkeypatch.setattr(graph, "_ingested_tickers", lambda: INGESTED)

    result = _refuse({"route": "narrative", "tickers": ["AAPL"],
                      "outside_corpus_transcript": True},
                     "What did analysts ask on Apple's earnings call?")

    assert result["outside_corpus_transcript"] is True
    assert result["next_actions"] == [{
        "kind": "ask_instead",
        "question": "What did AAPL's latest earnings press release say?"}]
    assert result["suggestions_override"][0] == "What did AAPL's latest earnings press release say?"


def test_an_advice_refusal_suggests_what_the_filings_do_answer(monkeypatch):
    monkeypatch.setattr(graph, "_ingested_tickers", lambda: INGESTED)

    result = _refuse({"route": "out_of_scope", "tickers": ["TSLA"]},
                     "Should I buy TSLA before earnings?")

    assert result["next_actions"] == []
    assert any("risk factor" in chip for chip in result["suggestions_override"])
    assert all("TSLA" in chip for chip in result["suggestions_override"])


def test_finish_prefers_refusal_specific_suggestions():
    result = graph.finish({
        "answer": "Refused.", "blocks": [], "facts_payload": None,
        "analysis": {"route": "out_of_scope", "tickers": []},
        "standalone_question": "buy?",
        "suggestions_override": ["What was AAPL's revenue in the most recent quarter?"],
    })

    assert result["suggestions"] == ["What was AAPL's revenue in the most recent quarter?"]


# -------------------------------------------------------------------- pipeline

def test_busy_and_failed_services_offer_a_retry():
    actions = pipeline._error_result("busy", "service_busy", "concurrency_limit")["next_actions"]
    assert actions[0] == {"kind": "retry"} and all(a["kind"] == "ask_instead" for a in actions[1:])
    assert pipeline._error_result("bad", "invalid_request", "question_too_long")["next_actions"] == []


def test_derived_next_actions_for_verification_and_pending_filings():
    actions = pipeline._next_actions({}, "verification_failed")
    assert actions[0] == {"kind": "retry"} and all(a["kind"] == "ask_instead" for a in actions[1:])
    actions = pipeline._next_actions(
        {"latest_filing_status": {"accession": "0000320193-26-000030", "status": "pending"}},
        "evidence_unavailable",
    )
    assert actions[0] == {"kind": "pending_filing", "accession": "0000320193-26-000030", "status": "pending"}
    assert all(a["kind"] == "ask_instead" for a in actions[1:])
    assert pipeline._next_actions({"next_actions": [{"kind": "ingest", "ticker": "NVDA"}]},
                                  None) == [{"kind": "ingest", "ticker": "NVDA"}]


class _RefusalGraph:
    def stream(self, state, config, stream_mode):
        yield "updates", {"finish": {
            "answer": "Switch the console.", "route": "out_of_scope", "citations": [],
            "next_actions": [{"kind": "switch_ticker", "ticker": "NVDA"}]}}


def test_a_refusal_refunds_the_session_question(monkeypatch):
    refunds = []
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(pipeline, "_get_graph", lambda: _RefusalGraph())
    monkeypatch.setattr(pipeline, "_reserve_question",
                        lambda *args, **kwargs: pipeline._Reservation(True))
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_refund_question", lambda identity: refunds.append(identity))

    result = pipeline.answer("What are NVDA's risks?", session_id="refund", context_ticker="TSLA")

    assert result["route"] == "out_of_scope"
    assert result["next_actions"] == [{"kind": "switch_ticker", "ticker": "NVDA"}]
    assert len(refunds) == 1


# ------------------------------------------------------------------ chat state

def test_a_question_typed_before_setup_is_held_not_dropped():
    state = {"messages": [], "questions_asked": 0}

    queued = chat_state.queue_question(
        state, "What was revenue?", QueryReadiness(False, "api_key_required", "Add a key."), 40)

    assert queued is False
    assert state["held_question"] == "What was revenue?"
    assert chat_state.queue_question(
        state, "What was revenue?", QueryReadiness(True, "ready", "Ready."), 40) is True
    assert "held_question" not in state


def test_an_uncharged_requeue_does_not_count_or_hit_the_limit():
    state = {"messages": [], "questions_asked": 40}

    queued = chat_state.queue_question(
        state, "again", QueryReadiness(True, "ready", "Ready."), 40, charge=False)

    assert queued is True
    assert state["questions_asked"] == 40
    assert state.get("rate_limited") is None


def test_refunds_apply_to_non_answers_and_never_go_negative():
    state = {"questions_asked": 0}
    chat_state.refund_question(state)
    assert state["questions_asked"] == 0
    state["questions_asked"] = 2
    chat_state.refund_question(state)
    assert state["questions_asked"] == 1
    assert chat_state.should_refund({"route": "out_of_scope"})
    assert chat_state.should_refund({"route": "service_busy"})
    assert not chat_state.should_refund({"route": "numeric"})


# ------------------------------------------------------------------------ data

def test_examples_and_placeholder_follow_the_indexed_set(monkeypatch):
    monkeypatch.setattr(data, "is_indexed", lambda ticker: ticker in {"AAPL", "MSFT", "TSLA"})
    monkeypatch.setattr(data, "ingested_tickers", lambda: {"AAPL", "MSFT", "TSLA"})
    monkeypatch.setattr(data, "can_ingest", lambda: True)
    monkeypatch.setattr(data, "company_name", lambda ticker: {
        "AAPL": "Apple Inc.", "MSFT": "Microsoft Corp", "TSLA": "Tesla, Inc.",
        "NVDA": "NVIDIA Corp"}.get(ticker, ticker))

    questions = data.example_questions("NVDA")

    assert questions[0] == "What was Apple's revenue in the most recent quarter?"
    assert not any("NVDA" in question or "NVIDIA" in question for question in questions[:-1])
    assert data.placeholder_text("NVDA") == "NVDA is not indexed yet. Ask about AAPL, MSFT, TSLA, or ingest NVDA above"
    assert data.example_note("NVDA").startswith("NVDA is not indexed yet")
    assert data.example_note("AAPL") is None
    assert data.placeholder_text("AAPL") == "Ask about AAPL's revenue, risks, or SEC filings"
    assert "NVIDIA" in data.example_questions("AAPL")[0] or "Apple" in data.example_questions("AAPL")[0]


# ------------------------------------------------------------------ components

def test_next_action_row_renders_one_button_per_recovery(monkeypatch):
    labels = []
    monkeypatch.setattr(components.st, "container", lambda **_kwargs: nullcontext())
    monkeypatch.setattr(components.st, "button", lambda label, **_kwargs: labels.append(label) or False)
    monkeypatch.setattr(components.st, "caption", lambda text: labels.append(f"caption:{text}"))
    monkeypatch.setattr(components.st, "session_state", {"messages": [
        {"role": "user", "content": "What are NVDA's risks?"}, {"role": "assistant"}]})
    monkeypatch.setattr(components.data, "can_ingest", lambda: True)

    components.next_action_row({"next_actions": [
        {"kind": "switch_ticker", "ticker": "NVDA"},
        {"kind": "retry"},
        {"kind": "ask_instead", "question": "What did AAPL's latest earnings press release say?"},
        {"kind": "ingest", "ticker": "NVDA"},
    ]}, index=1)

    assert labels == [
        "Switch to NVDA and ask again",
        "Retry this question",
        "What did AAPL's latest earnings press release say?",
        "Ingest NVDA now",
    ]


def test_next_action_row_is_silent_without_actions(monkeypatch):
    monkeypatch.setattr(components.st, "button", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no buttons")))

    components.next_action_row({"next_actions": []}, index=1)
    components.next_action_row({}, index=1)
