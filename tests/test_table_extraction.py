"""A segment or non-GAAP question reads the filing's own tables: every cell
a verbatim fact, shares and growth computed from them, one finding per
table, the answer on the report path with its verifier, and the table on
the card."""
from __future__ import annotations

from fa import analytics, graph, tables
from fa.present import answer_notes, report_text

APPLE_BLOCK = {"n": 2, "accession": "0000320193-25-000079", "form": "10-K", "cik": 320193, "ticker": "AAPL",
               "company": "Apple Inc.", "period_end": "2025-09-27", "url": "https://www.sec.gov/x",
               "header": "Apple Inc. | 10-K (period ended 2025-09-27, FY2025) | 8: Financial Statements",
               "text": """The following tables show information by reportable segment for 2025, 2024 and 2023 (in millions):

2025 | 2025 | 2025 | 2025 | 2025 | 2025
Americas | Europe | Greater China | Japan | Rest of Asia Pacific | Corporate | Total
Net sales | 178,353 | 111,032 | 64,377 | 28,703 | 33,696 | — | 416,161
Cost of sales | ( 95,699 ) | ( 58,617 ) | ( 35,141 ) | ( 13,779 ) | ( 17,724 ) | — | ( 220,960 )
Operating income/(loss) | 72,480 | 47,739 | 26,917 | 13,955 | 14,586 | ( 42,627 ) | 133,050
"""}
COMPANY = {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193}
ANALYSIS = {"route": "narrative", "tickers": ["AAPL"], "ciks": [320193], "company_names": ["Apple Inc."],
            "fiscal_year_end_months": {"AAPL": 9}, "extract_table": "segments", "forms": [], "search_queries": []}


def test_extract_builds_facts_shares_and_a_finding_from_a_segment_table():
    found = tables.extract([APPLE_BLOCK], COMPANY, 9, "segments")
    assert found is not None and len(found["tables"]) == 1
    facts = found["facts"]
    americas = next(f for f in facts if f["label"] == "Net sales" and f["column"] == "Americas")
    assert americas["value"] == 178353e6 and americas["period_label"] == "FY2025" and americas["source_quote"] == "178,353"
    shares = [d for d in found["derived"] if d["kind"] == "share"]
    americas_share = next(d for d in shares if d["label"] == "Americas share of net sales")
    assert abs(americas_share["value"] - 178353 / 416161) < 1e-9
    values = {f["evidence_id"]: f["value"] for f in facts}
    values.update({d["evidence_id"]: d["value"] for d in found["derived"]})
    for d in found["derived"]:
        assert analytics.recompute(d, values) is not None and abs(analytics.recompute(d, values) - d["value"]) < 1e-9
    assert found["findings"][0]["key"].startswith("table_2") and "Americas" in found["findings"][0]["claim"]
    assert "of the total" in found["findings"][0]["claim"]
    assert found["headings"] == ["Headline", "What the segments show", "What the filing says", "Data notes"]


def test_the_table_claims_bind_under_the_report_verifier():
    found = tables.extract([APPLE_BLOCK], COMPANY, 9, "segments")
    payload = {"per_company": [{"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193, "results": found["facts"]}],
               "derived": found["derived"]}
    evidence, values, require_company = graph._analysis_evidence(payload)
    assert require_company is False
    for finding in found["findings"]:
        for match in graph._sentence_matches(finding["claim"]):
            sentence = match.group(0).strip()
            if sentence:
                problems = graph._analysis_sentence_problems(sentence, evidence, values, [APPLE_BLOCK], False,
                                                            latest_label="FY2025")
                assert not problems, (sentence, problems)
                assert len(graph._analysis_claims(sentence)) <= 2


def test_the_generate_step_moves_a_table_question_onto_the_report_path(monkeypatch):
    state = {"analysis": ANALYSIS, "blocks": [APPLE_BLOCK], "standalone_question": "Break down Apple's revenue by segment",
             "history": [], "retries": 0, "draft_quotes": {}, "draft_figures": {}}
    step = graph._extract_tables_step(state)
    assert step is not None and step["analysis"]["route"] == "analysis" and step["report"]["tables"]
    assert step["facts_payload"]["frame"]["key"] == "extracted_table"
    captured = {}

    class Model:
        def bind(self, **kwargs):
            return self

        def invoke(self, messages):
            captured["user"] = messages[1]["content"]
            return type("R", (), {"content": "Headline:\nThe Americas carried the most sales. [F1]"})()

    monkeypatch.setattr(graph, "_model", lambda fast=False, output_tokens=None, timeout=None: Model())
    out = graph.generate(state)
    assert out["analysis"]["route"] == "analysis" and out["facts_payload"]["findings"] and out["report"]["compact"] is True
    assert "TABLE read verbatim from CONTEXT [2]" in captured["user"] and "Net sales: 178,353" in captured["user"]
    assert "FINDINGS (ranked" in captured["user"]


def test_no_table_in_the_passages_leaves_the_prose_path_alone():
    state = {"analysis": ANALYSIS, "blocks": [{**APPLE_BLOCK, "text": "No tables here, only prose about segments."}],
             "standalone_question": "q", "history": []}
    assert graph._extract_tables_step(state) is None


def test_table_questions_are_routed_and_presented():
    assert tables.table_kind("Break down Apple's revenue by segment") == "segments"
    found = tables.extract([APPLE_BLOCK], COMPANY, 9, "segments")
    report = {"company": "Apple Inc.", "frame": found["frame"], "tables": found["tables"], "fact_count": len(found["facts"]),
              "sources": []}
    assert report_text.table_titles(report) == ["Table read from the filing (figures in millions)"]
    (table,) = report["tables"]
    assert "Americas" in table["columns"]
    net_sales = next(row for row in table["rows"] if row["label"] == "Net sales")
    assert net_sales["cells"][table["columns"].index("Americas")] == "178,353"
    line = answer_notes.trust_line({"route": "analysis", "tickers": ["AAPL"], "report": report})
    assert line.startswith("Read from Apple Inc.'s own filing tables")


def test_the_prompt_puts_each_cells_marker_beside_it(monkeypatch):
    state = {"analysis": ANALYSIS, "blocks": [APPLE_BLOCK], "standalone_question": "Break down Apple's revenue by segment",
             "history": []}
    step = graph._extract_tables_step(state)
    text = graph._analysis_facts_for_prompt(step["facts_payload"], [APPLE_BLOCK])
    assert "Net sales: 178,353 [F1] | 111,032 [F2]" in text
    assert "never with the passage number" in text


def test_a_stray_comma_is_not_a_figure():
    assert graph._claim_value("$ ,") is None
    assert graph._claim_value("(") is None
    assert graph._claim_value("$1,234.5 million") == 1234.5e6
