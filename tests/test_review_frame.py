"""An analytical review is a question type of its own: detected from the
user's words, answered under the review frame with its boundary stated,
read against the auditor's report and the controls item, and graded with
the same plan the statement node makes."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import analytics, findings, graph, review, statements
from fa.present import answer_notes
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


@pytest.mark.parametrize("question", [
    "Do Apple's financial statements tie out? Run an analytical review of the numbers the way an auditor would",
    "Are there any accounting red flags in Amazon's filings?",
    "What is the quality of Microsoft's earnings?",
    "What did Alphabet's auditor flag as critical audit matters?",
    "Do NVIDIA's numbers add up?",
])
def test_review_questions_are_recognised(question):
    assert review.is_review_question(question)
    assert graph.question_type(question) == "analytical_review"
    assert graph.analysis_intent(question)
    assert findings.frame_for(question).key == "analytical_review"


def test_ordinary_analysis_questions_are_not_reviews():
    for question in ("How strong is Apple's balance sheet?", "Analyze Apple's income statement",
                     "why did operating cash flow drop from 3.5B to 720M?"):
        assert not review.is_review_question(question), question


def test_the_statement_node_answers_a_review_with_its_boundary_stated(monkeypatch, rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    # Explicit legacy fixture mode; live loading always supplies a map.
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    monkeypatch.setattr(statements, "fetch_rows", lambda conn, cik, concepts, **kwargs: list(rows))
    out = graph.statement_analysis({
        "standalone_question": "Do Apple's financial statements tie out? Review the numbers like an auditor would",
        "question": "do the numbers tie out?", "history": [],
        "analysis": {"route": "analysis", "tickers": ["AAPL"], "ciks": [320193], "company_names": ["Apple Inc."],
                     "forms": [], "fiscal_year_end_months": {"AAPL": 9}, "search_queries": []}})
    report, payload, analysis = out["report"], out["facts_payload"], out["analysis"]
    assert report["frame"]["key"] == "analytical_review" and report["review"] is True
    assert payload["notes"][0] == review.DISCLAIMER
    keys = [f["key"] for f in payload["findings"]]
    assert {"articulation", "cash_quality", "working_capital_cycle", "manipulation_screen"} <= set(keys)
    assert payload["headings"][:2] == ["Headline", "Do the statements tie?"]
    assert "What did the auditor and management flag?" in payload["headings"]
    assert "What the filings flag" not in payload["headings"]
    assert "8" in analysis["target_sections"] and "9A" in analysis["target_sections"]
    assert "critical audit matters" in analysis["search_queries"][0]
    assert analysis["question_type"] == "analytical_review"
    text = graph._analysis_facts_for_prompt(payload, [])
    assert "reading (how to take this indicator):" in text
    assert 'SECTION NOTE for "What did the auditor and management flag?:"' in text
    assert review.DISCLAIMER in text


def test_every_review_claim_binds_under_the_verifier(rows):
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    numbered = statements.number_cells(tables)
    analysis = analytics.analyze(tables, review=True)
    report = findings.build(tables, analysis.derived, findings.FRAMES["analytical_review"])
    results = [graph._analysis_fact(entry, "AAPL", "Apple Inc.", 320193, 9) for entry in numbered]
    for fact in analysis.derived:
        fact.update({"ticker": "AAPL", "company": "Apple Inc.", "cik": 320193, "tier": 1})
    evidence, values, _multi = graph._analysis_evidence(
        {"per_company": [{"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193, "results": results}],
         "derived": analysis.derived})
    assert [f.key for f in report.findings][:1] == ["articulation"] or "articulation" in [f.key for f in report.findings]
    for finding in report.findings:
        assert finding.reading, finding.key
        for match in graph._sentence_matches(finding.claim):
            sentence = match.group(0).strip()
            if sentence:
                problems = graph._analysis_sentence_problems(sentence, evidence, values, [], False,
                                                            latest_label="Q3 2026")
                assert not problems, (finding.key, sentence, problems)
                assert len(graph._analysis_claims(sentence)) <= 2, (finding.key, sentence)


def test_the_grader_plans_the_review_the_way_the_node_does(rows):
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    statements.number_cells(tables)
    question = "Are there any accounting red flags in Apple's filings?"
    scope = graph.analysis_scope(question)
    plan = graph.analysis_plan(question, question, {}, tables, scope)
    assert plan["review"] is True and plan["frame"].key == "analytical_review" and plan["change"] is None
    plan = graph.analysis_plan("How strong is Apple's balance sheet?", "", {}, tables,
                               graph.analysis_scope("How strong is Apple's balance sheet?"))
    assert plan["review"] is False and plan["frame"].key == "balance_sheet"


def test_the_trust_line_names_the_review_and_its_boundary():
    result = {"route": "analysis", "tickers": ["AAPL"],
              "report": {"company": "Apple Inc.", "frame": {"key": "analytical_review"},
                         "sources": [{"evidence_id": "F1", "accession": "a"}, {"evidence_id": "F2", "accession": "b"}],
                         "fact_count": 2, "filing_count": 2}}
    line = answer_notes.trust_line(result)
    assert line.startswith("Analytical review of Apple Inc.'s filed statements · not an audit")
