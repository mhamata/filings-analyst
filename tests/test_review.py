"""The analytical review's facts: tie-outs, cash quality, the working-capital
cycle, unusual fluctuations, and the Beneish screen, all recomputable, and
the claim kinds (days, index, score) the verifier binds them with."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import analytics, graph, review, statements
from fa.statements import Horizon

FIXTURE = Path(__file__).parent / "fixtures" / "apple_facts.json"


def _iso(value):
    return date.fromisoformat(value) if value else None


@pytest.fixture(scope="module")
def reviewed():
    rows = [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    statements.number_cells(tables)
    analysis = analytics.analyze(tables, review=True)
    values = {}
    for table in tables.values():
        for line in table["lines"]:
            for cell in line["cells"].values():
                if cell is not None:
                    values[cell["evidence_id"]] = cell["value"]
    values.update({fact["evidence_id"]: fact["value"] for fact in analysis.derived})
    return tables, analysis, values


def _fact(analysis, key, label="Q3 2026"):
    return next((f for f in analysis.derived if f["key"] == key and f["period_label"] == label), None)


def test_every_review_fact_recomputes_from_its_inputs(reviewed):
    _tables, analysis, values = reviewed
    facts = [f for f in analysis.derived if f["kind"] in ("tie", "quality", "days", "screen")]
    assert len(facts) > 60
    for fact in facts:
        again = analytics.recompute(fact, values)
        assert again is not None and again == pytest.approx(fact["value"], rel=1e-9, abs=1e-9), fact["key"]


def test_the_balance_sheet_ties_and_the_eps_check_is_within_rounding(reviewed):
    _tables, analysis, _values = reviewed
    gap = _fact(analysis, "balance_sheet_gap")
    assert gap["value"] == pytest.approx(0.0, abs=1.0)
    eps_gap, income = _fact(analysis, "eps_gap"), _fact(analysis, "eps_implied_income")
    assert abs(eps_gap["value"]) <= review.EPS_TOLERANCE * income["value"]


def test_the_cash_conversion_cycle_nets_the_three_days_measures(reviewed):
    _tables, analysis, _values = reviewed
    dso, dio, dpo, ccc = (_fact(analysis, k) for k in ("dso", "dio", "dpo", "cash_conversion_cycle"))
    assert ccc["value"] == pytest.approx(dso["value"] + dio["value"] - dpo["value"])
    assert ccc["value"] < 0          # Apple is paid before it pays its suppliers
    assert dso["unit"] == "days" and "91.25 days" in dso["formula"]
    annual = _fact(analysis, "dso", "FY2025")
    assert "365 days" in annual["formula"]


def test_the_accruals_ratio_reads_the_trailing_year_at_a_quarter_end(reviewed):
    _tables, analysis, _values = reviewed
    ratio = _fact(analysis, "accruals_ratio")
    assert ratio["inputs"][0].startswith("D") and "trailing four quarters" in ratio["formula"]
    assert ratio["value"] < 0        # cash ran ahead of earnings
    annual = _fact(analysis, "accruals_ratio", "FY2025")
    assert annual["inputs"][0].startswith("F") and "fiscal year" in annual["formula"]


def test_the_beneish_screen_combines_eight_indices_with_the_published_weights(reviewed):
    _tables, analysis, _values = reviewed
    score = _fact(analysis, "m_score", "FY2025")
    assert score is not None and len(score["inputs"]) == 8
    indices = [next(f for f in analysis.derived if f["evidence_id"] == i) for i in score["inputs"]]
    assert [f["key"] for f in indices] == ["dsri", "gmi", "aqi", "sgi", "depi", "sgai", "tata", "lvgi"]
    expected = review.BENEISH_INTERCEPT + sum(w * f["value"] for w, f in zip(review.BENEISH_WEIGHTS, indices))
    assert score["value"] == pytest.approx(expected)
    assert score["value"] < review.BENEISH_THRESHOLD


def test_fluctuations_compare_balance_growth_with_revenue_growth(reviewed):
    _tables, analysis, _values = reviewed
    gap = _fact(analysis, "receivables_vs_revenue_growth")
    growth, revenue = _fact(analysis, "receivables_yoy"), _fact(analysis, "revenue_yoy")
    assert gap["value"] == pytest.approx((growth["value"] - revenue["value"]) * 100)


def test_days_index_and_score_claims_bind_to_their_facts(reviewed):
    _tables, analysis, _values = reviewed
    dso, score = _fact(analysis, "dso"), _fact(analysis, "m_score", "FY2025")
    sentence = f"Receivables stood at {dso['value']:.0f} days of sales in Q3 2026 [{dso['evidence_id']}]."
    claims = graph._analysis_claims(sentence)
    assert [c["kind"] for c in claims] == ["days"]
    assert graph._analysis_claim_supported(claims[0], dso, sentence)
    sentence = f"The M-score of {score['value']:.2f} for FY2025 sits below the threshold [{score['evidence_id']}]."
    claims = graph._analysis_claims(sentence)
    assert any(c["kind"] == "score" and graph._analysis_claim_supported(c, score, sentence) for c in claims)
    assert graph._format_evidence_value(26.18, "days") == "26 days"
    assert graph._format_evidence_value(-2.295, "score") == "-2.29" or graph._format_evidence_value(-2.295, "score") == "-2.30"


def test_review_lines_are_optional_and_the_playbook_covers_every_finding():
    for key in ("liabilities_and_equity", "cash_and_restricted", "deferred_revenue", "fx_effect",
                "cash_change_total", "interest_paid", "income_taxes_paid", "shares_outstanding"):
        assert statements.line_item(key).optional, key
    assert set(review.PLAYBOOK) >= {"articulation", "cash_quality", "working_capital_cycle",
                                    "unusual_fluctuations", "manipulation_screen", "auditor_flags"}
    assert all(len(text) > 80 for text in review.PLAYBOOK.values())


def test_the_balance_sheet_ties_against_the_filers_own_total_when_liabilities_are_untagged(reviewed):
    tables, _analysis, _values = reviewed
    rows_without_liabilities = []
    # Rebuild the fixture without the Liabilities concept, as Amazon files it,
    # but with the total the filer does tag.
    raw = [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
            "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]
    for row in raw:
        if row["concept"] == "Liabilities":
            continue
        rows_without_liabilities.append(row)
        if row["concept"] == "Assets":
            rows_without_liabilities.append({**row, "concept": "LiabilitiesAndStockholdersEquity"})
    rebuilt = {statement: statements.build_from_rows(rows_without_liabilities, statement, Horizon(8, 5))
               for statement in statements.STATEMENTS}
    statements.number_cells(rebuilt)
    analysis = analytics.analyze(rebuilt, review=True)
    gap = next(f for f in analysis.derived if f["key"] == "balance_sheet_gap" and f["period_label"] == "Q3 2026")
    assert gap["value"] == pytest.approx(0.0) and "total liabilities and equity" in gap["formula"]
    assert review.screen_note(rebuilt) is None
    without_sga = {k: {**v, "lines": [line for line in v["lines"] if line["key"] != "sga"]
                       + [dict(line, tagged=False) for line in v["lines"] if line["key"] == "sga"]}
                   for k, v in rebuilt.items()}
    note = review.screen_note(without_sga)
    assert note and "selling, general and administrative" in note



def test_the_auditor_guarantee_fetches_only_when_no_block_describes_a_matter(monkeypatch):
    from fa import graph, review
    calls = []

    class FakeRetriever:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def invoke(self, query):
            return []

    monkeypatch.setattr(graph, "LexicalFilingRetriever", FakeRetriever)
    described = [{"text": "Loss Contingencies Description of the Matter The Company is subject to claims ..."}]
    assert graph._auditor_guarantee({"question_type": "analytical_review"}, [1652044], None, described, 3) == []
    assert calls == []
    boilerplate = [{"text": "we are not, by communicating the critical audit matter below, providing a separate opinion"}]
    assert graph._auditor_guarantee({"question_type": "analytical_review"}, [1652044], ["0001652044-26-000012"], boilerplate, 3) == []
    assert [c["accessions"] for c in calls] == [["0001652044-26-000012"], None]
    assert graph._auditor_guarantee({"question_type": "explain_change"}, [1652044], None, boilerplate, 3) == []
    assert review.CAM_DESCRIPTION_RE.search("How the Critical Audit Matter Was Addressed in the Audit")
    assert review.CAM_DESCRIPTION_RE.search("The following are the primary procedures we performed to address this critical audit matter")
    assert review.SEARCH_QUERIES[0].startswith("{company} critical audit matters: description of the matter")
