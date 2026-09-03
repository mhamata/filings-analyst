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


def test_a_flattened_table_cut_by_a_passage_boundary_is_rejoined_and_reconciled():
    head = TESLA_FLAT.split(" Net income attributable")[0]           # ends inside the summary
    tail = ("ed EBITDA 3,401 4,227 4,154 3,668 3,273 -4% Adjusted EBITDA margin 15.1% 15.0% 16.7% 16.4% 11.6% -353 bp "
            "Net income attributable to common stockholders (GAAP) 1,172 1,373 840 477 1,114 -5% "
            "Free cash flow 146 3,990 1,420 1,444 (1,092) -848%")
    blocks = [{"n": 1, "ordinal": 3, "text": head, "accession": "0001318605-26-000100", "form": "8-K", "cik": 1318605},
              {"n": 2, "ordinal": 4, "text": tail, "accession": "0001318605-26-000100", "form": "8-K", "cik": 1318605}]
    out = tables.extract(blocks, {"company": "Tesla, Inc.", "ticker": "TSLA", "cik": 1318605}, 12, "non_gaap")
    assert len(out["tables"]) == 1
    labels = [r["label"] for r in out["tables"][0]["rows"]]
    assert "Net income attributable to common stockholders (GAAP)" in labels and "ed EBITDA" not in labels
    assert labels.count("Adjusted EBITDA") == 1
    net_income = next(f for f in out["facts"] if f["label"].startswith("Net income") and f["period_label"] == "Q2 2026")
    assert net_income["block_n"] == 2 and net_income["value"] == 1114e6      # cited to the passage that carries it
    gap = next(d for d in out["derived"] if d["kind"] == "gap")
    assert gap["value"] == (3273 - 1114) * 1e6 and gap["op"] == "signed_diff"
    from fa import analytics
    values = {f["evidence_id"]: f["value"] for f in out["facts"]}
    values.update({d["evidence_id"]: d["value"] for d in out["derived"]})
    assert abs(analytics.recompute(gap, values) - gap["value"]) < 1e-6
    adjusted = next(f for f in out["findings"] if f["title"] == "Adjusted against GAAP")
    assert "$3.3 billion in Q2 2026" in adjusted["claim"] and "$1.1 billion" in adjusted["claim"] and "$2.2 billion" in adjusted["claim"]
    for sentence in adjusted["claim"].split(". "):
        assert len(tables.re.findall(r"\[(?:F|D)\d+\]", sentence)) <= 2


def test_a_table_without_a_scale_line_takes_the_scale_its_filing_states():
    stated = "(in millions)\n2025 | 2025 | 2025\nAmericas | Europe | Total\nNet sales | 178,353 | 111,032 | 416,161\nCost of sales | 95,000 | 60,000 | 221,003\n"
    unstated = "2025 | 2025 | 2025 | Change | Change | Change | 2024 | 2024 | 2024\nAmericas | 178,353 | 7% | 167,045\nEurope | 111,032 | 10% | 101,328\nTotal net sales | 416,161 | 6% | 391,035\n"
    blocks = [{"n": 1, "ordinal": 9, "text": unstated, "accession": "0000320193-25-000079", "form": "10-K", "cik": 320193},
              {"n": 2, "ordinal": 40, "text": stated, "accession": "0000320193-25-000079", "form": "10-K", "cik": 320193}]
    out = tables.extract(blocks, {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193}, 9, "segments")
    first = next(t for t in out["tables"] if t["block"] == 1)
    assert first["columns"] == ["2025", "Change", "2024"] and first["column_periods"] == ["FY2025", None, "FY2024"]
    americas = next(f for f in out["facts"] if f["label"] == "Americas" and f["period_label"] == "FY2025")
    assert americas["value"] == 178353e6 and americas["scale"] == "millions"
    growth = next(d for d in out["derived"] if d["key"] == "americas_growth")
    assert "FY2024 to FY2025" in growth["label"]
    share = next(d for d in out["derived"] if d["key"].startswith("americas_share_of_total"))
    assert abs(share["value"] - 178353 / 416161) < 1e-9
    largest = next(f for f in out["findings"] if f["title"] == "The largest lines")
    assert "$178.4 billion in FY2025" in largest["claim"] and "42.9% of total net sales" in largest["claim"]
    # the segment-note table's net sales finding repeats the total the first table told; it is dropped
    assert not any(f["claim"].startswith("Net sales across") for f in out["findings"])


