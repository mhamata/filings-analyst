"""The report card words: value formatting, change arrows, and the titles
of the headline table, charts, facts table, peer table and extracted
tables. Built from the report dict alone."""
from fa.present import report_text

REPORT = {
    "company": "Apple Inc.", "ticker": "AAPL", "statements": ["income"],
    "latest_label": "Q3 2026",
    "headline": [
        {"key": "revenue", "label": "Revenue",
         "latest": {"value": 109417e6, "unit": "USD", "period_label": "Q3 2026", "evidence_id": "F8"},
         "prior": {"value": 94036e6, "unit": "USD", "period_label": "Q3 2025", "evidence_id": "F5"},
         "change": {"value": 0.16356, "unit": "ratio"}},
        {"key": "gross_margin", "label": "Gross margin",
         "latest": {"value": 0.501, "unit": "ratio", "period_label": "Q3 2026", "evidence_id": "D171"},
         "prior": {"value": 0.465, "unit": "ratio", "period_label": "Q3 2025", "evidence_id": "D168"},
         "change": {"value": -1.2, "unit": "pp"}},
        {"key": "eps_diluted", "label": "Diluted EPS",
         "latest": {"value": 1.57, "unit": "USD/shares", "period_label": "Q3 2026", "evidence_id": "F40"},
         "prior": None, "change": None},
    ],
    "series": {
        "income": {"periods": ["Q2 2026", "Q3 2026"], "lines": [
            {"key": "revenue", "label": "Revenue", "unit": "USD", "values": [111184e6, 109417e6]},
            {"key": "net_income", "label": "Net income", "unit": "USD", "values": [None, 25000e6]}]},
        "margins": {"periods": ["Q2 2026", "Q3 2026"], "lines": [
            {"key": "gross_margin", "label": "gross margin", "unit": "ratio", "values": [0.47, 0.501]}]},
        "balance": {"periods": ["Q2 2026", "Q3 2026"], "lines": [
            {"key": "cash", "label": "Cash", "unit": "USD", "values": [30e9, 31e9]}]},
    },
    "notes": ["Fourth-quarter figures are derived as the fiscal year minus the first three quarters."],
    "sources": [
        {"evidence_id": "F5", "label": "Revenue", "period_label": "Q3 2025", "value": 94036e6, "unit": "USD",
         "form": "10-Q", "filed": "2025-08-01", "accession": "0000320193-25-000073",
         "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019325000073/aapl-20250628.htm"},
        {"evidence_id": "F8", "label": "Revenue", "period_label": "Q3 2026", "value": 109417e6, "unit": "USD",
         "form": "10-Q", "filed": "2026-07-31", "accession": "0000320193-26-000020",
         "derived": True, "derived_from": "year_to_date", "url": None},
    ],
}


def test_values_are_formatted_by_unit():
    assert report_text.format_value(109417e6, "USD") == "$109.4B"
    assert report_text.format_value(-1.2e9, "USD") == "-$1.2B"
    assert report_text.format_value(25.5e6, "USD") == "$25.5M"
    assert report_text.format_value(1234, "USD") == "$1,234"
    assert report_text.format_value(0.501, "ratio") == "50.1%"
    assert report_text.format_value(-1.23, "pp") == "-1.2 pp"
    assert report_text.format_value(1.57, "USD/shares") == "$1.57"
    assert report_text.format_value(15.0e9, "shares") == "15.00B"
    assert report_text.format_value(250e6, "shares") == "250.0M"
    assert report_text.format_value(4, "periods") == "4"
    assert report_text.format_value(1.5, "index") == "1.5"
    assert report_text.format_value(None, "USD") == "—"
    assert report_text.format_value("bad", "USD") == "—"


def test_changes_carry_an_arrow_and_the_right_unit():
    assert report_text.change_text({"value": 0.16356, "unit": "ratio"}) == "▲ 16.4%"
    assert report_text.change_text({"value": -1.2, "unit": "pp"}) == "▼ 1.2 pp"
    assert report_text.change_text({"value": 0, "unit": "ratio"}) == "▲ 0.0%"
    assert report_text.change_text(None) == "—"
    assert report_text.change_text({"value": None}) == "—"
    assert report_text.change_direction({"value": 0.1}) == "up"
    assert report_text.change_direction({"value": -0.1}) == "down"
    assert report_text.change_direction(None) == "flat"


def test_chart_titles_follow_the_requested_statements():
    assert report_text.chart_titles(REPORT) == {"income": "Income statement (US$ billions)", "margins": "Margins"}
    everything = report_text.chart_titles({**REPORT, "statements": ["income", "balance", "cash_flow"]})
    assert list(everything) == ["income", "margins", "balance"]
    assert everything["balance"] == "Balance sheet (US$ billions)"
    assert report_text.chart_keys(REPORT) == ["income", "margins"]
    assert report_text.chart_keys({"series": REPORT["series"]}) == ["income", "margins", "balance"]


