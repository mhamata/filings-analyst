"""The grounded answer is delivered before the web background, and source
cards show the exact passage they cite."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from urllib.parse import unquote

from langgraph.graph import END

from fa import graph, pipeline
from ui import components, data, safety


# ------------------------------------------------------------- graph wiring --

def test_verified_answers_route_to_finish_before_the_web_search():
    assert graph._route_after_verify({"feedback": ""}) == "finish"
    assert graph._route_after_verify({"feedback": "fix the period"}) == "generate"


def test_graph_assembles_citations_before_enrichment_runs():
    compiled = graph.build_graph()
    edges = {(edge.source, edge.target) for edge in compiled.get_graph().edges}
    assert ("finish", "enrich") in edges
    assert ("enrich", END) in edges
    assert ("enrich", "finish") not in edges


# -------------------------------------------------------- pipeline handover --

class _AnswerThenBackgroundGraph:
    def stream(self, state, config, stream_mode):
        yield "updates", {"finish": {
            "answer": "Revenue was $94.0 billion. [F1]", "route": "numeric",
            "citations": [{"n": "F1"}], "suggestions": ["How has it trended?"]}}
        yield "updates", {"enrich": {
            "enrichment": {"text": "Background. [W1]", "sources": []}}}


class _FinishOnlyGraph:
    def stream(self, state, config, stream_mode):
        yield "updates", {"finish": {
            "answer": "grounded", "route": "narrative", "citations": []}}


def _allow_offline(monkeypatch, fake_graph) -> None:
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(pipeline, "_get_graph", lambda: fake_graph)
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True))
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: None)


def test_the_grounded_answer_is_handed_over_before_the_background(monkeypatch):
    _allow_offline(monkeypatch, _AnswerThenBackgroundGraph())
    timeline = []

    result = pipeline.answer(
        "Revenue?", session_id="early",
        on_event=lambda label: timeline.append(("event", label)),
        on_answer=lambda partial: timeline.append(("answer", partial)),
    )

    kinds = [kind for kind, _ in timeline]
    handover = kinds.index("answer")
    web_event = timeline.index(("event", "Searching the web for background"))
    assert handover < web_event
    partial = timeline[handover][1]
    assert partial["answer"] == "Revenue was $94.0 billion. [F1]"
    assert partial["citations"] == [{"n": "F1"}]
    assert partial["suggestions"] == ["How has it trended?"]
    assert partial["enrichment"] is None
    assert result["enrichment"]["text"] == "Background. [W1]"
    assert result["answer"] == partial["answer"]


def test_a_failing_answer_callback_never_breaks_the_answer(monkeypatch):
    _allow_offline(monkeypatch, _FinishOnlyGraph())

    def explode(_partial):
        raise RuntimeError("ui hiccup")

    result = pipeline.answer("Risks?", session_id="robust", on_answer=explode)

    assert result["answer"] == "grounded"


def test_operator_budget_pause_is_visible_in_the_result(monkeypatch):
    _allow_offline(monkeypatch, _FinishOnlyGraph())
    monkeypatch.setattr(pipeline, "_operator_key_is_in_use", lambda _key: True)
    monkeypatch.setattr(
        pipeline, "settings",
        replace(pipeline.settings, operator_daily_spend_limit_usd=5.0))

    result = pipeline.answer("Risks?", session_id="operator", enrich=True)

    assert result["enrichment"] == {
        "text": "", "sources": [], "empty": True, "reason": "operator_budget"}


# ------------------------------------------------------------ deep linking --

def test_passage_fragment_uses_the_first_prose_sentence_and_skips_tables():
    text = ("Revenue | 94,036 | 85,777\n"
            "Net sales increased 8% to $94.9 billion, driven by Services & iPhone. "
            "A second sentence follows here.")

    fragment = graph._passage_fragment(text)

    assert fragment.startswith("#:~:text=")
    encoded = fragment[len("#:~:text="):]
    assert unquote(encoded) == (
        "Net sales increased 8% to $94.9 billion, driven by Services & iPhone.")
    assert "," not in encoded and "&" not in encoded


def test_passage_fragment_is_empty_without_prose():
    assert graph._passage_fragment("Revenue | 94,036 | 85,777") == ""
    assert graph._passage_fragment("Short.") == ""
    assert graph._passage_fragment("") == ""


def test_long_sentences_are_cut_on_a_word_boundary():
    text = "word " * 60 + "end."

    fragment = unquote(graph._passage_fragment(text)[len("#:~:text="):])

    assert len(fragment) <= 160
    assert not fragment.endswith("wor")
    assert fragment.endswith("word")


def test_narrative_citations_deep_link_into_the_document():
    block = {
        "n": 1, "header": "Apple Inc. | 10-Q (period ended 2026-06-27) | Item 2",
        "text": ("Net sales increased 8% compared to the same quarter a year ago. "
                 "Services set a record."),
        "url": ("https://www.sec.gov/Archives/edgar/data/320193/"
                "000032019326000020/aapl-20260627.htm"),
        "chunk_ids": [1],
    }

    citation = graph._narrative_citation(block)

    assert citation["url"].startswith(block["url"] + "#:~:text=")
    assert citation["source_url"] == citation["url"]
    assert safety.is_https_deep_link(citation["url"], expected_hosts=safety.SEC_HOSTS)


def test_filing_index_links_get_no_text_fragment():
    block = {
        "n": 1, "header": "Apple Inc. | 10-Q", "text": "Net sales increased 8% compared to last year's quarter.",
        "url": ("https://www.sec.gov/Archives/edgar/data/320193/"
                "000032019326000020/0000320193-26-000020-index.htm"),
        "chunk_ids": [1],
    }

    assert graph._narrative_citation(block)["url"] == block["url"]


# -------------------------------------------------------------- source cards --

def test_source_card_shows_the_full_passage_behind_the_snippet():
    passage = " ".join(
        f"Sentence {index} explains net sales in detail." for index in range(12))
    rendered = components._source_card({
        "n": 1, "company": "Apple Inc.", "ticker": "AAPL", "form": "10-Q",
        "filed_date": "2026-07-31", "period_end": "2026-06-27",
        "snippet": passage[:180] + "...",
        "url": ("https://www.sec.gov/Archives/edgar/data/320193/x/aapl.htm"
                "#:~:text=Sentence%200"),
        "evidence_span": {"kind": "filing_text", "text": passage, "chunk_ids": [1]},
    }, anchor_prefix="answer-0-source")

    assert '<details class="cite-passage">' in rendered
    assert "Sentence 11 explains net sales" in rendered
    assert "Open cited passage" in rendered


def test_source_card_skips_the_passage_when_the_snippet_already_shows_it():
    rendered = components._source_card({
        "n": 1, "company": "Apple Inc.", "ticker": "AAPL", "form": "10-Q",
        "snippet": "Short passage.",
        "url": "https://www.sec.gov/Archives/edgar/data/320193/x/aapl.htm",
        "evidence_span": {"kind": "filing_text", "text": "Short passage.", "chunk_ids": [1]},
    }, anchor_prefix="answer-0-source")

    assert "cite-passage" not in rendered
    assert "Open filing" in rendered


def test_source_card_puts_a_human_line_on_structured_facts():
    rendered = components._source_card({
        "n": "F1", "company": "Apple Inc.", "ticker": "AAPL", "form": "10-Q",
        "metric": "revenue", "value": 94036000000, "unit": "USD",
        "period_end": "2026-06-27",
        "snippet": "revenue = 94,036,000,000 USD (period ended 2026-06-27; accession x)",
        "url": "https://www.sec.gov/Archives/edgar/data/320193/x/aapl.htm",
        "evidence_span": {"kind": "structured_fact", "concept": "Revenues"},
    }, anchor_prefix="answer-0-source")

    assert "Revenue for the period ended 2026-06-27" in rendered
    assert "$94.0 billion" in rendered
    assert "cite-passage" not in rendered


def test_fact_line_keeps_the_sign_of_a_loss():
    rendered = components._fact_line({
        "metric": "net_income", "value": -1200000000, "unit": "USD",
        "period_end": "2025-12-31",
        "evidence_span": {"kind": "structured_fact"},
    })

    assert "-$1.2 billion" in rendered
    assert "Net income for the period ended 2025-12-31" in rendered


# ------------------------------------------------------------- UI plumbing --

def test_live_answer_forwards_the_early_answer_callback(monkeypatch):
    captured = {}

    def fake_answer(question, **kwargs):
        captured.update(kwargs)
        return {"answer": "ok"}

    monkeypatch.setattr(data, "runtime_status", lambda: data.RuntimeStatus(
        data.AppMode.LIVE, data.AppMode.LIVE, data.Availability.HEALTHY,
        "LIVE · XBRL", "ready", False))
    monkeypatch.setattr(data, "query_readiness",
                        lambda _key: data.QueryReadiness(True, "ready", "ready"))
    monkeypatch.setattr(data, "_backend", SimpleNamespace(answer=fake_answer))

    def early(_partial):
        return None

    data.answer("What were the risks?", context_ticker="MSFT", on_answer=early)

    assert captured["on_answer"] is early


def test_web_background_is_skipped_when_there_is_no_grounded_answer(monkeypatch):
    calls = []
    import fa.web_enrich
    monkeypatch.setattr(fa.web_enrich, "enrich",
                        lambda *args, **kwargs: calls.append(1) or {"text": "x", "sources": []})
    token = graph.ENRICH_ENABLED.set(True)
    try:
        for flag in ("evidence_unavailable", "verification_failed", "outside_corpus_transcript"):
            result = graph.enrich_node({
                "analysis": {"route": "narrative", "tickers": ["HOOD"]},
                "answer": "The newest requested HOOD 10-K is pending, so its passages are not available yet.",
                "standalone_question": "What are HOOD's risk factors?",
                flag: True,
            })
            assert result == {}
    finally:
        graph.ENRICH_ENABLED.reset(token)
    assert calls == []