def test_a_quarter_first_header_and_dash_cells_parse():
    text = ("R E C O N C I L I A T I O N (Unaudited) In millions of USD 3Q-2025 4Q-2025 1Q-2026 2Q-2026 "
            "Net income attributable to common stockholders (GAAP) 1,373 840 477 1,114 "
            "SpaceX equity investment unrealized gain — — — (1,005) "
            "Adjusted EBITDA (non-GAAP) 4,227 4,154 3,668 3,273")
    (table,) = tables.parse_tables(text, 3, year_end_month=12)
    assert table.column_periods == ["Q3 2025", "Q4 2025", "Q1 2026", "Q2 2026"] and table.scale_word == "millions"
    spacex = next(r for r in table.rows if r["label"].startswith("SpaceX"))
    assert spacex["values"] == [None, None, None, -1005.0]


def test_a_reconciliation_table_names_the_adjusted_measure_the_gap_and_the_largest_items():
    text = ("In millions of USD Q2-2025 Q3-2025 Q4-2025 Q1-2026 Q2-2026 "
            "Net income attributable to common stockholders (GAAP) 1,172 1,373 840 477 1,114 "
            "Interest expense 86 76 85 92 81 Provision for income taxes 359 570 325 240 201 "
            "Depreciation, amortization and impairment 1,433 1,625 1,643 1,700 1,612 "
            "Stock-based compensation expense 635 663 954 1,010 1,230 "
            "Digital assets unrealized (gain) loss (284) (80) 307 149 112 "
            "SpaceX equity investment unrealized gain - - - - (1,005) "
            "Adjusted EBITDA (non-GAAP) 3,401 4,227 4,154 3,668 3,273 "
            "Shares used in EPS calculation, diluted (GAAP and non-GAAP) 3,519 3,526 3,539 3,540 3,541")
    blocks = [{"n": 1, "ordinal": 35, "text": text, "accession": "0001318605-26-000100", "form": "8-K", "cik": 1318605}]
    out = tables.extract(blocks, {"company": "Tesla, Inc.", "ticker": "TSLA", "cik": 1318605}, 12, "non_gaap")
    titles = [f["title"] for f in out["findings"]]
    assert titles[:2] == ["Adjusted against GAAP", "The reconciling items"]
    assert "Adjusted EBITDA (non-GAAP) was $3.3 billion in Q2 2026" in out["findings"][0]["claim"]
    assert "$2.2 billion" in out["findings"][0]["claim"]
    items = out["findings"][1]["claim"]
    assert "Depreciation, amortization and impairment at $1.6 billion" in items and "Stock-based compensation expense at $1.2 billion" in items
    assert not any("Shares used" in f["claim"] for f in out["findings"])


def test_rows_read_at_the_wrong_width_and_overlapping_rows_are_dropped():
    header = ("In millions of USD Q2-2025 Q3-2025 Q4-2025 Q1-2026 Q2-2026 "
              "Net income attributable to common stockholders (GAAP) 1,172 1,373 840 477 1,114 "
              "Stock-based compensation expense, net of tax 443 459 682 700 989")
    overlap = ("Stock-based compensation expense, net of tax 443 459 682 700 989 "
               "Adjusted EBITDA margin (non-GAAP) 15.1% 15.0% 16.7% 16.4% 11.6%")
    wrong_width = ("Q-2026 2Q-2026 Net income attributable to common stockholders (GAAP) (2) 3,687 2,513 2,703 1,853 7,928 "
                   "Interest expense 33 29 28 38 61 TTM (GAAP) 12,164 13,256 10,985 9,000 8,000")
    blocks = [{"n": 1, "ordinal": 35, "text": header, "accession": "a", "form": "8-K", "cik": 1},
              {"n": 2, "ordinal": 36, "text": overlap, "accession": "a", "form": "8-K", "cik": 1},
              {"n": 3, "ordinal": 42, "text": wrong_width, "accession": "a", "form": "8-K", "cik": 1}]
    out = tables.extract(blocks, {"company": "Tesla, Inc.", "ticker": "TSLA", "cik": 1}, 12, "non_gaap")
    labels = [r["label"] for r in out["tables"][0]["rows"]]
    assert labels.count("Stock-based compensation expense, net of tax") == 1
    assert "Adjusted EBITDA margin (non-GAAP)" in labels
    assert not any(l.startswith(("Q-2026", "Interest expense 33", "TTM")) for l in labels)


