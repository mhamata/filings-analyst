"""Body-section identity is independent of contents length and short answers.

The HPE-shaped extract uses the retained filing's exact contents and summary
headings, with labelled synthetic surrounding prose. Actual original replay is
recorded separately; this file never fetches or adopts a cache entry.
"""
import pytest

from fa.parse import html_to_text, split_items


def section_map(text, form="10-K"):
    return {section.label: section for section in split_items(text, form)}


@pytest.mark.parametrize("contents", [
    "Item 16. | Form 10-K Summary | 163",
    "Item 16. Form 10-K Summary ........ 163",
    "Item 16. | Form 10-K Summary | xvi",
    "Item 16. Form 10-K Summary .. 163–164",
])
def test_selects_the_real_none_summary_instead_of_a_long_contents_preamble(contents):
    preamble = "Synthetic forward-looking preamble, not an Item 16 summary. " * 25
    text = "\n\n".join([
        contents, "Signatures | 164", "Forward-Looking Statements", preamble,
        "Item 1. Business", "Synthetic business context. " * 15,
        "ITEM 16. Form 10-K Summary.", "None.", "SIGNATURES", "Synthetic signature block. " * 15,
    ])
    assert section_map(text)["16"].text == "ITEM 16. Form 10-K Summary.\n\nNone."


def test_preserves_all_normalized_text_while_excluding_contents_from_item_identity():
    html = """<div>Item 16. | Form 10-K Summary | 163</div>
      <div>Forward-Looking Statements</div><p>Retained preamble.</p>
      <div>ITEM 16. Form 10-K Summary.</div><p>None.</p>
      <div>SIGNATURES</div><p>Retained signature.</p>"""
    text = html_to_text(html)
    split_items(text, "10-K")
    assert text == "Item 16. | Form 10-K Summary | 163\n\nForward-Looking Statements\n\nRetained preamble.\n\nITEM 16. Form 10-K Summary.\n\nNone.\n\nSIGNATURES\n\nRetained signature."


@pytest.mark.parametrize("short_body", ["None.", "Not applicable.", "[Reserved]", "Reserved."])
def test_keeps_an_explicit_short_body_instead_of_treating_it_as_missing(short_body):
    text = "Item 1B. Unresolved Staff Comments\n" + short_body + "\nItem 7. Management's Discussion\n" + "Synthetic analysis. " * 20
    assert section_map(text)["1B"].text == "Item 1B. Unresolved Staff Comments\n" + short_body


def test_does_not_promote_an_empty_heading_to_an_explicit_none_disclosure():
    text = "Item 1B. Unresolved Staff Comments\nItem 7. Management's Discussion\n" + "Synthetic analysis. " * 20
    assert "1B" not in section_map(text)


def test_retains_a_body_heading_with_a_bare_number_in_its_title():
    text = "Item 7. Review of fiscal 2025\n" + "Synthetic analysis. " * 20
    assert section_map(text)["7"].title == "Review of fiscal 2025"


def test_retains_a_table_formatted_body_heading_without_a_page_reference():
    text = "Item 1A. | Risk Factors | Cybersecurity\n" + "Synthetic risk detail. " * 20
    assert "Cybersecurity" in section_map(text)["1A"].title


def test_does_not_treat_a_word_made_of_roman_letters_as_a_page_number():
    text = "Item 3. Legal Proceedings | Civil\n" + "Synthetic litigation detail. " * 20
    assert section_map(text)["3"].title == "Legal Proceedings | Civil"


def test_merges_running_body_headers_after_discarding_the_contents_reference():
    text = "\n".join([
        "PART I", "Item 1. | Financial Statements | 3",
        "Item 2. | Management's Discussion | 40",
        "Item 1. Financial Statements", "First retained page. " * 20,
        "Item 1. Financial Statements (Continued)", "Second retained page. " * 20,
        "Item 2. Management's Discussion", "Synthetic analysis. " * 20,
    ])
    financials = section_map(text, "10-Q")["PI-1"]
    assert all(phrase in financials.text for phrase in ("First retained page.", "Second retained page."))


def test_preserves_distinct_parts_when_short_items_repeat_in_a_quarterly_report():
    text = "PART I\nItem 1. Financial Statements\n" + "Synthetic statements. " * 20 + "\nPART II\nItem 1. Legal Proceedings\nNone."
    assert section_map(text, "10-Q")["PII-1"].text == "Item 1. Legal Proceedings\nNone."


def test_keeps_body_text_that_merely_mentions_signatures_in_a_sentence():
    text = "Item 16. Form 10-K Summary\nNo electronic signatures change this retained summary. " + "Synthetic summary. " * 20
    assert "No electronic signatures" in section_map(text)["16"].text


def test_falls_back_to_the_complete_document_when_only_contents_entries_exist():
    text = "Item 1. | Business | 1\nItem 16. | Form 10-K Summary | 163\nRetained preamble."
    assert [(section.label, section.text) for section in split_items(text, "10-K")] == [("ALL", text)]
