"""Two companies read side by side: disjoint fact ids, one finding per
peer question, every sentence naming its company and period, and a
comparison table in the report card."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import graph, peers, statements
from fa.present import answer_notes, report_text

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


def _two_companies(monkeypatch, rows):
    monkeypatch.setattr(graph.db, "connect", _Conn)
    # Explicit legacy fixture mode; the second company is a scaled sample.
    monkeypatch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
    # The same statements for two filers, scaled for the second so the
    # measures differ; the ids and companies must stay apart.
    def fetch(conn, cik, concepts, **kwargs):
        scale = 1.0 if cik == 320193 else 0.5
        return [{**row, "val": row["val"] * (scale if row["unit"] == "USD" else 1.0)} for row in rows]
    monkeypatch.setattr(statements, "fetch_rows", fetch)
    return graph.statement_analysis({
        "standalone_question": "Compare Apple's and Microsoft's balance sheets and margins",
        "question": "compare apple and microsoft balance sheets and margins", "history": [],
        "analysis": {"route": "analysis", "tickers": ["AAPL", "MSFT"], "ciks": [320193, 789019],
                     "company_names": ["Apple Inc.", "Microsoft Corporation"], "forms": [],
                     "fiscal_year_end_months": {"AAPL": 9, "MSFT": 9}, "search_queries": []}})


def test_peer_questions_are_recognised_and_value_questions_are_not():
    assert peers.is_peer_question("Compare Apple's and Microsoft's balance sheets", 2)
    assert peers.is_peer_question("How does Amazon's profitability stack up against Alphabet's?", 2)
    assert not peers.is_peer_question("What was revenue for Apple and Microsoft last quarter?", 2)
    assert not peers.is_peer_question("Compare Apple's balance sheet over time", 1)
    analysis = {"tickers": ["AAPL", "MSFT"]}
    assert graph.question_type("Compare Apple's and Microsoft's margins", analysis) == "peer_comparison"
    assert graph.question_type("How strong is Apple's balance sheet?", {"tickers": ["AAPL"]}) is None


def test_two_companies_get_disjoint_ids_and_one_finding_per_peer_question(monkeypatch, rows):
    out = _two_companies(monkeypatch, rows)
    payload, report = out["facts_payload"], out["report"]
    assert len(payload["per_company"]) == 2
    ids = [r["evidence_id"] for company in payload["per_company"] for r in company["results"]]
    assert len(ids) == len(set(ids))
    derived_ids = [f["evidence_id"] for f in payload["derived"]]
    assert len(derived_ids) == len(set(derived_ids))
    assert {f["key"] for f in payload["findings"]} >= {"peer_growth", "peer_margins", "peer_leverage", "peer_cash"}
    assert payload["headings"][1] == "Who is growing faster?"
    assert report["peer_table"] and report["compact"] is True and report["frame"]["key"] == "peer_comparison"
    assert [c["ticker"] for c in report["companies"]] == ["AAPL", "MSFT"]
    assert out["analysis"]["question_type"] == "peer_comparison"


def test_every_peer_claim_names_its_company_and_binds(monkeypatch, rows):
    out = _two_companies(monkeypatch, rows)
    payload = out["facts_payload"]
    evidence, values, require_company = graph._analysis_evidence(payload)
    assert require_company is True
    for finding in payload["findings"]:
        for match in graph._sentence_matches(finding["claim"]):
            sentence = match.group(0).strip()
            if sentence:
                problems = graph._analysis_sentence_problems(sentence, evidence, values, [], require_company,
                                                            latest_label=payload["latest_label"])
                assert not problems, (finding["key"], sentence, problems)
                assert len(graph._analysis_claims(sentence)) <= 2


def test_the_peer_report_presents_a_side_by_side_table_and_trust_line(monkeypatch, rows):
    out = _two_companies(monkeypatch, rows)
    report = out["report"]
    shown = report_text.present_report(report)
    assert shown["peer_title"] == "Side by side · latest quarter of each company"
    assert shown["headline_title"] is None and shown["chart_titles"] == {}
    assert [c["ticker"] for c in report["companies"]] == ["AAPL", "MSFT"]
    margins = next(row for row in report["peer_table"] if row["metric"] == "gross_margin")
    assert margins["label"] == "gross margin"
    assert [value["ticker"] for value in margins["values"]] == ["AAPL", "MSFT"]
    assert all(str(value["evidence_id"]).startswith("D") for value in margins["values"])
    line = answer_notes.trust_line({"route": "analysis", "tickers": ["AAPL", "MSFT"], "report": report})
    assert line.startswith("Side by side: Apple and Microsoft")