def test_the_scale_phrase_forms_filers_use_are_all_read():
    for phrase in ("(dollars in millions):", "(In millions, except number of shares)", "($ in millions)",
                   "(amounts in thousands)", "In millions of USD", "(in billions)"):
        text = f"{phrase}\n2025 | 2024\nAmericas | 178,353 | 167,045\nEurope | 111,032 | 101,328\n"
        if "|" not in phrase and "USD" in phrase:
            text = f"{phrase} Q2-2025 Q3-2025 Q4-2025 Americas 178,353 167,045 160,000 Europe 111,032 101,328 100,000"
        (table,) = tables.parse_tables(text, 1, year_end_month=9)
        assert table.scale_word in ("millions", "thousands", "billions"), phrase


def test_a_note_that_repeats_its_header_per_year_yields_one_table_per_year():
    text = ("(in millions)\n"
            "2025 | 2025 | 2025\nAmericas | Europe | Total\n"
            "Net sales | 178,353 | 111,032 | 416,161\nOperating income/(loss) | 72,480 | 47,739 | 133,050\n\n"
            "2024 | 2024 | 2024\nAmericas | Europe | Total\n"
            "Net sales | 167,045 | 101,328 | 391,035\nOperating income/(loss) | 67,656 | 41,790 | 123,216\n\n"
            "2023 | 2023 | 2023\nAmericas | Europe | Total\n"
            "Net sales | 162,560 | 94,294 | 383,285\nOperating income/(loss) | 60,508 | 36,098 | 114,301\n")
    parsed = tables.parse_tables(text, 1, year_end_month=9)
    assert [t.column_periods[0] for t in parsed] == ["FY2025", "FY2024", "FY2023"]
    assert all(len(t.rows) == 2 for t in parsed)
    block = {"n": 1, "accession": "0000320193-25-000079", "form": "10-K", "cik": 320193}
    out = tables.extract([{**block, "text": text}], {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193}, 9, "segments")
    latest_total = next(f for f in out["facts"] if f["label"].startswith("Operating income") and f["column"] == "Total" and f["period_label"] == "FY2025")
    assert latest_total["value"] == 133050e6
    americas = [f for f in out["facts"] if f["label"].startswith("Operating income") and f["column"] == "Americas"]
    assert sorted(f["period_label"] for f in americas) == ["FY2023", "FY2024", "FY2025"]
    assert {f["value"] for f in americas} == {72480e6, 67656e6, 60508e6}


def test_a_row_repeated_inside_one_table_yields_one_fact_per_cell():
    table = tables.Table(1, "millions", 1e6, ["2025", "2024"], ["FY2025", "FY2024"],
                         [{"label": "Americas", "cells": ["178,353", "167,045"], "values": [178353.0, 167045.0], "block_n": 1},
                          {"label": "Americas", "cells": ["178,353", "167,045"], "values": [178353.0, 167045.0], "block_n": 1}])
    facts = tables.facts_from(table, {"n": 1, "accession": "a", "form": "10-K", "cik": 1}, {"company": "Apple Inc.", "ticker": "AAPL", "cik": 1}, 1)
    assert len(facts) == 2 and {f["column"] for f in facts} == {"2025", "2024"}


