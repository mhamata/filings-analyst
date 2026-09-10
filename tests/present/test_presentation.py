"""presentation.build: the words for one answer, for every result shape the
stream carries (demo, partial, final, error, report)."""
from fa import demo_data
from fa.present.presentation import build

CONTRACT_KEYS = {
    "trust_line", "badge", "route_tone", "tier_chip", "ticker_chips", "withheld_summary",
    "withheld_items", "withheld_note_intro", "withheld_none", "sources_title", "sources_count",
    "sources_hide_facts", "citations", "actions", "actions_note", "web", "rating", "report",
}
DEMO_PREFIX = "Synthetic demo fixture — not company-reported or SEC-sourced.\n\n"
SEC_DOC = "https://www.sec.gov/Archives/edgar/data/320193/x/aapl.htm"
REPORT = {
    "company": "Apple Inc.", "ticker": "AAPL", "statements": ["income"], "latest_label": "Q3 2026",
    "headline": [{"key": "revenue", "label": "Revenue",
                  "latest": {"value": 109417e6, "unit": "USD", "period_label": "Q3 2026", "evidence_id": "F8"},
                  "prior": {"value": 94036e6, "unit": "USD", "period_label": "Q3 2025", "evidence_id": "F5"},
                  "change": {"value": 0.16356, "unit": "ratio"}}],
    "series": {"income": {"periods": ["Q2 2026", "Q3 2026"], "lines": [
        {"key": "revenue", "label": "Revenue", "unit": "USD", "values": [111184e6, 109417e6]}]}},
    "notes": ["Fourth-quarter figures are derived as the fiscal year minus the first three quarters."],
    "sources": [{"evidence_id": "F5", "accession": "0000320193-25-000073"},
                {"evidence_id": "F8", "accession": "0000320193-26-000020"}],
}


def _demo(question: str) -> dict:
    result = dict(demo_data.answer(question))
    result["answer"] = DEMO_PREFIX + result["answer"]
    result["is_synthetic"] = True
    result["tickers"] = demo_data.find_tickers(question)
    return result


def test_a_demo_numeric_answer_is_labelled_synthetic_everywhere():
    presentation = build(_demo("What was Apple's revenue last quarter?"))
    assert presentation["trust_line"] == "Demo answer on synthetic data · not company-reported"
    assert presentation["badge"] == {"label": "NUMERIC DEMO · SYNTHETIC", "tone": "numeric"}
    assert presentation["route_tone"] == "numeric"
    assert presentation["sources_title"] == "Illustrative demo fixtures"
    assert presentation["sources_count"] == "1 passage"
    (card,) = presentation["citations"]
    assert card["n"] == "1" and card["kind"] == "passage"
    assert card["heading"] == "Apple Inc. (AAPL) · SYNTHETIC FIXTURE"
    assert card["meta"] == "Illustrative fixture · not SEC-sourced"
    assert card["link_label"] == "Browse real SEC filings (separate from this demo fixture)"
    assert card["url"].startswith("https://www.sec.gov/cgi-bin/browse-edgar")
    assert presentation["tier_chip"] is None
    assert presentation["ticker_chips"] == ["AAPL"]
    assert presentation["rating"]["enabled"] is False
    assert presentation["web"] is None and presentation["report"] is None


def test_a_demo_narrative_answer_lists_three_fixture_cards():
    presentation = build(_demo("What are the main risk factors Tesla lists in its latest 10-K?"))
    assert presentation["badge"]["label"] == "NARRATIVE DEMO · SYNTHETIC"
    assert [card["n"] for card in presentation["citations"]] == ["1", "2", "3"]
    assert presentation["sources_count"] == "3 passages"
    assert all(card["heading"] == "Tesla, Inc. (TSLA) · SYNTHETIC FIXTURE" for card in presentation["citations"])
    assert all(card["synthetic_note"] for card in presentation["citations"])


def test_a_demo_report_keeps_its_cards_and_titles():
    result = _demo("Analyze Apple's income statement and create an analyst report")
    presentation = build(result)
    assert presentation["badge"] == {"label": "STATEMENT ANALYSIS", "tone": "analysis"}
    assert presentation["sources_hide_facts"] is False
    # The full sample books replaced the seven incomplete placeholder cards.
    assert {card["n"] for card in presentation["citations"]} == {str(citation["n"]) for citation in result["citations"]}
    report = presentation["report"]
    assert report["headline_title"] == "Headline · Q2 2026 vs Q2 2025"
    assert list(report["chart_titles"]) == ["income", "margins"]
    assert report["chart_titles"]["income"] == "Income statement (US$ billions)"
    assert report["facts_summary"] is None
    assert report["show_notes"] is False


def test_a_demo_refusal_declines_in_words():
    presentation = build(_demo("Should I buy Apple before earnings?"))
    assert presentation["trust_line"] == "Demo answer on synthetic data · not company-reported"
    assert presentation["badge"] == {"label": "DECLINED · NOT ADVICE", "tone": "refusal"}
    assert presentation["citations"] == [] and presentation["sources_count"] is None
    assert presentation["actions"] == []


