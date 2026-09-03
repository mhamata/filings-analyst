"""Tables in filing text are read deterministically: columns from the header
rows (segments, or period phrases merged with years), a units line for the
scale, parentheses for negatives, and one verbatim fact per numeric cell."""
from __future__ import annotations

from fa import tables

APPLE = """The following tables show information by reportable segment for 2025, 2024 and 2023 (in millions):

2025 | 2025 | 2025 | 2025 | 2025 | 2025
Americas | Europe | Greater China | Japan | Rest of Asia Pacific | Corporate | Total
Net sales | 178,353 | 111,032 | 64,377 | 28,703 | 33,696 | — | 416,161
Cost of sales | ( 95,699 ) | ( 58,617 ) | ( 35,141 ) | ( 13,779 ) | ( 17,724 ) | — | ( 220,960 )
Operating income/(loss) | 72,480 | 47,739 | 26,917 | 13,955 | 14,586 | ( 42,627 ) | 133,050
"""
MSFT = """Segment revenue, cost of revenue, operating expenses, and operating income were as follows during the periods presented:

(In millions) | Three Months Ended March 31, | Three Months Ended March 31, | Three Months Ended March 31, | Three Months Ended March 31, | Nine Months Ended March 31, | Nine Months Ended March 31,
2026 | 2025 | 2026 | 2025

Productivity and Business Processes

Revenue | 35,013 | 29,944 | 102,149 | 87,698
Operating income | 20,973 | 17,379 | 61,979 | 50,780

Intelligent Cloud

Revenue | 34,681 | 26,751 | 98,485 | 76,387
"""
BLOCK = {"n": 3, "accession": "0000320193-25-000079", "form": "10-K", "cik": 320193, "period_end": "2025-09-27",
         "url": "https://www.sec.gov/x", "filing_date": "2025-10-31"}
COMPANY = {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193}


def test_a_segment_table_reads_segments_as_columns_and_the_year_as_the_period():
    (table,) = tables.parse_tables(APPLE, 3, year_end_month=9)
    assert table.scale_word == "millions" and table.scale == 1e6
    assert table.columns == ["Americas", "Europe", "Greater China", "Japan", "Rest of Asia Pacific", "Corporate", "Total"]
    assert table.column_periods == ["FY2025"] * 7
    net_sales = next(r for r in table.rows if r["label"] == "Net sales")
    assert net_sales["values"][0] == 178353.0 and net_sales["values"][-1] == 416161.0 and net_sales["values"][5] is None
    cost = next(r for r in table.rows if r["label"] == "Cost of sales")
    assert cost["values"][0] == -95699.0


def test_period_headers_merge_phrases_with_years_and_keep_group_labels():
    (table,) = tables.parse_tables(MSFT, 4, year_end_month=6)
    assert table.columns == ["Three Months Ended March 31, 2026", "Three Months Ended March 31, 2025",
                             "Nine Months Ended March 31, 2026", "Nine Months Ended March 31, 2025"]
    assert table.column_periods == ["Q3 2026", "Q3 2025", "nine months to Q3 2026", "nine months to Q3 2025"]
    assert [r["label"] for r in table.rows] == ["Productivity and Business Processes: Revenue",
                                               "Productivity and Business Processes: Operating income",
                                               "Intelligent Cloud: Revenue"]


def test_numbers_read_parentheses_dashes_and_percents():
    assert tables.parse_number("( 95,699 )") == -95699.0
    assert tables.parse_number("—") is None and tables.parse_number("") is None
    assert tables.parse_number("$ 1,234.5") == 1234.5
    assert tables.parse_number("43 %") == 43.0
    assert tables.parse_number("Americas") is None


def test_facts_carry_the_verbatim_cell_the_block_and_a_statement_shape():
    (table,) = tables.parse_tables(APPLE, 3, year_end_month=9)
    facts = tables.facts_from(table, BLOCK, COMPANY, start=500)
    first = facts[0]
    assert first["evidence_id"] == "F500" and first["label"] == "Net sales" and first["column"] == "Americas"
    assert first["value"] == 178353e6 and first["unit"] == "USD" and first["period_label"] == "FY2025"
    assert first["source_quote"] == "178,353" and first["block_n"] == 3 and first["accession"] == BLOCK["accession"]
    assert first["extracted"] is True and "americas" in [a.casefold() for a in first["aliases"]]
    assert len(facts) == 19   # every numeric cell; the two dashes are skipped


def test_question_kinds():
    assert tables.table_kind("Break down Apple's revenue by segment") == "segments"
    assert tables.table_kind("How much of Microsoft's revenue comes from Intelligent Cloud?") == "segments"
    assert tables.table_kind("Reconcile Tesla's adjusted EBITDA to GAAP net income") == "non_gaap"
    assert tables.table_kind("How strong is Apple's balance sheet?") is None