def test_a_revenue_note_with_group_labels_and_a_filing_total_yields_shares_across_blocks():
    text = ("(in millions)\n"
            "Year Ended December 31, | Year Ended December 31, | Year Ended December 31,\n2025 | 2024 | 2023\n"
            "Transaction-based revenues: | | \n"
            "Options | 1,100 | 900 | 700\nCryptocurrencies | 901 | 626 | 135\nEquities | 302 | 229 | 156\n"
            "Total transaction-based revenues | 2,628 | 1,647 | 785\n"
            "Net interest revenues: | | \n"
            "Margin interest | 573 | 383 | 287\nCash Sweep | 229 | 172 | 105\n"
            "Total net interest revenues | 1,500 | 1,109 | 929\n"
            "Total other revenues | 331 | 194 | 151\n"
            "Total net revenues | 4,459 | 2,950 | 1,865\n")
    (table,) = tables.parse_tables(text, 1, year_end_month=12)
    labels = [r["label"] for r in table.rows]
    assert "Transaction-based revenues: Options" in labels and "Net interest revenues: Margin interest" in labels
    assert table.column_periods == ["FY2025", "FY2024", "FY2023"]
    out = tables.extract([{"n": 1, "text": text, "accession": "a", "form": "10-K", "cik": 1}],
                         {"company": "Robinhood Markets, Inc.", "ticker": "HOOD", "cik": 1}, 12, "revenue_mix")
    share = next(d for d in out["derived"] if d["key"].startswith("total_transaction_based_revenues_share_of_total_net_revenues") and d["period_label"] == "FY2025")
    assert abs(share["value"] - 2628 / 4459) < 1e-9 and share["op"] == "ratio"
    largest = next(f for f in out["findings"] if f["title"] == "The largest lines")
    assert "Total transaction-based revenues was $2.6 billion in FY2025" in largest["claim"]
    assert "58.9% of total net revenues" in largest["claim"]
    assert out["frame"]["title"] == "Revenue mix" and out["headings"][1] == "Where the revenue comes from"


def test_a_pipe_table_cut_by_a_passage_boundary_continues_in_the_next_passage():
    head = ("(in millions)\nYear Ended December 31, | Year Ended December 31, | Year Ended December 31,\n2023 | 2024 | 2025\n"
            "Transaction-based revenues: | | \nOptions | 700 | 900 | 1,100\nCryptocurrencies | 135 | 626 | 901\n"
            "Total transaction-based revenues | 785 | 1,647 | 2,628\nNet interest revenues: | | \nMargin interest | 287 | 383 | 573\n")
    tail = ("Cash Sweep | 105 | 172 | 229\nTotal net interest revenues | 929 | 1,109 | 1,500\n"
            "Other revenues: | | \nGold subscription revenues | 75 | 109 | 179\nTotal other revenues | 151 | 195 | 331\n"
            "Total net revenues | 1,865 | 2,950 | 4,459\n")
    blocks = [{"n": 1, "ordinal": 478, "text": head, "accession": "a", "form": "10-K", "cik": 1},
              {"n": 2, "ordinal": 479, "text": tail, "accession": "a", "form": "10-K", "cik": 1}]
    out = tables.extract(blocks, {"company": "Robinhood Markets, Inc.", "ticker": "HOOD", "cik": 1}, 12, "revenue_mix")
    assert len(out["tables"]) == 1
    labels = [r["label"] for r in out["tables"][0]["rows"]]
    assert "Total net revenues" in labels and "Other revenues: Gold subscription revenues" in labels
    total = next(f for f in out["facts"] if f["label"] == "Total net revenues" and f["period_label"] == "FY2025")
    assert total["block_n"] == 2 and total["value"] == 4459e6 and total["scale"] == "millions"
    share = next(d for d in out["derived"] if d["key"].startswith("total_transaction_based_revenues_share_of_total_net_revenues") and d["period_label"] == "FY2025")
    assert abs(share["value"] - 2628 / 4459) < 1e-9
    largest = next(f for f in out["findings"] if f["title"] == "The largest lines")
    assert "58.9% of total net revenues in FY2025" in largest["claim"]


