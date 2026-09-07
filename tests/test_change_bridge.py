"""A why-did-it-change question gets a bridge, not a report: the two periods
are read from the figures the user quotes, the change is decomposed into
the statement's own components as checked facts, the frame is one section
plus management's account, and retrieval reads the filing that covers the
later period."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import analytics, bridge, findings, graph, statements
from fa.statements import Horizon

FIXTURE = Path(__file__).parent / "fixtures" / "apple_facts.json"


def _iso(value):
    return date.fromisoformat(value) if value else None


class _Conn:
    def close(self):
        return None


@pytest.fixture(scope="module")
def rows():
    return [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]


@pytest.fixture(scope="module")
def tables(rows):
    built = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
             for statement in statements.STATEMENTS}
    statements.number_cells(built)
    return built


def test_amounts_in_a_question_are_read_with_their_scale():
    assert bridge.amounts_in("dropped from 3.5B in 2025 to 720 Mill in 2026") == [3.5e9, 720e6]
    assert bridge.amounts_in("from $94.0 billion to $109.4 billion") == [94.0e9, 109.4e9]
    assert bridge.amounts_in("why did margins fall") == []


def test_quoted_figures_name_the_periods_without_a_date(tables):
    grid = analytics._Grid(tables)
    now, then = grid.value("operating_cash_flow", "Q3 2026"), grid.value("operating_cash_flow", "Q3 2025")
    question = (f"why did operating cash flow drop from {then / 1e9:.1f}B to "
                f"{now / 1e9:.1f}B?")
    assert bridge.change_periods(question, grid, "operating_cash_flow") == ("Q3 2025", "Q3 2026")


def test_explicit_labels_then_defaults_pick_the_periods(tables):
    grid = analytics._Grid(tables)
    assert bridge.change_periods("why did revenue fall between Q1 2026 and Q2 2026?", grid, "revenue") == ("Q1 2026", "Q2 2026")
    assert bridge.change_periods("why did revenue change from 2024 to 2025?", grid, "revenue") == ("FY2024", "FY2025")
    assert bridge.change_periods("why did revenue move?", grid, "revenue") == ("Q3 2025", "Q3 2026")


def test_bridge_facts_recompute_and_the_residual_closes_the_change(tables):
    analysis = analytics.analyze(tables, change=("operating_cash_flow", "Q3 2025", "Q3 2026"))
    values = {}
    for table in tables.values():
        for line in table["lines"]:
            for cell in line["cells"].values():
                if cell is not None:
                    values[cell["evidence_id"]] = cell["value"]
    values.update({fact["evidence_id"]: fact["value"] for fact in analysis.derived})
    change = next(f for f in analysis.derived if f["key"] == "operating_cash_flow_change")
    parts = [f for f in analysis.derived if f["key"].endswith("_bridge") and f["period_label"] == "Q3 2026"]
    other = next(f for f in analysis.derived if f["key"] == "operating_cash_flow_bridge_other")
    assert parts, "the fixture tags net income, D&A, and share-based compensation at least"
    assert change["value"] + 0 == pytest.approx(sum(f["value"] for f in parts) + other["value"])
    for fact in [change, other] + parts:
        assert analytics.recompute(fact, values) == pytest.approx(fact["value"]), fact["key"]
    net_income = next(f for f in parts if f["key"] == "net_income_bridge")
    assert net_income["params"]["sign"] == 1 and net_income["op"] == "signed_diff"


def test_the_explain_change_frame_yields_one_bridge_finding_that_binds(tables):
    change = ("operating_cash_flow", "Q3 2025", "Q3 2026")
    analysis = analytics.analyze(tables, change=change)
    report = findings.build(tables, analysis.derived, findings.FRAMES["explain_change"], change=change)
    assert [f.key for f in report.findings] == ["bridge"]
    # A change question answers one thing; the risk flags belong to the report.
    assert report.headings() == ["Headline", "What moved it", "What the filing says", "Data notes"]
    finding = report.findings[0]
    assert "from Q3 2025 to Q3 2026" in finding.claim and "Other items" in finding.claim
    numbered = statements.number_cells(tables)
    results = [graph._analysis_fact(entry, "AAPL", "Apple Inc.", 320193, 9) for entry in numbered]
    for fact in analysis.derived:
        fact.update({"ticker": "AAPL", "company": "Apple Inc.", "cik": 320193, "tier": 1})
    evidence, values, _multi = graph._analysis_evidence(
        {"per_company": [{"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193, "results": results}],
         "derived": analysis.derived})
    for match in graph._sentence_matches(finding.claim):
        sentence = match.group(0).strip()
        if sentence:
            problems = graph._analysis_sentence_problems(sentence, evidence, values, [], False,
                                                        latest_label="Q3 2026")
            assert not problems, (sentence, problems)
            assert len(graph._analysis_claims(sentence)) <= 2


@pytest.mark.parametrize("question, expected", [
    ("can you tell me why Operating cash flow dropped from 3.5B in 2025 to 720 Mill in 2026? what was the reason for the drop?", "explain_change"),
    ("Why did Apple's gross margin widen this year?", None),          # a ratio without a bridge line named -> gross_profit? margin maps to gross_profit
    ("How strong is Robinhood's balance sheet?", None),
    ("What was Apple's revenue last quarter?", None),
    ("What drove the decline in net income in 2025?", "explain_change"),
])
def test_question_type_recognises_change_explanations(question, expected):
    got = graph.question_type(question)
    if question.startswith("Why did Apple's gross margin"):
        assert got in (None, "explain_change")
    else:
        assert got == expected
    if expected == "explain_change":
        assert graph.analysis_intent(question)


def test_the_statement_node_answers_a_change_question_with_a_compact_bridge(monkeypatch, rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    # These legacy report fixtures intentionally retain their synthetic calendar.
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows", lambda conn, cik, concepts, **kwargs: list(rows))
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    statements.number_cells(tables)
    grid = analytics._Grid(tables)
    now, then = grid.value("operating_cash_flow", "Q3 2026"), grid.value("operating_cash_flow", "Q3 2025")
    question = (f"can you tell me why operating cash flow went from {then / 1e9:.1f}B to {now / 1e9:.1f}B? "
                f"what was the reason?")
    out = graph.statement_analysis({"standalone_question": question, "history": [],
                                    "analysis": {"route": "analysis", "tickers": ["AAPL"], "ciks": [320193],
                                                 "company_names": ["Apple Inc."],
                                                 "fiscal_year_end_months": {"AAPL": 9}, "forms": [],
                                                 "search_queries": []}})
    report, analysis = out["report"], out["analysis"]
    assert report["frame"]["key"] == "explain_change" and report["compact"] is True
    assert report["focus_chart"] == "operating_cash_flow"
    assert report["change"] == {"line": "operating_cash_flow", "earlier": "Q3 2025", "later": "Q3 2026"}
    assert analysis["period_end"] == "2026-06-27" and analysis["latest"] is False
    assert "net cash from operating activities" in analysis["search_queries"][0]
    payload = out["facts_payload"]
    assert [f["key"] for f in payload["findings"]] == ["bridge"]
    assert payload["headings"][:3] == ["Headline", "What moved it", "What the filing says"]
    text = graph._analysis_facts_for_prompt(payload, [])
    assert "1. What moved net cash from operating activities" in text


def test_a_focus_chart_draws_the_one_line_the_question_asks_about():
    from fa.present import report_text
    report = {"statements": ["cash_flow"], "series": {
        "cash_flow": {"periods": ["Q2 2026", "Q3 2026"], "lines": [
            {"key": "operating_cash_flow", "label": "Net cash from operating activities", "unit": "USD",
             "values": [1.0e9, 2.0e9]},
            {"key": "capex", "label": "Capital expenditures", "unit": "USD", "values": [0.5e9, 0.4e9]}]},
        "income": {"periods": ["Q2 2026", "Q3 2026"], "lines": [
            {"key": "revenue", "label": "Revenue", "unit": "USD", "values": [3.0e9, 4.0e9]}]}}}
    focused = {**report, "focus_chart": "operating_cash_flow"}
    assert report_text.chart_titles(focused) == {"cash_flow": "Cash flow (US$ billions)"}
    (block,) = report_text.focus_series(report, "operating_cash_flow").values()
    assert [line["key"] for line in block["lines"]] == ["operating_cash_flow"]


def test_a_period_end_outranks_the_analyzers_form_guess(monkeypatch):
    calls = []

    def fake_resolve(ciks, forms, period_end):
        calls.append(list(forms))
        return None if forms else graph._ResolvedAccessions(["0001783879-26-000114"])

    monkeypatch.setattr(graph, "_resolve_by_period_end", fake_resolve)
    resolved = graph._resolve_filing_accessions({"ciks": [1783879], "tickers": ["HOOD"], "forms": ["10-K"],
                                                 "period_end": "2026-06-30", "latest": False})
    assert list(resolved) == ["0001783879-26-000114"]
    assert calls == [["10-K"], []]


def test_a_change_question_reads_either_periodic_report(monkeypatch, rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows", lambda conn, cik, concepts, **kwargs: list(rows))
    out = graph.statement_analysis({"standalone_question": "why did net income fall from Q1 2026 to Q2 2026?",
                                    "history": [],
                                    "analysis": {"route": "analysis", "tickers": ["AAPL"], "ciks": [320193],
                                                 "company_names": ["Apple Inc."], "forms": ["10-K"],
                                                 "fiscal_year_end_months": {"AAPL": 9}, "search_queries": []}})
    assert out["analysis"]["forms"] == ["10-K", "10-Q"] and out["analysis"]["period_end"] == "2026-03-28"


def test_why_a_line_without_components_moved_is_prose_not_a_report():
    assert graph.question_type("Why did Apple's revenue fall last quarter?") == "explain_move"
    assert not graph.analysis_intent("Why did Apple's revenue fall last quarter?")
    assert graph.question_type("Why did Apple's net income fall last quarter?") == "explain_change"


def test_margin_moves_read_as_change_questions():
    assert graph.question_type("Why did Apple's gross margin widen in Q3 2026 compared with a year earlier?") == "explain_change"
    assert graph.question_type("What explains the compression in Microsoft's operating margin?") == "explain_change"


def test_the_users_own_words_decide_the_change_type_when_the_rewrite_drops_them(monkeypatch, rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows", lambda conn, cik, concepts, **kwargs: list(rows))
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    statements.number_cells(tables)
    grid = analytics._Grid(tables)
    now, then = grid.value("operating_cash_flow", "Q3 2026"), grid.value("operating_cash_flow", "Q3 2025")
    raw = f"why did it drop from {then / 1e9:.1f}B to {now / 1e9:.1f}B?"
    # The rewrite kept the company and the line but lost the cues and figures.
    standalone = "How did Apple's operating cash flow compare in the latest quarter?"
    out = graph.statement_analysis({"standalone_question": standalone, "question": raw, "history": [],
                                    "analysis": {"route": "analysis", "tickers": ["AAPL"], "ciks": [320193],
                                                 "company_names": ["Apple Inc."], "forms": [],
                                                 "fiscal_year_end_months": {"AAPL": 9}, "search_queries": []}})
    assert out["report"]["frame"]["key"] == "explain_change"
    assert out["report"]["change"] == {"line": "operating_cash_flow", "earlier": "Q3 2025", "later": "Q3 2026"}


def test_a_change_question_widens_a_one_quarter_horizon(monkeypatch, rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows", lambda conn, cik, concepts, **kwargs: list(rows))
    out = graph.statement_analysis({
        "standalone_question": "Why did Apple's net income change from a year earlier in the latest quarter?",
        "question": "why did net income change from a year earlier in the latest quarter?", "history": [],
        "analysis": {"route": "analysis", "tickers": ["AAPL"], "ciks": [320193], "company_names": ["Apple Inc."],
                     "forms": [], "fiscal_year_end_months": {"AAPL": 9}, "search_queries": [],
                     "horizon_quarters": 1, "horizon_years": None}})
    assert out["report"]["frame"]["key"] == "explain_change"
    assert out["report"]["change"] == {"line": "net_income", "earlier": "Q3 2025", "later": "Q3 2026"}
    assert out["report"]["horizon"] == {"quarters": 8, "years": 5}


def test_a_reported_fiscal_quarter_is_not_a_future_period(monkeypatch):
    from datetime import date as real_date

    class _Today(real_date):
        @classmethod
        def today(cls):
            return real_date(2026, 9, 3)

    monkeypatch.setattr(graph, "date", _Today)
    # Apple's fiscal Q3 2026 ended in June 2026; on the calendar Q3 2026 is the current quarter.
    assert graph._question_requests_future_period("Why did Apple's gross margin widen in Q3 2026?", {"AAPL": 9}) is False
    assert graph._question_requests_future_period("Why did gross margin widen in Q3 2026?") is True
    # NVIDIA's fiscal Q2 2027 ended in July 2026; its Q3 2027 has not.
    assert graph._question_requests_future_period("NVIDIA net income in Q2 2027", {"NVDA": 1}) is False
    assert graph._question_requests_future_period("NVIDIA net income in Q3 2027", {"NVDA": 1}) is True
    # Apple's Q4 2026 ends in September 2026 and is still open.
    assert graph._question_requests_future_period("Apple revenue in Q4 2026", {"AAPL": 9}) is True
    assert graph._fiscal_quarter_end(9, 2026, 3) == real_date(2026, 6, 30)
    assert graph._fiscal_quarter_end(1, 2027, 2) == real_date(2026, 7, 31)
