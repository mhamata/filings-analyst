"""Ingestion keeps table structure, names periods the filer's way, and can be
re-run without losing Tier 2 provenance."""
from __future__ import annotations

from datetime import date

import pytest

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


def fiscal_source(*, year=2026, focus="Q2", end="2026-08-02", cik=1397187, form="10-Q"):
    return f'''<html xmlns:dei="http://xbrl.sec.gov/dei/2026"
        xmlns:xbrli="http://www.xbrl.org/2003/instance"
        xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
        xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12">
        <body><ix:hidden>
        <xbrli:context id="current"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">{cik:010d}</xbrli:identifier></xbrli:entity>
        <xbrli:period><xbrli:startDate>2026-02-02</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate></xbrli:period></xbrli:context>
        <ix:nonNumeric name="dei:DocumentFiscalYearFocus" contextRef="current">{year}</ix:nonNumeric>
        <ix:nonNumeric name="dei:DocumentFiscalPeriodFocus" contextRef="current">{focus}</ix:nonNumeric>
        <ix:nonNumeric name="dei:DocumentPeriodEndDate" contextRef="current">{end}</ix:nonNumeric>
        <ix:nonNumeric name="dei:DocumentType" contextRef="current">{form}</ix:nonNumeric>
        </ix:hidden><p>Revenue rose from 100 to 120 million.</p></body></html>'''


@pytest.mark.parametrize("year", [2026, 2027])
def test_fiscal_headers_follow_the_printed_issuer_year_for_the_same_end(year):
    assert fiscal_label_for("10-Q", date(2026, 8, 2), "0131", source_html=fiscal_source(year=year), cik=1397187) == f"Q2 FY{year}"


def test_annual_headers_use_only_the_source_fy_focus():
    source = fiscal_source(focus="FY", form="10-K")
    assert fiscal_label_for("10-K", date(2026, 8, 2), source_html=source, cik=1397187) == "FY2026"


def test_the_actual_inline_month_name_transform_keeps_the_exact_report_end():
    source = fiscal_source().replace('name="dei:DocumentPeriodEndDate" contextRef="current">2026-08-02',
        'name="dei:DocumentPeriodEndDate" contextRef="current" format="ixt:date-monthname-day-year-en">August 2, 2026')
    assert fiscal_label_for("10-Q", date(2026, 8, 2), source_html=source, cik=1397187) == "Q2 FY2026"


@pytest.mark.parametrize("change", [
    {"cik": 42}, {"end": "2026-08-03"}, {"year": "unknown"}, {"focus": "Q4"}, {"form": "10-K"},
])
def test_unbound_or_invalid_source_focus_does_not_name_a_fiscal_header(change):
    assert fiscal_label_for("10-Q", date(2026, 8, 2), "0131", source_html=fiscal_source(**change), cik=1397187) is None


@pytest.mark.parametrize("old,new", [
    ('<ix:nonNumeric name="dei:DocumentFiscalYearFocus" contextRef="current">2026</ix:nonNumeric>', ''),
    ('name="dei:DocumentFiscalYearFocus" contextRef="current"', 'name="dei:DocumentFiscalYearFocus" contextRef="other"'),
    ('</xbrli:entity>', '<xbrli:segment><xbrldi:explicitMember>Other</xbrldi:explicitMember></xbrli:segment></xbrli:entity>'),
    ('</ix:hidden>', '<ix:nonNumeric name="dei:DocumentFiscalYearFocus" contextRef="current">2027</ix:nonNumeric></ix:hidden>'),
    ('http://xbrl.sec.gov/dei/2026', 'https://example.test/dei/2026'),
    ('name="dei:DocumentFiscalYearFocus"', 'continuedAt="continuation" name="dei:DocumentFiscalYearFocus"'),
    ('<ix:nonNumeric name="dei:DocumentFiscalYearFocus"', '<del><ix:nonNumeric name="dei:DocumentFiscalYearFocus"'),
])
def test_missing_conflicting_or_unsupported_dei_context_never_invents_a_header(old, new):
    assert fiscal_label_for("10-Q", date(2026, 8, 2), "0131", source_html=fiscal_source().replace(old, new), cik=1397187) is None


def test_duplicate_context_ids_are_not_resolved_by_document_order():
    source = fiscal_source().replace('</ix:hidden>', '<xbrli:context id="current"></xbrli:context></ix:hidden>')
    assert fiscal_label_for("10-Q", date(2026, 8, 2), source_html=source, cik=1397187) is None


@pytest.mark.parametrize("form", ["10-Q", "10-K", "8-K"])
def test_missing_verified_source_leaves_the_existing_exact_date_header(form):
    label = fiscal_label_for(form, date(2026, 8, 2), "0131")
    header = make_header("Issuer", form, "2026-08-02", "2026-09-03", "Item 1", fiscal_label=label)
    assert label is None and "FY" not in header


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


@pytest.mark.parametrize("old,new", [
    ('<xbrli:startDate>2026-02-02</xbrli:startDate>', '<xbrli:startDate>2027-02-02</xbrli:startDate>'),
    ('<xbrli:startDate>2026-02-02</xbrli:startDate>', '<xbrli:startDate>not-a-date</xbrli:startDate>'),
    ('<xbrli:period>', '<other><xbrli:period>'),
    ('<xbrli:identifier ', '<other><xbrli:identifier '),
    ('>2026</ix:nonNumeric>', '><ix:exclude>2026</ix:exclude></ix:nonNumeric>'),
    ('xmlns:xbrli="http://www.xbrl.org/2003/instance"', 'xmlns:xbrli="https://example.test/instance"'),
])
def test_malformed_context_geometry_and_excluded_text_cannot_establish_fiscal_focus(old, new):
    assert fiscal_label_for("10-Q", date(2026, 8, 2), source_html=fiscal_source().replace(old, new), cik=1397187) is None


def test_a_withdrawn_source_context_cannot_validate_visible_focus_fields():
    source = fiscal_source().replace('<xbrli:context id="current">', '<del><xbrli:context id="current">').replace('</xbrli:context>', '</xbrli:context></del>')
    assert fiscal_label_for("10-Q", date(2026, 8, 2), source_html=source, cik=1397187) is None
