"""The words on the answer card are the client's view of verification."""
from ui import answer_notes


def test_trust_line_names_the_company_and_the_evidence_count():
    result = {"route": "narrative", "citations": [{"n": 1, "company": "Robinhood Markets, Inc."},
                                                  {"n": 2, "company": "Robinhood Markets, Inc."}]}
    assert answer_notes.trust_line(result) == "From Robinhood Markets, Inc.'s filings · 2 passages verified"
    numeric = {"route": "numeric", "citations": [{"n": "F1", "company": "Apple Inc."}]}
    assert answer_notes.trust_line(numeric) == "From Apple Inc.'s reported figures · 1 filing fact verified"
    assert answer_notes.trust_line({"route": "out_of_scope"}) == "Outside the indexed companies"
    assert answer_notes.trust_line({"route": "narrative", "evidence_unavailable": True}).startswith("The indexed filings")
    assert answer_notes.trust_line({"route": "narrative", "is_synthetic": True}).startswith("Demo answer")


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


def test_source_meta_is_one_quiet_line():
    identity = {"form": "10-K", "period": "2025-12-31", "section": "1A: Risk Factors", "filed": "2026-02-18",
                "accession": "0001783879-26-000023"}
    assert answer_notes.source_meta(identity) == "10-K · period ended 2025-12-31 · 1A: Risk Factors"
