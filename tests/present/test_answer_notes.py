"""The words on the answer card are the client's view of verification."""
from fa.present import answer_notes

REPORT = {
    "company": "Apple Inc.", "ticker": "AAPL",
    "frame": {"key": "income_statement"},
    "sources": [
        {"evidence_id": "F5", "accession": "0000320193-25-000073"},
        {"evidence_id": "F8", "accession": "0000320193-26-000020"},
    ],
}


def test_trust_line_names_the_company_and_the_evidence_count():
    result = {"route": "narrative", "citations": [{"n": 1, "company": "Robinhood Markets, Inc."},
                                                  {"n": 2, "company": "Robinhood Markets, Inc."}]}
    assert answer_notes.trust_line(result) == "From Robinhood Markets, Inc.'s filings · 2 passages verified"
    numeric = {"route": "numeric", "citations": [{"n": "F1", "company": "Apple Inc."}]}
    assert answer_notes.trust_line(numeric) == "From Apple Inc.'s reported figures · 1 filing fact verified"
    assert answer_notes.trust_line({"route": "out_of_scope"}) == "Outside the indexed companies"
    assert answer_notes.trust_line({"route": "narrative", "evidence_unavailable": True}).startswith("The indexed filings")
    assert answer_notes.trust_line({"route": "narrative", "is_synthetic": True}).startswith("Demo answer")


def test_trust_line_names_the_latest_filing_and_the_companies_compared():
    recent = {"route": "recent", "citations": [{"n": 1, "company": "NVIDIA Corporation"}]}
    assert answer_notes.trust_line(recent) == "From NVIDIA Corporation's latest filing · 1 passage verified"
    comparison = {"route": "comparison", "citations": [{"n": 1, "company": "Microsoft Corporation"},
                                                       {"n": 2, "company": "Alphabet Inc."}]}
    assert answer_notes.trust_line(comparison) == "Compared across filings · 2 facts verified"
    bare = {"route": "narrative", "tickers": ["hood"]}
    assert answer_notes.trust_line(bare) == "From HOOD's filings"
    assert answer_notes.trust_line({"route": "narrative"}) == "From the filings's filings"


def test_trust_line_reads_the_flags_before_the_route():
    assert answer_notes.trust_line({"route": "numeric", "verification_failed": True}) == (
        "Could not verify an answer against the filing")
    assert answer_notes.trust_line({"route": "narrative", "outside_corpus_transcript": True}) == (
        "Earnings-call transcripts are not part of the indexed filings")
    assert answer_notes.trust_line({"route": "service_busy"}) == "The service is busy; try again shortly"
    assert answer_notes.trust_line({"route": "quota_exceeded"}) == "Question limit reached for this session"


def test_the_trust_line_counts_facts_and_filings_for_a_report():
    result = {"route": "analysis", "report": REPORT, "citations": [{"n": "F8", "company": "Apple Inc."}]}
    assert answer_notes.trust_line(result) == (
        "Statement analysis of Apple Inc. · 2 facts from 2 filings, every figure checked")
    without_sources = {"route": "analysis", "report": {},
                       "citations": [{"n": "F8", "company": "Apple Inc.", "accession": "a"},
                                     {"n": "D1", "company": "Apple Inc.", "accession": "a"}]}
    assert answer_notes.trust_line(without_sources) == (
        "Statement analysis of Apple Inc. · 2 facts from 1 filing, every figure checked")


def test_the_trust_line_follows_the_report_frame():
    peer = {"route": "analysis", "tickers": ["AAPL", "MSFT"],
            "report": {"company": "Apple and Microsoft", "frame": {"key": "peer_comparison"},
                       "fact_count": 12, "filing_count": 2}}
    assert answer_notes.trust_line(peer) == (
        "Side by side: Apple and Microsoft · 12 facts from 2 filings, every figure checked")
    table = {"route": "analysis", "report": {"company": "Apple Inc.", "frame": {"key": "extracted_table"},
                                             "fact_count": 9}}
    assert answer_notes.trust_line(table) == (
        "Read from Apple Inc.'s own filing tables · 9 cells, every figure checked")
    review = {"route": "analysis", "report": {**REPORT, "frame": {"key": "analytical_review"}}}
    assert answer_notes.trust_line(review) == (
        "Analytical review of Apple Inc.'s filed statements · not an audit · 2 facts from 2 filings checked")


def test_withheld_note_explains_each_removed_sentence_in_plain_words():
    result = {"omitted_sentences": 2, "citations_repaired": 1, "omitted_details": [
        {"sentence": "Virtu handled 60% of the flow.", "reasons": ["60% is not present in its cited filing block (closest evidence: period)"]},
        {"sentence": "Orders go to the Apex 24 Hour Desk.", "reasons": ["24 is not in the cited passage"]},
    ]}
    assert answer_notes.withheld_summary(result) == "2 sentences withheld · 1 citation corrected"
    items = answer_notes.withheld_items(result)
    assert items[0] == ("Virtu handled 60% of the flow.", "a figure could not be matched to the cited passage")
    assert items[1][1] == "a name or number does not appear in the cited passage"
    assert answer_notes.withheld_summary({"omitted_sentences": 0}) is None


def test_withheld_summary_uses_singular_and_plural_nouns():
    assert answer_notes.withheld_summary({"omitted_sentences": 1}) == "1 sentence withheld"
    assert answer_notes.withheld_summary({"citations_repaired": 2}) == "2 citations corrected"


def test_a_long_withheld_sentence_is_cut_with_an_ellipsis():
    sentence = "word " * 60
    (item,) = answer_notes.withheld_items({"omitted_details": [{"sentence": sentence, "reasons": []}]})
    assert len(item[0]) == 138 and item[0].endswith("…")
    assert item[1] == "the sentence could not be verified against the cited passage"


def test_new_withholding_reasons_have_plain_words():
    plain = answer_notes.plain_reason
    assert plain('recommendation language: "Investors should buy"').startswith("a recommendation")
    assert plain("[D3] does not name period Q3 2026") == "the sentence did not name the figure's period"
    assert plain("[D3] does not name line item gross margin") == "the sentence did not name what the figure measures"
    assert plain("$99.9 billion does not match any cited fact") == "a figure did not match the fact it cited"
    assert plain("[D3] could not be recomputed from its inputs").startswith("a computed figure")
    assert plain("a citation line carried no sentence") == "a bare citation line was removed"


def test_source_meta_is_one_quiet_line():
    identity = {"form": "10-K", "period": "2025-12-31", "section": "1A: Risk Factors", "filed": "2026-02-18",
                "accession": "0001783879-26-000023"}
    assert answer_notes.source_meta(identity) == "10-K · period ended 2025-12-31 · 1A: Risk Factors"


def test_the_streamlit_shell_imports_the_same_functions():
    from ui import answer_notes as shell

    assert shell.trust_line is answer_notes.trust_line
    assert shell.withheld_items is answer_notes.withheld_items
    assert shell._ROUTE_COPY is answer_notes._ROUTE_COPY