def test_the_revenue_note_as_ingested_reads_as_one_table_with_shares_of_the_filing_total():
    head = ("2029 | 18\n2030 | 12\nThereafter | 33\nTotal | 130\n\nNOTE 5: REVENUES\n\nDisaggregation of Revenues\n\n"
            "The following table presents our revenues disaggregated by revenue source:\n\n"
            "Year Ended December 31, | Year Ended December 31, | Year Ended December 31, | Year Ended December 31, | Year Ended December 31, | Year Ended December 31,\n"
            "(in millions) | 2023 | 2023 | 2023 | 2024 | 2024 | 2024 | 2025 | 2025 | 2025\n\n"
            "Transaction-based revenues\n\nOptions | 505 | 760 | 1,123\nCryptocurrencies | 135 | 626 | 901\nEquities | 104 | 177 | 302\n"
            "Other | 41 | 84 | 302\nTotal transaction-based revenues | 785 | 1,647 | 2,628\n\nNet interest revenues:\n\n"
            "Margin interest | 243 | 319 | 573\nCash Sweep | 123 | 179 | 229\nInterest expenses related to credit facilities | ( 23 ) | ( 24 ) | ( 32 )\n"
            "Other | — | — | 4\nTotal net interest revenues | 929 | 1,109 | 1,514\n\nOther revenues:\n")
    tail = ("expenses related to credit facilities | ( 23 ) | ( 24 ) | ( 32 )\nOther | — | — | 4\nTotal net interest revenues | 929 | 1,109 | 1,514\n\n"
            "Other revenues:\n\nGold subscription revenues | 75 | 109 | 179\nProxy revenues | 61 | 60 | 63\nOther | 15 | 26 | 89\n"
            "Total other revenues | 151 | 195 | 331\nTotal net revenues | 1,865 | 2,951 | 4,473\n\n\n\n"
            "Year Ended December 31, | Year Ended December 31, | Year Ended December 31, | Year Ended December 31, | Year Ended December 31, | Year Ended December 31,\n"
            "(in millions) | 2023 | 2023 | 2023 | 2024 | 2024 | 2024 | 2025 | 2025 | 2025\n"
            "Interest revenue | 184 | 321 | 604\nInterest expense | ( 105 ) | ( 227 ) | ( 414 )\nSecurities lending, net | 79 | 94 | 190\n")
    blocks = [{"n": 1, "ordinal": 478, "text": head, "accession": "a", "form": "10-K", "cik": 1},
              {"n": 2, "ordinal": 479, "text": tail, "accession": "a", "form": "10-K", "cik": 1}]
    out = tables.extract(blocks, {"company": "Robinhood Markets, Inc.", "ticker": "HOOD", "cik": 1}, 12, "revenue_mix")
    kinds = [(t["block"], t["columns"][0][:14], len(t["rows"])) for t in out["tables"]]
    assert all(t["column_periods"] == ["FY2023", "FY2024", "FY2025"] for t in out["tables"]), kinds
    revenue = out["tables"][0]
    labels = [r["label"] for r in revenue["rows"]]
    assert "Transaction-based revenues: Options" in labels and "Net interest revenues: Margin interest" in labels
    assert "Other revenues: Gold subscription revenues" in labels and "Total net revenues" in labels
    assert not any(l.startswith("expenses related") for l in labels) and labels.count("Total net interest revenues") <= 2
    assert not any(r["label"] in ("Thereafter", "2029") for t in out["tables"] for r in t["rows"])
    total = next(f for f in out["facts"] if f["label"] == "Total net revenues" and f["period_label"] == "FY2025")
    assert total["value"] == 4473e6 and total["block_n"] == 2 and total["scale"] == "millions"
    share = next(d for d in out["derived"] if d["key"].startswith("total_transaction_based_revenues_share_of_total_net_revenues") and d["period_label"] == "FY2025")
    assert abs(share["value"] - 2628 / 4473) < 1e-9
    largest = next(f for f in out["findings"] if f["title"] == "The largest lines")
    assert "Total transaction-based revenues was $2.6 billion in FY2025" in largest["claim"] and "58.8% of total net revenues" in largest["claim"]
