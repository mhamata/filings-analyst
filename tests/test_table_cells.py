"""Statement-table cells bind monetary claims through the declared scale, the
row label, the column heading, and the header's dates and durations."""
from __future__ import annotations

from fa import graph

TABLE_BLOCK = {
    "n": 4, "accession": "0000320193-26-000020", "cik": 320193,
    "ticker": "AAPL", "company": "Apple Inc.", "form": "10-Q",
    "period_end": "2026-06-27", "fiscal_year_end_month": 9,
    "header": "BACKGROUND | Apple Inc. | 10-Q (period ended 2026-06-27) | PI-1",
    "text": (
        "CONDENSED CONSOLIDATED STATEMENTS OF OPERATIONS (Unaudited)\n"
        "(In millions, except number of shares, which are reflected in thousands, "
        "and per-share amounts)\n"
        "Three Months Ended | Nine Months Ended\n"
        "June 27, 2026 | June 28, 2025 | June 27, 2026 | June 28, 2025\n"
        "Net sales:\n"
        "Products | 78,678 | 66,613 | 272,629 | 233,287\n"
        "Services | 30,739 | 27,423 | 91,728 | 80,408\n"
        "Total net sales | 109,417 | 94,036 | 364,357 | 313,695\n"
        "Gross margin:\n"
        "Products | 31,525 | 22,993 | 108,819 | 86,190\n"
        "Services | 23,245 | 20,725 | 69,963 | 60,670\n"
        "Earnings per share:\n"
        "Diluted | 2.02 | 1.57 | 6.90 | 5.42\n"
    ),
}

MDNA_BLOCK = {
    "n": 1, "accession": "0000320193-26-000020", "cik": 320193,
    "ticker": "AAPL", "company": "Apple Inc.", "form": "10-Q",
    "period_end": "2026-06-27", "fiscal_year_end_month": 9,
    "header": "Apple Inc. | 10-Q (period ended 2026-06-27) | PI-2: MD&A",
    "text": (
        "Products and Services Performance\n"
        "The following table shows net sales by category for the three months "
        "ended June 27, 2026 and June 28, 2025 (dollars in millions):\n"
        "Three Months Ended\n"
        "June 27, 2026 | June 28, 2025 | Change\n"
        "Net sales by category:\n"
        "iPhone | 46,321 | 44,582 | 4%\n"
        "Services | 30,739 | 27,423 | 12%\n"
        "Gross margin percentage:\n"
        "Products | 40.1 | 34.5\n"
        "Services | 75.6 | 75.6\n"
    ),
}


def _verify(draft: str, blocks=None):
    return graph._verify_narrative({
        "draft": draft, "draft_quotes": {}, "blocks": blocks or [TABLE_BLOCK],
        "retries": 1, "standalone_question": "How did Services do?", "analysis": {},
    })


def test_cells_carry_scale_label_heading_date_and_duration():
    cells = {(cell["label"], cell["heading"], cell["column"]): cell
             for cell in graph._table_cells(TABLE_BLOCK)}

    services = cells[("Services", "Net sales", 0)]
    assert services["value"] == 30_739_000_000
    assert services["unit"] == "USD"
    assert (services["date"], services["duration"]) == ("2026-06-27", "M3")
    assert cells[("Services", "Net sales", 3)]["date"] == "2025-06-28"
    assert cells[("Services", "Net sales", 3)]["duration"] == "M9"
    diluted = cells[("Diluted", "Earnings per share", 0)]
    assert (diluted["value"], diluted["unit"]) == (2.02, "USD/shares")


def test_a_segment_figure_from_the_statement_table_is_supported():
    result = _verify(
        "Apple's Services net sales for the three months ended June 27, 2026 were "
        "$30.7 billion ($30,739 million), compared with $27.4 billion in the three "
        "months ended June 28, 2025. [4]")

    assert result["verification_failed"] is False
    assert result["omitted_sentences"] == 0 if "omitted_sentences" in result else True
    assert "$30.7 billion" in result["answer"] and "$27.4 billion" in result["answer"]


def test_a_gross_margin_row_binds_to_a_gross_margin_sentence_only():
    good = _verify("Apple's Services gross margin for the three months ended June 27, "
                   "2026 was $23.2 billion. [4]")
    bad = _verify("Apple's Services net sales for the three months ended June 27, "
                  "2026 were $23.2 billion. [4]")

    assert "$23.2 billion" in good["answer"]
    assert "$23.2 billion" not in bad["answer"]


def test_the_wrong_row_label_is_rejected():
    result = _verify("Apple's Products net sales for the three months ended June 27, "
                     "2026 were $30.7 billion. [4]")

    assert "$30.7 billion" not in result["answer"]


def test_the_wrong_column_period_is_rejected():
    prior_year = _verify("Apple's Services net sales for the three months ended June 27, "
                         "2026 were $27.4 billion. [4]")
    nine_months = _verify("Apple's Services net sales for the nine months ended June 27, "
                          "2026 were $30.7 billion. [4]")

    assert "$27.4 billion" not in prior_year["answer"]
    assert "$30.7 billion" not in nine_months["answer"]


def test_nine_month_figures_need_the_nine_month_wording():
    result = _verify("Apple's Services net sales for the nine months ended June 27, "
                     "2026 were $91.7 billion. [4]")

    assert "$91.7 billion" in result["answer"]


def test_per_share_rows_are_unscaled():
    result = _verify("Apple's diluted earnings per share for the three months ended "
                     "June 27, 2026 were $2.02 per share. [4]")

    assert "$2.02" in result["answer"]


def test_without_a_declared_scale_a_bare_cell_supports_nothing():
    block = dict(TABLE_BLOCK, text=TABLE_BLOCK["text"].replace(
        "(In millions, except number of shares, which are reflected in thousands, "
        "and per-share amounts)\n", ""))

    result = _verify("Apple's Services net sales for the three months ended June 27, "
                     "2026 were $30.7 billion. [4]", [block])

    assert "$30.7 billion" not in result["answer"]


def test_a_change_column_percent_binds_to_its_row():
    result = _verify("Apple's Services net sales rose 12% to $30.7 billion in the "
                     "three months ended June 27, 2026. [1]", [MDNA_BLOCK])

    assert result["verification_failed"] is False
    assert "12%" in result["answer"] and "$30.7 billion" in result["answer"]


def test_the_wrong_rows_percent_is_rejected():
    result = _verify("Apple's Services net sales rose 4% in the three months ended "
                     "June 27, 2026. [1]", [MDNA_BLOCK])

    assert "4%" not in result["answer"]


def test_a_percentage_table_row_binds_without_a_percent_sign():
    good = _verify("Apple's Services gross margin percentage was 75.6% in the three "
                   "months ended June 27, 2026. [1]", [MDNA_BLOCK])
    bad = _verify("Apple's Services net sales margin was 40.1% in the three months "
                  "ended June 27, 2026. [1]", [MDNA_BLOCK])

    assert "75.6%" in good["answer"]
    assert "40.1%" not in bad["answer"]


def test_a_quote_of_the_row_also_supports_the_figure():
    draft = ("Apple's Services net sales for the three months ended June 27, 2026 were "
             "$30.7 billion. [4]")
    result = graph._verify_narrative({
        "draft": draft, "blocks": [TABLE_BLOCK], "retries": 1, "analysis": {},
        "standalone_question": "Services?",
        "draft_quotes": {graph._sentence_key(draft): [
            {"block": 4, "span": "Services | 30,739 | 27,423 | 91,728 | 80,408"}]},
    })

    assert result["verification_failed"] is False
    assert "$30.7 billion" in result["answer"]
