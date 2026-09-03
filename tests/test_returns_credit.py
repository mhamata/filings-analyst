"""Returns on capital, the credit view of the debt, and capital allocation
as recomputable facts and findings, plus the bank pack."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import analytics, findings, graph, statements
from fa.statements import Horizon

FIXTURE = Path(__file__).parent / "fixtures" / "apple_facts.json"


def _iso(value):
    return date.fromisoformat(value) if value else None


@pytest.fixture(scope="module")
def apple():
    rows = [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    numbered = statements.number_cells(tables)
    analysis = analytics.analyze(tables)
    results = [graph._analysis_fact(entry, "AAPL", "Apple Inc.", 320193, 9) for entry in numbered]
    for fact in analysis.derived:
        fact.update({"ticker": "AAPL", "company": "Apple Inc.", "cik": 320193, "tier": 1})
    evidence, values, _multi = graph._analysis_evidence(
        {"per_company": [{"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193, "results": results}],
         "derived": analysis.derived})
    return tables, analysis, evidence, values


def _fact(analysis, key, label="Q3 2026"):
    return next((f for f in analysis.derived if f["key"] == key and f["period_label"] == label), None)


def test_return_on_equity_decomposes_exactly_by_dupont(apple):
    _tables, analysis, _evidence, _values = apple
    roe, dupont = _fact(analysis, "roe"), _fact(analysis, "dupont_roe")
    assert roe["value"] == pytest.approx(dupont["value"])
    margin, turnover, multiplier = (_fact(analysis, k) for k in ("net_margin_period", "asset_turnover", "equity_multiplier"))
    assert dupont["value"] == pytest.approx(margin["value"] * turnover["value"] * multiplier["value"])
    assert turnover["display"] == "multiple" and multiplier["display"] == "multiple"
    assert "trailing four quarters" in roe["formula"]
    assert _fact(analysis, "roe", "FY2025") is not None and "fiscal year" in _fact(analysis, "roe", "FY2025")["formula"]


def test_credit_and_allocation_facts_recompute(apple):
    _tables, analysis, _evidence, values = apple
    for key in ("ebitda", "debt_to_ebitda", "net_debt_to_ebitda", "reinvestment_rate", "capex_to_ocf",
                "dividend_coverage", "roic", "roa"):
        fact = _fact(analysis, key)
        assert fact is not None, key
        assert analytics.recompute(fact, values) == pytest.approx(fact["value"]), key
    ebitda, oi, da = _fact(analysis, "ebitda"), _fact(analysis, "operating_income_ttm"), _fact(analysis, "depreciation_amortization_ttm")
    assert ebitda["value"] == pytest.approx(oi["value"] + da["value"])


def test_the_frames_carry_the_new_questions(apple):
    tables, analysis, _evidence, _values = apple
    income = findings.build(tables, analysis.derived, findings.FRAMES["income_statement"])
    assert "What returns does it earn on its capital?" in income.headings()
    assert any(f.key == "returns" for f in income.findings)
    cash = findings.build(tables, analysis.derived, findings.FRAMES["cash_flow"])
    assert "Is it reinvesting or returning?" in cash.headings()
    assert any(f.key == "capital_allocation" for f in cash.findings)
    balance = findings.build(tables, analysis.derived, findings.FRAMES["balance_sheet"])
    # Credit shares the coverage question and yields to the cash coverage
    # findings when the report is trimmed; the question itself stays.
    assert balance.headings()[1] == "Can it cover its debt?"


def test_the_new_claims_bind_under_the_verifier(apple):
    tables, analysis, evidence, values = apple
    facts = findings._Facts(tables, analysis.derived)
    for key in ("returns", "credit", "capital_allocation"):
        finding = findings.BUILDERS[key](facts, "Q3 2026")
        assert finding is not None and finding.claim, key
        for match in graph._sentence_matches(finding.claim):
            sentence = match.group(0).strip()
            if sentence:
                problems = graph._analysis_sentence_problems(sentence, evidence, values, [], False,
                                                            latest_label="Q3 2026")
                assert not problems, (key, sentence, problems)
                assert len(graph._analysis_claims(sentence)) <= 2, (key, sentence)


def test_the_bank_pack_appears_only_when_the_lines_exist(apple):
    tables, analysis, _evidence, _values = apple
    assert _fact(analysis, "efficiency_ratio") is None
    report = findings.build(tables, analysis.derived, findings.FRAMES["income_statement"])
    assert not any(f.key == "bank_efficiency" for f in report.findings)
