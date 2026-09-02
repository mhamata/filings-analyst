"""Ingestion keeps table structure, names periods the filer's way, and can be
re-run without losing Tier 2 provenance."""
from __future__ import annotations

from datetime import date

from fa.chunking import SectionAwareSplitter, count_tokens, make_header
from fa.ingest import fiscal_label_for
from fa.parse import Section, html_to_text

STATEMENT = """
<html><body>
<p>(In millions, except per-share amounts)</p>
<table>
  <tr><td></td><td colspan="2">Three Months Ended</td><td colspan="2">Nine Months Ended</td></tr>
  <tr><td></td><td>June 27, 2026</td><td>June 28, 2025</td><td>June 27, 2026</td><td>June 28, 2025</td></tr>
  <tr><td colspan="5">Net sales:</td></tr>
  <tr><td>Services</td><td>$</td><td>30,739</td><td>$</td><td>27,423</td><td>$</td><td>91,728</td><td>$</td><td>80,408</td></tr>
  <tr><td>Other income</td><td>$</td><td>(1,234</td><td>)</td><td>$</td><td>(987</td><td>)</td><td></td><td></td></tr>
  <tr><td>Change</td><td>12</td><td>%</td><td>8</td><td>%</td></tr>
</table>
</body></html>
"""


def test_spanning_headers_repeat_across_their_columns_and_marks_reattach():
    text = html_to_text(STATEMENT)

    assert ("Three Months Ended | Three Months Ended | Nine Months Ended | "
            "Nine Months Ended") in text
    assert "Net sales:" in text and "Net sales: | Net sales:" not in text
    assert "Services | 30,739 | 27,423 | 91,728 | 80,408" in text
    assert "Other income | (1,234) | (987)" in text
    assert "Change | 12% | 8%" in text


def test_headers_carry_the_fiscal_label_and_subsection():
    header = make_header("Apple Inc.", "10-Q", "2026-06-27", "2026-07-31",
                         "PI-2: MD&A", fiscal_label="Q3 FY2026", subsection="Services")

    assert header == ("Apple Inc. | 10-Q (period ended 2026-06-27, Q3 FY2026) | "
                      "PI-2: MD&A | Services")
    assert make_header("Apple Inc.", "10-Q", "2026-06-27", "2026-07-31", "PI-2: MD&A") == (
        "Apple Inc. | 10-Q (period ended 2026-06-27) | PI-2: MD&A")


def test_fiscal_labels_follow_the_filers_calendar():
    assert fiscal_label_for("10-Q", date(2026, 6, 27), "0926") == "Q3 FY2026"
    assert fiscal_label_for("10-K", date(2025, 9, 27), "0927") == "FY2025"
    assert fiscal_label_for("10-Q", date(2025, 9, 30), "0630") == "Q1 FY2026"
    assert fiscal_label_for("8-K", date(2026, 7, 30), "0926") is None
    assert fiscal_label_for("10-Q", date(2026, 6, 27), None) is None


def test_chunks_record_the_subsection_heading_in_force():
    prose = ("Net sales increased compared to the prior year on higher volume "
             "across every region and product line. ") * 6
    text = "\n\n".join(["iPhone", prose, "Services", prose, prose])
    splitter = SectionAwareSplitter(child_tokens=120, overlap_tokens=10, parent_tokens=400)

    documents = splitter.split_filing(
        [Section("PI-2", "MD&A", text, 0)], company="Apple Inc.", form="10-Q",
        report_date="2026-06-27", filing_date="2026-07-31", fiscal_label="Q3 FY2026")

    subsections = [doc.metadata["subsection"] for doc in documents]
    assert subsections[0] == "iPhone"
    assert "Services" in subsections
    services = next(doc for doc in documents if doc.metadata["subsection"] == "Services")
    assert services.metadata["header"].endswith("| PI-2: MD&A | Services")
    assert "Q3 FY2026" in services.metadata["header"]


def test_a_long_table_repeats_its_header_rows_on_every_fragment():
    header = "Metric | June 27, 2026 | June 28, 2025"
    rows = "\n".join(f"Line item number {i} with a long label | {i * 1000:,} | {i * 900:,}"
                     for i in range(60))
    table = f"{header}\n{rows}"
    splitter = SectionAwareSplitter(child_tokens=120, overlap_tokens=10, parent_tokens=400)

    chunks = splitter.split_text(table)

    assert len(chunks) > 2
    assert all(chunk.startswith(header) for chunk in chunks)
    assert all(count_tokens(chunk) <= 120 + count_tokens(header) + 2 for chunk in chunks)
    assert any("Line item number 55" in chunk for chunk in chunks)


EXHIBIT_INDEX = """
<html><body><table>
  <tr><td>Designation</td><td colspan="3">Description</td><td colspan="3">Method of Filing</td></tr>
  <tr><td>Exhibit 3-A</td><td colspan="3">Restated Certificate of Incorporation, dated August 2, 2000.</td><td colspan="3">Filed as Exhibit 3-A to the 2000 Form 10-K.</td></tr>
</table></body></html>
"""


def test_spanning_text_cells_are_not_repeated():
    text = html_to_text(EXHIBIT_INDEX)

    assert "Description | Description" not in text
    assert text.count("Restated Certificate of Incorporation") == 1
    assert "Designation | Description | Method of Filing" in text


def test_a_text_only_table_splits_like_prose_within_budget():
    rows = "\n".join(
        f"Exhibit {i} | A long description of the exhibit and how it was filed with "
        f"the Commission in an earlier report, number {i}. | Filed as Exhibit {i}."
        for i in range(80))
    splitter = SectionAwareSplitter(child_tokens=120, overlap_tokens=20, parent_tokens=400)

    chunks = splitter.split_text(rows)

    total_tokens = count_tokens(rows)
    assert all(count_tokens(chunk) <= 120 for chunk in chunks)
    assert len(chunks) <= total_tokens // 100 + 2


def test_oversized_header_rows_disable_repetition_but_never_shrink_the_step():
    header = "Metric | " + " | ".join(
        f"Long period header cell number {i} describing the column" for i in range(12))
    rows = "\n".join(f"Row {i} | {i * 1000:,} | {i * 900:,}" for i in range(80))
    table = f"{header}\n{rows}"
    splitter = SectionAwareSplitter(child_tokens=120, overlap_tokens=20, parent_tokens=400)

    chunks = splitter.split_text(table)

    assert all(count_tokens(chunk) <= 120 for chunk in chunks)
    assert len(chunks) <= count_tokens(table) // 100 + 2


def test_tier2_quotes_relink_to_the_new_chunk_that_holds_them():
    from fa import reembed

    detached = [{"id": 1, "quote": "Revenue was $94.0 billion for the quarter"},
                {"id": 2, "quote": "a sentence that no longer exists"}]
    chunks = [(10, "Preamble. Revenue was $94.0 billion for the quarter ended June 28."),
              (11, "Other text about margins.")]

    relinked, unlinked = reembed.match_quotes(detached, chunks)

    assert relinked == [{"id": 1, "chunk_id": 10, "start": 10, "end": 51}]
    assert [fact["id"] for fact in unlinked] == [2]
