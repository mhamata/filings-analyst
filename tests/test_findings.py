"""Findings turn the derived-fact table into ranked observations under the
questions a request is answered by. The Apple fixture supplies the numbers;
every claim a finding writes must bind under the report verifier exactly
as a model's sentence would, since the model is invited to paraphrase it."""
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
    payload = {"per_company": [{"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193,
                                "results": results}], "derived": analysis.derived}
    evidence, values, _multi = graph._analysis_evidence(payload)
    return tables, analysis, evidence, values


@pytest.mark.parametrize("question, frame", [
    ("How strong is AAPL's balance sheet?", "balance_sheet"),
    ("can you analyze apples income statment for me and create and analyst report", "income_statement"),
    ("How has Microsoft's gross margin changed over the last eight quarters?", "margins"),
    ("Analyze NVIDIA's cash flow statement: how has its cash generation trended?", "cash_flow"),
    ("Give me an analyst report on Apple's financial statements", "full"),
    ("Show me Alphabet's five-year revenue growth", "growth"),
    ("How leveraged is Ford?", "balance_sheet"),
])
def test_the_frame_follows_the_question(question, frame):
    assert findings.frame_for(question).key == frame


def test_the_scope_decides_when_the_words_do_not():
    assert findings.frame_for("Walk me through the last eight quarters", ["balance"]).key == "balance_sheet"
    assert findings.frame_for("Walk me through the last eight quarters", ["income"]).key == "income_statement"
    assert findings.frame_for("Walk me through the last eight quarters", ["income", "balance"]).key == "full"


def test_a_balance_sheet_report_leads_with_coverage_and_explains_leverage(apple):
    tables, analysis, _evidence, _values = apple
    report = findings.build(tables, analysis.derived, findings.FRAMES["balance_sheet"])
    assert report.headings()[0] == "Headline"
    assert report.headings()[1] == "Can it cover its debt?"
    assert report.headings()[-2:] == ["What the filings flag", "Data notes"]
    keys = [finding.key for finding in report.findings]
    assert keys[:2] == ["debt_coverage", "net_position"] or keys[:2] == ["net_position", "debt_coverage"]
    net = next(finding for finding in report.findings if finding.key == "net_position")
    assert "net debt of $21.9 billion" in net.claim and "times total debt" in net.claim
    leverage = next(finding for finding in report.findings if finding.key == "leverage")
    assert "Share repurchases over the four quarters" in leverage.claim
    assert "Other movements in equity" in leverage.claim
    assert len(report.findings) <= findings.MAX_FINDINGS


def test_findings_are_ranked_by_the_frame_not_by_the_table(apple):
    tables, analysis, _evidence, _values = apple
    balance = findings.build(tables, analysis.derived, findings.FRAMES["balance_sheet"])
    income = findings.build(tables, analysis.derived, findings.FRAMES["income_statement"])
    assert balance.findings[0].family == "solvency"
    assert income.findings[0].family in ("growth", "profitability")
    assert income.headings()[1] == "Is it growing?"
    assert not any(finding.key == "net_position" for finding in income.findings)


def test_a_focus_metric_lifts_its_finding(apple):
    tables, analysis, _evidence, _values = apple
    plain = findings.build(tables, analysis.derived, findings.FRAMES["balance_sheet"])
    focused = findings.build(tables, analysis.derived, findings.FRAMES["balance_sheet"],
                             focus_metrics=["current_ratio"])
    plain_liquidity = next(f for f in plain.findings if f.key == "liquidity")
    focused_liquidity = next(f for f in focused.findings if f.key == "liquidity")
    assert focused_liquidity.salience > plain_liquidity.salience + 0.9


def test_every_claim_binds_under_the_report_verifier(apple):
    tables, analysis, evidence, values = apple
    for frame in findings.FRAMES.values():
        report = findings.build(tables, analysis.derived, frame)
        for finding in report.findings:
            for match in graph._sentence_matches(finding.claim):
                sentence = match.group(0).strip()
                if not sentence:
                    continue
                problems = graph._analysis_sentence_problems(
                    sentence, evidence, values, blocks=[], require_company=False)
                assert not problems, (finding.key, sentence, problems)


def test_every_marker_in_a_claim_is_listed_as_its_evidence(apple):
    tables, analysis, _evidence, _values = apple
    report = findings.build(tables, analysis.derived, findings.FRAMES["full"])
    for finding in report.findings:
        cited = {m.group(1).upper() for m in graph._EVIDENCE_MARKER_RE.finditer(finding.claim)}
        assert cited <= set(finding.evidence), finding.key


def test_magnitude_reads_the_latest_move_against_the_companys_own_history():
    assert findings._magnitude(0.10, [0.9, 1.0, 1.1, 1.0]) == pytest.approx(1.0)
    assert findings._magnitude(0.40, [0.9, 1.0, 1.1, 1.0]) == pytest.approx(2.0)
    assert findings._magnitude(None, [1.0, 2.0]) == 0.5


def test_passages_are_matched_to_findings_by_their_topics():
    blocks = [
        {"n": 1, "text": "Total net sales increased 16% driven by iPhone demand and pricing."},
        {"n": 2, "text": "The Company believes its liquidity, term debt and commercial paper program are sufficient."},
        {"n": 3, "text": "Risk factors: tariffs could affect gross margin."},
    ]
    report_findings = [
        {"key": "net_position", "topics": ["liquidity", "commercial paper", "term debt"]},
        {"key": "growth", "topics": ["net sales", "demand", "pricing"]},
        {"key": "seasonality", "topics": ["holiday"]},
    ]
    matched = findings.match_passages(report_findings, blocks)
    assert matched["net_position"] == [2]
    assert matched["growth"] == [1]
    assert matched["seasonality"] == []
