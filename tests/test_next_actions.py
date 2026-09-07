"""Every refusal or failure carries a way forward, and nothing the user did
not get an answer for costs a question."""
from __future__ import annotations

from fa import graph, pipeline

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
