"""The report card: headline table, charts, facts table, trust line, and the
words for the new withholding reasons. Built from the report dict alone."""
from __future__ import annotations

from fa import demo_data
from ui import answer_notes, components, report, theme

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
    assert report.format_value(109417e6, "USD") == "$109.4B"
    assert report.format_value(-1.2e9, "USD") == "-$1.2B"
    assert report.format_value(25.5e6, "USD") == "$25.5M"
    assert report.format_value(0.501, "ratio") == "50.1%"
    assert report.format_value(-1.23, "pp") == "-1.2 pp"
    assert report.format_value(1.57, "USD/shares") == "$1.57"
    assert report.format_value(15.0e9, "shares") == "15.00B"
    assert report.format_value(4, "periods") == "4"
    assert report.format_value(None, "USD") == "—"


def test_headline_table_compares_latest_with_the_year_ago_quarter():
    html = report.headline_table_html(REPORT, "answer-1-source")
    assert "Headline · Q3 2026 vs Q3 2025" in html
    assert "<th>Q3 2026</th><th>Q3 2025</th>" in html
    assert "$109.4B" in html and "$94.0B" in html
    assert '<span class="up">▲ 16.4%</span>' in html
    assert '<span class="down">▼ 1.2 pp</span>' in html
    assert 'href="#answer-1-source-f8"' in html and 'href="#answer-1-source-d171"' in html
    assert 'Gross margin <span class="tag">derived</span>' in html
    assert html.count("<tr>") == 4      # header row plus three lines
    assert "—" in html                  # no year-ago EPS in this fixture


def test_charts_follow_the_requested_statements():
    palette = theme.PALETTES["dark"]
    charts = report.report_charts(REPORT, palette)
    assert [title for title, _ in charts] == ["Income statement (US$ billions)", "Margins"]
    income = charts[0][1].to_dict()
    assert income["encoding"]["color"]["field"] == "line"
    assert income["encoding"]["y"]["axis"]["format"] == "$.0f"
    assert charts[1][1].to_dict()["encoding"]["y"]["axis"]["format"] == ".0%"
    everything = report.report_charts({**REPORT, "statements": ["income", "balance", "cash_flow"]}, palette)
    assert [title for title, _ in everything][-1] == "Balance sheet (US$ billions)"


def test_facts_table_lists_every_cell_with_its_filing():
    html = report.sources_table_html(REPORT)
    assert "Facts used · 2 statement cells from 2 filings" in html
    assert "0000320193-25-000073" in html and "10-Q · filed 2025-08-01" in html
    assert 'href="https://www.sec.gov/Archives/edgar/data/320193/000032019325000073/aapl-20250628.htm"' in html
    assert "derived from year-to-date" in html
    assert report.sources_table_html({"sources": []}) == ""


def test_the_answer_card_renders_the_report_before_the_narrative_and_facts_after_sources(monkeypatch):
    rendered = []
    captions = []
    charts = []

    class _Column:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(components.st, "markdown", lambda body, **_kwargs: rendered.append(body))
    monkeypatch.setattr(components.st, "columns", lambda n, **_kwargs: [_Column() for _ in range(n)])
    monkeypatch.setattr(components.st, "caption", lambda text, **_kwargs: captions.append(text))
    monkeypatch.setattr(components.st, "altair_chart", lambda chart, **_kwargs: charts.append(chart))
    components.answer_card({
        "answer": "Headline:\nRevenue for Q3 2026 was $109.4 billion. [F8]\nGross margin was 50.1% in Q3 2026. [D171]",
        "route": "analysis", "tickers": ["AAPL"], "can_rate": False, "report": REPORT,
        "citations": [{"n": "F8", "company": "Apple Inc.", "ticker": "AAPL", "form": "10-Q",
                       "accession": "0000320193-26-000020", "period_end": "2026-06-27",
                       "url": "https://www.sec.gov/x", "snippet": "revenue"},
                      {"n": "D171", "company": "Apple Inc.", "ticker": "AAPL", "form": "derived",
                       "accession": "0000320193-26-000020", "url": "https://www.sec.gov/x",
                       "snippet": "gross margin"}],
    }, index=1)
    assert "fa-report-head" in rendered[0] and "Headline · Q3 2026 vs Q3 2025" in rendered[0]
    assert "Statement analysis of Apple Inc. · 2 facts from 2 filings, every figure checked" in rendered[0]
    assert "fa-report-body" in rendered[1] and 'href="#answer-1-source-d171"' in rendered[1]
    assert captions == ["Income statement (US$ billions)", "Margins"] and len(charts) == 2
    assert rendered[2].startswith('<details class="fa-sources"') and "[D171]" in rendered[2]
    assert rendered[3].startswith('<details class="fa-facts">')


def test_a_failed_report_falls_back_to_the_plain_answer_card(monkeypatch):
    rendered = []
    monkeypatch.setattr(components.st, "markdown", lambda body, **_kwargs: rendered.append(body))
    components.answer_card({"answer": "No report was returned.", "route": "analysis",
                            "verification_failed": True, "error_code": "verification_failed",
                            "report": REPORT, "can_rate": False}, index=0)
    assert len(rendered) == 1 and "fa-report-head" not in rendered[0]


