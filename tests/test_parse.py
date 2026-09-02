"""Parser behavior on a synthetic miniature 10-K.

The fixture deliberately reproduces the two classic traps: a hidden iXBRL
metadata block, and a table of contents whose lines look exactly like the real
Item headings.
"""
from fa.parse import html_to_text, split_items, split_press_release

RISK_BODY = " ".join(["The company faces material risks from supply chain "
                      "concentration and regulatory changes in key markets."] * 6)
MDNA_BODY = " ".join(["Revenue increased compared to the prior year, driven by "
                      "growth in Services and continued demand for hardware."] * 6)

MINI_10K = f"""
<html><head><title>meta</title></head><body>
<div style="display:none">HIDDEN IXBRL METADATA</div>
<p>Table of Contents</p>
<p>Item 1A. Risk Factors</p>
<p>Item 7. Management's Discussion and Analysis</p>
<p>Item 1A. Risk Factors</p>
<p>{RISK_BODY}</p>
<table>
  <tr><td>Revenue</td><td>$</td><td>100,000</td></tr>
  <tr><td>Net income</td><td>$</td><td>25,000</td></tr>
</table>
<p>Item 7. Management's Discussion and Analysis</p>
<p>{MDNA_BODY}</p>
</body></html>
"""


def test_hidden_elements_are_removed():
    assert "HIDDEN IXBRL METADATA" not in html_to_text(MINI_10K)


def test_tables_render_as_pipe_separated_rows_with_labels_next_to_numbers():
    text = html_to_text(MINI_10K)
    assert "Revenue | 100,000" in text
    assert "Net income | 25,000" in text


def test_table_of_contents_duplicates_resolve_to_the_real_section():
    sections = split_items(html_to_text(MINI_10K), "10-K")
    labels = {s.label for s in sections}
    assert labels == {"1A", "7"}
    risk = next(s for s in sections if s.label == "1A")
    assert "supply chain" in risk.text
    assert len(risk.text) > 200


def test_sections_keep_their_titles():
    sections = split_items(html_to_text(MINI_10K), "10-K")
    titles = {s.label: s.title for s in sections}
    assert titles["1A"] == "Risk Factors"


def test_ten_q_items_carry_their_part_prefix():
    text = ("PART I\nItem 2. Management's Discussion\n" + MDNA_BODY + "\n"
            "PART II\nItem 1A. Risk Factors\n" + RISK_BODY)
    labels = {s.label for s in split_items(text, "10-Q")}
    assert labels == {"PI-2", "PII-1A"}


def test_documents_without_items_fall_back_to_a_single_section():
    sections = split_items("Just a short letter to shareholders.", "10-K")
    assert len(sections) == 1
    assert sections[0].label == "ALL"


def test_press_releases_split_on_headings_once_enough_text_accumulates():
    text = ("Apple reports record revenue. " * 30 + "\n"
            "BUSINESS OUTLOOK\n" + "Guidance for next quarter follows. " * 30)
    parts = split_press_release(text)
    assert len(parts) == 2
    assert parts[1].title == "BUSINESS OUTLOOK"


def test_running_continued_page_headers_extend_the_section_instead_of_splitting_it():
    """Ford prints "Item 1. Financial Statements (Continued)" on every page.
    Each page must extend Item 1, not compete with it as a duplicate heading."""
    page = " ".join(["Cash and cash equivalents were reported on the balance sheet."] * 8)
    text = "\n".join([
        "Item 1. Financial Statements", page,
        "Item 1. Financial Statements (Continued)", page,
        "Item 1. Financial Statements (Continued)", page,
        "Item 2. Management's Discussion and Analysis", page,
    ])

    sections = split_items(text, "10-Q")

    labels = [section.label for section in sections]
    assert labels == ["PI-1", "PI-2"]
    financials = sections[0]
    assert financials.title == "Financial Statements"
    assert financials.text.count("Cash and cash equivalents") == 24