def test_an_error_result_offers_a_retry():
    presentation = build({
        "answer": "The answer service is handling its maximum number of questions. Retry shortly.",
        "route": "service_busy", "tier": None, "citations": [], "suggestions": [], "enrichment": None,
        "latency_ms": 0, "query_id": None, "can_rate": False, "source_state": "unavailable",
        "verification_failed": False, "evidence_unavailable": False, "outside_corpus_transcript": False,
        "error_code": "concurrency_limit",
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "models": {}},
        "next_actions": [{"kind": "retry"}],
    })
    assert presentation["trust_line"] == "The service is busy; try again shortly"
    assert presentation["badge"] == {"label": "SERVICE BUSY", "tone": "refusal"}
    assert presentation["actions"] == [{"kind": "retry", "label": "Retry this question", "caption": None,
                                        "charge": False}]
    assert presentation["actions_note"] is None
    assert presentation["rating"]["enabled"] is False
    assert presentation["web"] is None and presentation["ticker_chips"] == []


def test_a_partial_result_renders_without_query_id_or_enrichment():
    partial = {"answer": "Revenue was $94.0 billion. [F1]", "route": "numeric", "tier": 1,
               "citations": [{"n": "F1", "company": "Apple Inc.", "ticker": "AAPL", "form": "10-Q",
                              "accession": "0000320193-26-000020", "url": SEC_DOC, "snippet": "revenue = 94,036,000,000 USD"}],
               "suggestions": ["How has it trended?"], "enrichment": None, "tickers": ["AAPL"],
               "can_rate": True, "error_code": None, "next_actions": [], "report": None}
    presentation = build(partial)
    assert presentation["trust_line"] == "From Apple Inc.'s reported figures · 1 filing fact verified"
    assert presentation["rating"]["enabled"] is False
    assert presentation["web"] is None
    assert [card["n"] for card in presentation["citations"]] == ["F1"]
    assert presentation["citations"][0]["link_label"] == "Open filing"


def test_a_real_report_hides_fact_cells_from_the_cards():
    presentation = build({
        "answer": "Headline:\nRevenue for Q3 2026 was $109.4 billion. [F8] Gross margin was 50.1%. [D171]",
        "route": "analysis", "tickers": ["AAPL"], "can_rate": True, "query_id": 7, "report": REPORT,
        "citations": [{"n": "F8", "company": "Apple Inc.", "url": SEC_DOC, "snippet": "revenue"},
                      {"n": "D171", "company": "Apple Inc.", "url": SEC_DOC, "snippet": "margin"}],
    })
    assert presentation["trust_line"] == "Statement analysis of Apple Inc. · 2 facts from 2 filings, every figure checked"
    assert presentation["sources_hide_facts"] is True
    assert [card["n"] for card in presentation["citations"]] == ["D171"]
    assert presentation["sources_count"] == "1 calculation"
    assert presentation["report"]["facts_summary"] == "Facts used · 2 statement cells from 2 filings"
    assert presentation["report"]["headline_title"] == "Headline · Q3 2026 vs Q3 2025"
    assert presentation["report"]["show_notes"] is True
    assert presentation["rating"]["enabled"] is True


def test_a_failed_report_falls_back_to_the_plain_card():
    presentation = build({"answer": "No report was returned.", "route": "analysis",
                          "verification_failed": True, "error_code": "verification_failed",
                          "report": REPORT, "can_rate": False,
                          "citations": [{"n": "F8", "company": "Apple Inc.", "snippet": "revenue"}]})
    assert presentation["report"] is None
    assert presentation["trust_line"] == "Could not verify an answer against the filing"
    assert presentation["badge"] == {"label": "VERIFICATION FAILED", "tone": "refusal"}
    assert presentation["sources_hide_facts"] is False
    assert [card["n"] for card in presentation["citations"]] == ["F8"]


def test_ticker_chips_are_upper_cased_distinct_and_capped_at_four():
    chips = build({"tickers": ["tsla", "TSLA", " aapl", "msft", "nvda", "amzn", ""]})["ticker_chips"]
    assert chips == ["TSLA", "AAPL", "MSFT", "NVDA"]
    assert build({"tickers": "AAPL"})["ticker_chips"] == []


def test_a_tier_two_answer_wears_the_press_release_chip():
    assert build({"route": "recent", "tier": 2})["tier_chip"] == "press release · pre-XBRL"
    assert build({"route": "recent", "tier": 2, "is_synthetic": True})["tier_chip"] is None
    assert build({"route": "numeric", "tier": 1})["tier_chip"] is None