def test_the_trust_line_counts_facts_and_filings_for_a_report():
    result = {"route": "analysis", "report": REPORT,
              "citations": [{"n": "F8", "company": "Apple Inc."}]}
    assert answer_notes.trust_line(result) == (
        "Statement analysis of Apple Inc. · 2 facts from 2 filings, every figure checked")
    without_sources = {"route": "analysis", "report": {},
                       "citations": [{"n": "F8", "company": "Apple Inc.", "accession": "a"},
                                     {"n": "D1", "company": "Apple Inc.", "accession": "a"}]}
    assert answer_notes.trust_line(without_sources) == (
        "Statement analysis of Apple Inc. · 2 facts from 1 filing, every figure checked")


def test_new_withholding_reasons_have_plain_words():
    plain = answer_notes.plain_reason
    assert plain('recommendation language: "Investors should buy"').startswith("a recommendation")
    assert plain("[D3] does not name period Q3 2026") == "the sentence did not name the figure's period"
    assert plain("[D3] does not name line item gross margin") == "the sentence did not name what the figure measures"
    assert plain("$99.9 billion does not match any cited fact") == "a figure did not match the fact it cited"
    assert plain("[D3] could not be recomputed from its inputs").startswith("a computed figure")
    assert plain("a citation line carried no sentence") == "a bare citation line was removed"


def test_derived_markers_become_citation_chips():
    html = components._decorate("Gross margin was 50.1%. [D171]", "answer-2-source")
    assert '<a class="cref" href="#answer-2-source-d171"' in html


def test_demo_mode_answers_an_analysis_question_with_a_report():
    result = demo_data.answer("Analyze Apple's income statement and create an analyst report")
    assert result["route"] == "analysis"
    assert result["report"]["headline"][0]["label"] == "Revenue"
    assert set(result["report"]["series"]) == {"income", "margins"}
    assert "[F1]" in result["answer"] and "[D1]" in result["answer"]
    assert any(c["n"] == "D3" for c in result["citations"])
    assert "Synthetic demo fixture" in result["answer"]
    assert demo_data.answer("What was Apple's revenue last quarter?")["route"] != "analysis"


def test_facts_table_rows_carry_the_anchors_the_chips_link_to():
    html = report.sources_table_html(REPORT, "answer-1-source")
    assert '<tr id="answer-1-source-f5">' in html and '<tr id="answer-1-source-f8">' in html


def test_report_source_cards_show_passages_and_computed_figures_not_cells(monkeypatch):
    rendered = []

    class _Column:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(components.st, "markdown", lambda body, **_kwargs: rendered.append(body))
    monkeypatch.setattr(components.st, "columns", lambda n, **_kwargs: [_Column() for _ in range(n)])
    monkeypatch.setattr(components.st, "caption", lambda text, **_kwargs: None)
    monkeypatch.setattr(components.st, "altair_chart", lambda chart, **_kwargs: None)
    components.answer_card({
        "answer": "Headline:\nRevenue for Q3 2026 was $109.4 billion. [F8] Gross margin was 50.1%. [D171]",
        "route": "analysis", "tickers": ["AAPL"], "can_rate": False, "report": REPORT,
        "citations": [{"n": "F8", "company": "Apple Inc.", "url": "https://www.sec.gov/x", "snippet": "revenue"},
                      {"n": "D171", "company": "Apple Inc.", "url": "https://www.sec.gov/x", "snippet": "margin"}],
    }, index=1)
    sources = next(body for body in rendered if "fa-sources" in body)
    assert "[D171]" in sources and "[F8]" not in sources
    assert "1 passage from" in sources
    assert any('<tr id="answer-1-source-f8">' in body for body in rendered)


def test_sources_are_collapsed_by_default_behind_a_summary_with_the_count(monkeypatch):
    rendered = []
    monkeypatch.setattr(components.st, "markdown", lambda body, **_kwargs: rendered.append(body))
    components.answer_card({
        "answer": "Apple's revenue rose. [1] [2]", "route": "narrative", "tickers": ["AAPL"],
        "can_rate": False,
        "citations": [
            {"n": 1, "company": "Apple Inc.", "ticker": "AAPL", "form": "10-Q", "section": "7",
             "accession": "0000320193-26-000020", "period_end": "2026-06-27",
             "url": "https://www.sec.gov/x", "snippet": "Total net sales increased 16%."},
            {"n": 2, "company": "Apple Inc.", "ticker": "AAPL", "form": "10-K", "section": "1A",
             "accession": "0000320193-25-000073", "period_end": "2025-09-27",
             "url": "https://www.sec.gov/y", "snippet": "Tariffs could affect margins."}],
    }, index=3)
    sources = next(body for body in rendered if "fa-sources" in body)
    assert sources.startswith('<details class="fa-sources"') and "<details class=\"fa-sources\" open" not in sources
    assert "<summary" in sources and "Sources · 2 passages from 2 filings" in sources
    # The citation anchors the chips jump to are still inside the block.
    assert 'id="answer-3-source-1"' in sources and 'id="answer-3-source-2"' in sources
