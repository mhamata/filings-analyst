"""The solvency and roll-forward facts a balance-sheet reading needs: sums
over the trailing four quarters, net cash or net debt, coverage of the debt
by cash and by a year of operating cash flow, the equity roll-forward, and
growth gaps. Every one recomputes from its inputs like the other derived
facts. The Apple fixture supplies the shapes; a synthetic non-current
securities line covers the case the fixture lacks."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import analytics, statements
from fa.statements import Horizon

FIXTURE = Path(__file__).parent / "fixtures" / "apple_facts.json"


def _iso(value):
    return date.fromisoformat(value) if value else None


def _rows() -> list[dict]:
    return [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]


def _analyze(rows: list[dict]) -> tuple[dict, analytics.Analysis, dict[str, float]]:
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    statements.number_cells(tables)
    analysis = analytics.analyze(tables)
    values: dict[str, float] = {}
    for table in tables.values():
        for line in table["lines"]:
            for cell in line["cells"].values():
                if cell is not None:
                    values[cell["evidence_id"]] = cell["value"]
    values.update({fact["evidence_id"]: fact["value"] for fact in analysis.derived})
    return tables, analysis, values


@pytest.fixture(scope="module")
def apple():
    return _analyze(_rows())


def _fact(analysis: analytics.Analysis, key: str, label: str = "Q3 2026") -> dict | None:
    return next((fact for fact in analysis.derived
                 if fact["key"] == key and fact["period_label"] == label), None)


def test_trailing_four_quarter_sums_add_the_quarter_and_the_three_before_it(apple):
    _tables, analysis, values = apple
    ttm = _fact(analysis, "operating_cash_flow_ttm")
    assert ttm is not None and len(ttm["inputs"]) == 4
    assert ttm["value"] == pytest.approx(sum(values[i] for i in ttm["inputs"]))
    assert analytics.recompute(ttm, values) == pytest.approx(ttm["value"])
    assert "trailing four quarters" in ttm["label"]


def test_net_debt_is_reported_when_debt_exceeds_cash_and_securities(apple):
    _tables, analysis, values = apple
    assert _fact(analysis, "net_cash") is None
    net_debt = _fact(analysis, "net_debt")
    debt, liquid = _fact(analysis, "total_debt"), _fact(analysis, "cash_and_securities")
    assert net_debt["value"] == pytest.approx(debt["value"] - liquid["value"])
    assert net_debt["value"] > 0
    assert analytics.recompute(net_debt, values) == pytest.approx(net_debt["value"])


def test_cash_coverage_of_debt_reads_as_a_multiple(apple):
    _tables, analysis, values = apple
    coverage = _fact(analysis, "cash_to_debt")
    assert coverage["display"] == "multiple" and coverage["unit"] == "ratio"
    assert coverage["value"] == pytest.approx(
        _fact(analysis, "cash_and_securities")["value"] / _fact(analysis, "total_debt")["value"])
    assert _fact(analysis, "current_ratio")["display"] == "multiple"
    assert _fact(analysis, "gross_margin")["display"] == "percent"


def test_operating_cash_flow_coverage_uses_the_trailing_year_at_a_quarter_end(apple):
    _tables, analysis, values = apple
    coverage = _fact(analysis, "ocf_to_debt")
    ttm = _fact(analysis, "operating_cash_flow_ttm")
    assert coverage["inputs"][0] == ttm["evidence_id"]
    assert "trailing four quarters" in coverage["formula"]
    assert analytics.recompute(coverage, values) == pytest.approx(coverage["value"])
    annual = _fact(analysis, "ocf_to_debt", "FY2025")
    assert annual is not None and annual["inputs"][0].startswith("F")
    assert "fiscal year" in annual["formula"]


def test_the_equity_roll_forward_leaves_a_residual_that_recomputes(apple):
    _tables, analysis, values = apple
    change = _fact(analysis, "equity_change")
    other = _fact(analysis, "equity_other_movements")
    income = _fact(analysis, "net_income_ttm")
    buybacks = _fact(analysis, "share_repurchases_ttm")
    dividends = _fact(analysis, "dividends_paid_ttm")
    assert other["inputs"] == change["inputs"] + [income["evidence_id"], buybacks["evidence_id"],
                                                  dividends["evidence_id"]]
    expected = change["value"] - (income["value"] - buybacks["value"] - dividends["value"])
    assert other["value"] == pytest.approx(expected)
    assert analytics.recompute(other, values) == pytest.approx(other["value"])


def test_growth_gaps_are_the_difference_of_two_growth_rates_in_points(apple):
    _tables, analysis, values = apple
    gap = _fact(analysis, "gross_profit_vs_revenue_growth")
    gross, revenue = _fact(analysis, "gross_profit_yoy"), _fact(analysis, "revenue_yoy")
    assert gap["unit"] == "pp"
    assert gap["value"] == pytest.approx((gross["value"] - revenue["value"]) * 100)
    assert gap["inputs"] == [gross["evidence_id"], revenue["evidence_id"]]
    eps_gap = _fact(analysis, "eps_vs_net_income_growth")
    assert eps_gap is not None and analytics.recompute(eps_gap, values) == pytest.approx(eps_gap["value"])


def test_derived_balances_grow_year_over_year(apple):
    _tables, analysis, values = apple
    debt_growth = _fact(analysis, "total_debt_yoy")
    now, then = _fact(analysis, "total_debt"), _fact(analysis, "total_debt", "Q3 2025")
    assert debt_growth["value"] == pytest.approx((now["value"] - then["value"]) / abs(then["value"]))
    assert analytics.recompute(debt_growth, values) == pytest.approx(debt_growth["value"])


def test_non_current_securities_join_the_cash_pile_and_can_turn_net_debt_into_net_cash():
    rows = _rows()
    extra = [{**row, "concept": "MarketableSecuritiesNoncurrent", "val": 100e9}
             for row in rows if row["concept"] == "MarketableSecuritiesCurrent"]
    _tables, analysis, values = _analyze(rows + extra)
    liquid = _fact(analysis, "cash_and_securities")
    assert len(liquid["inputs"]) == 3 and "non-current" in liquid["formula"]
    assert analytics.recompute(liquid, values) == pytest.approx(liquid["value"])
    assert _fact(analysis, "net_debt") is None
    net_cash = _fact(analysis, "net_cash")
    assert net_cash["value"] == pytest.approx(liquid["value"] - _fact(analysis, "total_debt")["value"])
    assert net_cash["value"] > 0


def test_every_derived_fact_still_recomputes(apple):
    _tables, analysis, values = apple
    for fact in analysis.derived:
        again = analytics.recompute(fact, values)
        assert again is not None, fact["evidence_id"]
        assert again == pytest.approx(fact["value"], rel=1e-9, abs=1e-9), fact["key"]