def test_the_withheld_note_carries_its_words():
    presentation = build({"omitted_sentences": 2, "citations_repaired": 1, "omitted_details": [
        {"sentence": "Virtu handled 60% of the flow.",
         "reasons": ["60% is not present in its cited filing block (closest evidence: period)"]}]})
    assert presentation["withheld_summary"] == "2 sentences withheld · 1 citation corrected"
    assert presentation["withheld_title"] == "2 sentences withheld · 1 citation corrected · why"
    assert presentation["withheld_items"] == [{
        "sentence": "Virtu handled 60% of the flow.",
        "reason": "a figure could not be matched to the cited passage"}]
    assert presentation["withheld_note_intro"].startswith("Sentences whose figures, names, or quotes")
    assert presentation["withheld_none"] == "Every sentence shown was verified against its cited passage."
    assert build({})["withheld_summary"] is None and build({})["withheld_title"] is None


def test_the_web_block_carries_the_card_and_the_rating_gate():
    enrichment = {"text": "- Press report: Reuters reported the crash. [W1]",
                  "sources": [{"n": 1, "url": "https://www.reuters.com/x", "domain": "reuters.com", "tier": "press"}],
                  "tiers": ["press"], "followups": []}
    final = build({"route": "narrative", "query_id": 42, "can_rate": True, "enrichment": enrichment})
    assert final["web"]["label"] == "Background from the web · not from filings"
    assert final["web"]["can_rate"] is True
    assert final["web"]["units"][0]["label"] == "Press report"
    assert final["web"]["sources"][0]["label"] == "[W1] reuters.com"
    provisional = build({"route": "narrative", "enrichment": {**enrichment, "streaming": True}})
    assert provisional["web"]["label"].endswith(" · still searching")
    assert provisional["web"]["can_rate"] is False
    paused = build({"enrichment": {"text": "", "sources": [], "empty": True, "reason": "operator_budget"}})
    assert paused["web"]["empty_note"].startswith("Web background is paused")


def test_actions_and_their_note_follow_the_outcome():
    presentation = build({
        "route": "narrative", "verification_failed": True, "error_code": "verification_failed",
        "next_actions": [{"kind": "retry"}, {"kind": "ask_instead", "question": "What was revenue?"},
                         {"kind": "ingest", "ticker": "hood"}],
    }, can_ingest=True)
    assert [action["label"] for action in presentation["actions"]] == [
        "Retry this question", "What was revenue?", "Ingest HOOD now"]
    assert presentation["actions_note"].startswith("If you meant one of these")
    without_ingest = build({"next_actions": [{"kind": "ingest", "ticker": "HOOD"}]})
    assert without_ingest["actions"] == []


def test_rating_reasons_carry_codes_and_labels():
    rating = build({"route": "narrative", "query_id": 9})["rating"]
    assert rating["reasons"] == [
        {"code": "incorrect", "label": "Incorrect answer"},
        {"code": "missing_or_wrong_source", "label": "Missing or wrong source"},
        {"code": "incomplete", "label": "Incomplete answer"},
        {"code": "unclear", "label": "Hard to understand"},
        {"code": "outdated", "label": "Outdated information"},
        {"code": "other", "label": "Something else"},
    ]
    assert rating["comment_max"] == 1000
    assert rating["enabled"] is True
    assert rating["helpful"] == "Helpful" and rating["not_helpful"] == "Not helpful"
    assert rating["error"] == "Feedback could not be saved. Please retry."
    assert rating["reason_label"] == "What went wrong?" and rating["reason_placeholder"] == "Choose a reason"
    assert rating["comment_label"] == "Anything else? (optional)"
    assert rating["comment_placeholder"] == "Tell us what would have made the answer more useful."
    assert rating["submit"] == "Send feedback"
    assert rating["reason_required"] == "Choose a reason before sending feedback."
    assert build({"route": "service_error", "query_id": 9})["rating"]["enabled"] is False
    assert build({"route": "narrative", "query_id": 9, "can_rate": False})["rating"]["enabled"] is False


def test_the_directory_gives_nameless_citations_their_ticker():
    presentation = build({"citations": [{"n": 1, "company": "Apple Inc.", "form": "10-K"}]},
                         directory={"apple inc.": "AAPL"})
    assert presentation["citations"][0]["heading"] == "Apple Inc. (AAPL) · 10-K"


def test_build_never_raises_on_sparse_or_odd_input():
    for odd in ({}, None, {"citations": None, "next_actions": "x", "tickers": "AAPL", "report": "no",
                           "omitted_details": [None, "x"], "enrichment": "x", "omitted_sentences": "many",
                           "route": None, "tier": "2"}):
        presentation = build(odd)
        assert set(presentation) >= CONTRACT_KEYS
    assert build({})["trust_line"] == "From the filings's filings"
    assert build({})["badge"] == {"label": "NARRATIVE · RETRIEVAL", "tone": "narrative"}


def test_the_presentation_has_every_contract_key():
    presentation = build(_demo("What was Apple's revenue last quarter?"))
    assert CONTRACT_KEYS <= set(presentation)
    assert set(presentation["badge"]) == {"label", "tone"}
    assert set(presentation["citations"][0]) >= {
        "n", "kind", "company", "ticker", "form", "filed", "period", "section", "accession", "heading",
        "same_as", "meta", "details", "fact_line", "show_passage", "url", "is_deep_link", "link_label"}
