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


TESLA_FLAT = ("F I N A N C I A L S U M M A R Y (Unaudited) ($ in millions, except percentages and per share data) "
              "Q2-2025 Q3-2025 Q4-2025 Q1-2026 Q2-2026 YoY Total automotive revenues 16,661 21,205 17,693 16,234 20,516 23% "
              "Total revenues 22,496 28,095 24,901 22,387 28,236 26% Total GAAP gross margin 17.2% 18.0% 20.1% 21.1% 16.8% -41 bp "
              "Income from operations 923 1,624 1,409 941 398 -57% Adjusted EBITDA 3,401 4,227 4,154 3,668 3,273 -4% "
              "Net income attributable to common stockholders (GAAP) 1,172 1,373 840 477 1,114 -5% "
              "Capital expenditures (2,394) (2,248) (2,393) (2,493) (5,789) 142% Free cash flow 146 3,990 1,420 1,444 (1,092) -848%")


def test_a_flattened_press_release_table_reads_periods_rows_and_negatives():
    (table,) = tables.parse_tables(TESLA_FLAT, 7, year_end_month=12)
    assert table.columns == ["Q2-2025", "Q3-2025", "Q4-2025", "Q1-2026", "Q2-2026", "YoY"]
    assert table.column_periods == ["Q2 2025", "Q3 2025", "Q4 2025", "Q1 2026", "Q2 2026", None]
    assert table.scale_word == "millions"
    labels = [r["label"] for r in table.rows]
    assert "Adjusted EBITDA" in labels and "Free cash flow" in labels and "Total GAAP gross margin" in labels
    ebitda = next(r for r in table.rows if r["label"] == "Adjusted EBITDA")
    assert ebitda["values"][:5] == [3401.0, 4227.0, 4154.0, 3668.0, 3273.0]
    fcf = next(r for r in table.rows if r["label"] == "Free cash flow")
    assert fcf["values"][4] == -1092.0
    margin = next(r for r in table.rows if r["label"] == "Total GAAP gross margin")
    assert margin["values"][0] == 17.2 and margin["values"][5] is None      # basis points are not a figure
    block = {"n": 7, "accession": "0001318605-26-000100", "form": "8-K", "cik": 1318605, "period_end": "2026-06-30"}
    facts = tables.facts_from(table, block, {"company": "Tesla, Inc.", "ticker": "TSLA", "cik": 1318605}, 1)
    assert all(f["period_label"] != "YoY" for f in facts)
    ebitda_latest = next(f for f in facts if f["label"] == "Adjusted EBITDA" and f["period_label"] == "Q2 2026")
    assert ebitda_latest["value"] == 3273e6
    derived = tables.derived_from(table, facts, 1)
    growth = next(d for d in derived if d["key"].startswith("adjusted_ebitda") and d["kind"] == "growth")
    assert "Q2 2025 to Q2 2026" in growth["label"] and abs(growth["value"] - (3273 - 3401) / 3401) < 1e-9