def test_a_focus_chart_draws_the_one_line_the_question_asks_about():
    assert report_text.chart_titles({**REPORT, "focus_chart": "cash"}) == {"balance": "Balance sheet (US$ billions)"}
    assert report_text.chart_titles({**REPORT, "focus_chart": "gross_margin", "compact": True}) == {"margins": "Margins"}
    assert report_text.focus_series(REPORT, "cash")["balance"]["lines"][0]["key"] == "cash"
    assert report_text.chart_titles({**REPORT, "focus_chart": "unknown_line"}) == {}


def test_a_compact_report_draws_no_charts_and_no_headline_table():
    compact = {**REPORT, "compact": True}
    assert report_text.chart_titles(compact) == {}
    assert report_text.present_report(compact)["headline_title"] is None
    assert report_text.present_report(compact)["chart_titles"] == {}


def test_a_chart_with_no_values_is_not_drawn():
    empty = {"statements": ["income"], "series": {"income": {"periods": ["Q1"], "lines": [
        {"key": "revenue", "label": "Revenue", "unit": "USD", "values": [None]}]}}}
    assert report_text.chart_titles(empty) == {}


def test_mixed_units_get_no_billions_note():
    mixed = {"periods": ["Q1"], "lines": [{"unit": "USD", "values": [1.0]}, {"unit": "shares", "values": [2.0]}]}
    assert report_text.chart_unit_note(mixed) == ""
    assert report_text.chart_unit_note({"lines": [{"unit": "ratio"}]}) == ""
    assert report_text.chart_unit_note({"lines": [{"unit": "USD"}]}) == " (US$ billions)"


def test_the_headline_title_compares_latest_with_the_year_ago_quarter():
    assert report_text.headline_title(REPORT) == "Headline · Q3 2026 vs Q3 2025"
    assert report_text.headline_title({"headline": []}) is None
    no_prior = {"headline": [{"label": "Revenue", "latest": {"period_label": "Q3 2026"}, "prior": None}]}
    assert report_text.headline_title(no_prior) == "Headline · Q3 2026 vs Prior"


def test_the_facts_summary_counts_cells_and_filings():
    assert report_text.facts_summary(REPORT) == "Facts used · 2 statement cells from 2 filings"
    one_filing = {"sources": [{"accession": "a"}, {"accession": "a"}, {"accession": ""}]}
    assert report_text.facts_summary(one_filing) == "Facts used · 3 statement cells from 1 filing"
    assert report_text.facts_summary({"sources": []}) is None


def test_peer_and_table_titles():
    assert report_text.peer_title() == "Side by side · latest quarter of each company"
    titles = report_text.table_titles({"tables": [{"scale": "millions"}] * 4})
    assert titles == ["Table read from the filing (figures in millions)"] * 3
    assert report_text.table_titles({}) == []
    assert report_text.notes_label() == "Data notes"


def test_present_report_shows_notes_only_without_a_data_notes_heading():
    shown = report_text.present_report(REPORT, answer_text="Headline:\nRevenue rose. [F8]")
    assert shown["show_notes"] is True
    hidden = report_text.present_report(REPORT, answer_text="Headline:\nRevenue rose.\n\nData notes:\nQ4 derived.")
    assert hidden["show_notes"] is False
    assert report_text.present_report({**REPORT, "notes": []})["show_notes"] is False


def test_present_report_carries_every_title_for_a_full_report():
    block = report_text.present_report(REPORT, answer_text="Headline:\nRevenue rose. [F8]")
    assert block == {
        "headline_title": "Headline · Q3 2026 vs Q3 2025",
        "facts_summary": "Facts used · 2 statement cells from 2 filings",
        "peer_title": None,
        "table_titles": [],
        "chart_titles": {"income": "Income statement (US$ billions)", "margins": "Margins"},
        "notes_label": "Data notes",
        "show_notes": True,
        "derived_tag": "derived",
        "missing_value": "—",
    }


def test_present_report_for_a_peer_comparison_and_an_extracted_table():
    peer = report_text.present_report({
        "compact": True, "headline": [], "series": {}, "notes": [],
        "peer_table": [{"metric": "gross_margin", "values": []}],
        "companies": [{"ticker": "AAPL"}, {"ticker": "MSFT"}],
    })
    assert peer["peer_title"] == "Side by side · latest quarter of each company"
    assert peer["headline_title"] is None and peer["table_titles"] == [] and peer["chart_titles"] == {}
    table = report_text.present_report({
        "compact": True, "headline": [], "series": {},
        "notes": ["Figures in this answer are read from the filing's own tables, verbatim; shares and growth are computed from those cells."],
        "tables": [{"scale": "thousands", "columns": ["2026"], "rows": []}],
    }, answer_text="Headline:\nAmericas led. [1]")
    assert table["table_titles"] == ["Table read from the filing (figures in thousands)"]
    assert table["peer_title"] is None and table["show_notes"] is True


def test_a_synthetic_report_lists_no_facts_table():
    assert report_text.present_report(REPORT, synthetic=True)["facts_summary"] is None
    assert report_text.present_report(None) is None
    assert report_text.present_report("not a report") is None
