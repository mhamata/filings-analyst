"""Derived facts carry formulas that recompute from their inputs. The Apple
fixture supplies real statement shapes; synthetic rows cover the edges."""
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


@pytest.fixture(scope="module")
def apple() -> tuple[dict, analytics.Analysis]:
    rows = [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]
    tables = {statement: statements.build_from_rows(rows, statement, Horizon(8, 5))
              for statement in statements.STATEMENTS}
    statements.number_cells(tables)
    return tables, analytics.analyze(tables)


def _values(tables: dict, analysis: analytics.Analysis) -> dict[str, float]:
    values = {entry["cell"]["evidence_id"]: entry["cell"]["value"]
              for entry in _numbered(tables)}
    values.update({fact["evidence_id"]: fact["value"] for fact in analysis.derived})
    return values


def _numbered(tables: dict) -> list[dict]:
    out = []
    for table in tables.values():
        for line in table["lines"]:
            for cell in line["cells"].values():
                if cell is not None:
                    out.append({"cell": cell})
    return out


def _find(analysis, key, label):
    return next(f for f in analysis.derived if f["key"] == key and f["period_label"] == label)


# ------------------------------------------------------------ identity --

def test_derived_ids_are_sequential_and_every_input_exists(apple):
    tables, analysis = apple
    ids = [fact["evidence_id"] for fact in analysis.derived]
    assert ids == [f"D{n}" for n in range(1, len(ids) + 1)]
    known = set(_values(tables, analysis))
    for fact in analysis.derived:
        assert fact["inputs"], fact["key"]
        for input_id in fact["inputs"]:
            assert input_id in known, (fact["key"], input_id)
            if input_id.startswith("D"):   # a dependency was created earlier
                assert int(input_id[1:]) < int(fact["evidence_id"][1:])


def test_every_derived_fact_recomputes_from_its_inputs(apple):
    tables, analysis = apple
    values = _values(tables, analysis)
    for fact in analysis.derived:
        again = analytics.recompute(fact, values)
        assert again is not None, fact["key"]
        assert again == pytest.approx(fact["value"], rel=1e-9, abs=1e-12), fact["key"]


def test_recompute_returns_none_for_a_missing_input_or_unknown_op():
    fact = {"op": "ratio", "inputs": ["F1", "F2"], "params": {}}
    assert analytics.recompute(fact, {"F1": 1.0}) is None
    assert analytics.recompute({"op": "magic", "inputs": ["F1"]}, {"F1": 1.0}) is None
    assert analytics.recompute(fact, {"F1": 1.0, "F2": 0.0}) is None


# ------------------------------------------------------------ growth --

def test_year_over_year_revenue_growth_binds_the_two_quarters_it_compares(apple):
    tables, analysis = apple
    growth = _find(analysis, "revenue_yoy", "Q3 2026")
    assert growth["value"] == pytest.approx((109417e6 - 94036e6) / 94036e6)
    assert growth["unit"] == "ratio" and growth["op"] == "growth"
    revenue = next(line for line in tables["income"]["lines"] if line["key"] == "revenue")
    assert growth["inputs"] == [revenue["cells"]["Q:2026-06-27"]["evidence_id"],
                                revenue["cells"]["Q:2025-06-28"]["evidence_id"]]
    assert "Revenue Q3 2026" in growth["formula"] and "Revenue Q3 2025" in growth["formula"]
    assert growth["end"] == "2026-06-27"


def test_quarter_over_quarter_growth_wraps_the_fiscal_year(apple):
    _tables, analysis = apple
    qoq = _find(analysis, "revenue_qoq", "Q1 2026")
    assert qoq["value"] == pytest.approx((143756e6 - 102466e6) / 102466e6)
    assert "Q4 2025" in qoq["formula"]


def test_compound_annual_growth_spans_the_annual_columns(apple):
    _tables, analysis = apple
    cagr = next(f for f in analysis.derived if f["key"] == "revenue_cagr")
    assert cagr["params"] == {"years": 3, "from": "FY2022"}
    assert cagr["period_label"] == "FY2025"
    assert cagr["value"] == pytest.approx((416161e6 / 394328e6) ** (1 / 3) - 1)


# ------------------------------------------------------------ ratios --

def test_gross_margin_is_gross_profit_over_revenue_with_a_readable_formula(apple):
    _tables, analysis = apple
    margin = _find(analysis, "gross_margin", "Q3 2026")
    assert margin["formula"] == "Gross profit ÷ Revenue"
    assert 0.4 < margin["value"] < 0.55
    assert margin["kind"] == "margin" and margin["unit"] == "ratio"
    assert "gross margin" in margin["aliases"]


def test_free_cash_flow_feeds_the_free_cash_flow_margin(apple):
    _tables, analysis = apple
    fcf = _find(analysis, "free_cash_flow", "FY2025")
    assert fcf["unit"] == "USD" and fcf["op"] == "diff"
    margin = _find(analysis, "fcf_margin", "FY2025")
    assert margin["inputs"][0] == fcf["evidence_id"]
    assert margin["value"] == pytest.approx(fcf["value"] / 416161e6)


def test_leverage_builds_on_the_derived_total_debt(apple):
    _tables, analysis = apple
    debt = _find(analysis, "total_debt", "Q3 2026")
    assert debt["op"] == "sum" and len(debt["inputs"]) >= 2
    ratio = _find(analysis, "debt_to_equity", "Q3 2026")
    assert ratio["inputs"][0] == debt["evidence_id"]
    assert ratio["value"] > 0


def test_margin_change_is_in_percentage_points_against_the_year_ago_quarter(apple):
    _tables, analysis = apple
    now = _find(analysis, "gross_margin", "Q3 2026")
    then = _find(analysis, "gross_margin", "Q3 2025")
    change = _find(analysis, "gross_margin_change", "Q3 2026")
    assert change["unit"] == "pp"
    assert change["value"] == pytest.approx((now["value"] - then["value"]) * 100)
    assert change["inputs"] == [now["evidence_id"], then["evidence_id"]]


# ----------------------------------------------------- streaks and shape --

def test_a_streak_counts_consecutive_year_over_year_rises_through_the_latest_quarter(apple):
    _tables, analysis = apple
    streak = next(f for f in analysis.derived if f["key"] == "revenue_streak")
    assert streak["unit"] == "periods" and streak["op"] == "count"
    assert streak["value"] == 4.0
    assert streak["period_label"] == "Q3 2026" and "growth" in streak["label"]
    assert len(streak["inputs"]) == 4


def test_seasonality_shares_of_the_latest_complete_fiscal_year_sum_to_one(apple):
    _tables, analysis = apple
    shares = [f for f in analysis.derived if f["key"] == "revenue_quarter_share"]
    assert [f["period_label"] for f in shares] == ["Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025"]
    assert sum(f["value"] for f in shares) == pytest.approx(1.0)
    assert max(shares, key=lambda f: f["value"])["period_label"] == "Q1 2025"


def test_largest_movers_are_the_latest_quarter_growth_ids_ranked_by_size(apple):
    _tables, analysis = apple
    by_id = {f["evidence_id"]: f for f in analysis.derived}
    movers = [by_id[i] for i in analysis.movers]
    assert movers and all(m["period_label"] == "Q3 2026" and m["key"].endswith("_yoy") for m in movers)
    assert [abs(m["value"]) for m in movers] == sorted((abs(m["value"]) for m in movers), reverse=True)


# --------------------------------------------------------- report card --

def test_headline_rows_compare_the_latest_quarter_with_the_year_ago_quarter(apple):
    _tables, analysis = apple
    rows = {row["key"]: row for row in analysis.headline}
    revenue = rows["revenue"]
    assert revenue["latest"]["period_label"] == "Q3 2026"
    assert revenue["prior"]["period_label"] == "Q3 2025"
    assert revenue["change"]["unit"] == "ratio"
    assert revenue["change"]["value"] == pytest.approx((109417e6 - 94036e6) / 94036e6)
    assert rows["gross_margin"]["change"]["unit"] == "pp"
    assert rows["free_cash_flow"]["latest"]["evidence_id"].startswith("D")
    assert rows["cash"]["latest"]["unit"] == "USD"


def test_chart_series_follow_the_quarter_columns(apple):
    _tables, analysis = apple
    income = analysis.series["income"]
    assert len(income["periods"]) == 8 and income["periods"][-1] == "Q3 2026"
    revenue = next(line for line in income["lines"] if line["key"] == "revenue")
    assert revenue["values"][-1] == 109417e6 and len(revenue["values"]) == 8
    assert "margins" in analysis.series and "cash_flow" in analysis.series
    fcf = next(line for line in analysis.series["cash_flow"]["lines"] if line["key"] == "free_cash_flow")
    assert all(value is not None for value in fcf["values"])


def test_data_notes_name_derived_quarters_and_untagged_lines(apple):
    _tables, analysis = apple
    assert analysis.notes[0].startswith("Fourth-quarter figures are derived")
    assert "every income statement line for Q4 2024, Q4 2025" in analysis.notes[0]
    assert analysis.notes[1].startswith("Quarterly figures are derived from the year-to-date")
    assert "cash flow statement" in analysis.notes[1]
    assert any(note.startswith("Not tagged by the filer") and "sales and marketing" in note
               for note in analysis.notes)


# ---------------------------------------------------------- synthetic --

def _row(concept, end, val, *, start=None, unit="USD"):
    return {"concept": concept, "unit": unit, "val": val, "start_date": start,
            "end_date": end, "frame": None, "form": "10-Q", "filed": end,
            "accession": f"acc-{concept}-{end}", "primary_doc": None}


def _quarterly(concept, values, unit="USD"):
    ends = [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31),
            date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31)]
    starts = [date(2024, 1, 1), date(2024, 4, 1), date(2024, 7, 1), date(2024, 10, 1),
              date(2025, 1, 1), date(2025, 4, 1), date(2025, 7, 1), date(2025, 10, 1)]
    return [_row(concept, end, value, start=start, unit=unit)
            for end, start, value in zip(ends, starts, values)]


def test_a_filer_without_capex_gets_no_free_cash_flow_and_no_crash():
    rows = _quarterly("Revenues", [100, 110, 120, 130, 140, 150, 160, 170])
    rows += _quarterly("NetCashProvidedByUsedInOperatingActivities", [20] * 8)
    tables = {"income": statements.build_from_rows(rows, "income", Horizon(8, 0), year_end_month=12),
              "cash_flow": statements.build_from_rows(rows, "cash_flow", Horizon(8, 0), year_end_month=12)}
    statements.number_cells(tables)
    analysis = analytics.analyze(tables)
    assert not any(f["key"] == "free_cash_flow" for f in analysis.derived)
    assert any(f["key"] == "revenue_yoy" for f in analysis.derived)
    assert all(row["key"] != "free_cash_flow" for row in analysis.headline)


def test_an_inflection_marks_the_quarter_where_growth_changed_sign():
    rows = _quarterly("Revenues", [100, 100, 100, 100, 90, 95, 105, 110])
    tables = {"income": statements.build_from_rows(rows, "income", Horizon(8, 0), year_end_month=12)}
    statements.number_cells(tables)
    analysis = analytics.analyze(tables)
    inflection = next(f for f in analysis.derived if f["key"] == "revenue_inflection")
    assert inflection["period_label"] == "Q3 2025" and "turned positive" in inflection["label"]
    assert inflection["value"] == pytest.approx(0.05)
    streak = next(f for f in analysis.derived if f["key"] == "revenue_streak")
    assert streak["value"] == 2.0 and "growth" in streak["label"]


def test_period_label_helpers_walk_the_fiscal_calendar():
    assert analytics.parse_label("Q3 2026") == (2026, 3)
    assert analytics.parse_label("FY2025") == (2025, None)
    assert analytics.parse_label("nonsense") is None
    assert analytics.year_ago_label("Q1 2026") == "Q1 2025"
    assert analytics.year_ago_label("FY2025") == "FY2024"
    assert analytics.prior_quarter_label("Q1 2026") == "Q4 2025"
    assert analytics.prior_quarter_label("Q3 2026") == "Q2 2026"
    assert analytics.prior_quarter_label("FY2025") is None


def test_notes_summarise_derived_quarters_and_skip_optional_lines(apple):
    _tables, analysis = apple
    assert analysis.notes[0].startswith(
        "Fourth-quarter figures are derived as the fiscal year minus the first three quarters "
        "(every income statement line for Q4 2024, Q4 2025")
    assert not any("net interest income" in note for note in analysis.notes)
    assert not any("provision for credit losses" in note for note in analysis.notes)


def test_cash_plus_marketable_securities_is_a_derived_amount(apple):
    _tables, analysis = apple
    fact = _find(analysis, "cash_and_securities", "Q3 2026")
    assert fact["unit"] == "USD" and fact["op"] == "sum" and len(fact["inputs"]) == 2
    assert "cash and marketable securities" in fact["aliases"]


# ------------------------------------------- axis fallback and coverage --
# Utilities, banks and E&P filers (DTE, SYF, APA) file total assets, cash
# flows and net income every quarter, but no revenue concept the catalog
# recognises, so the income statement's spine has no usable columns.

_ENDS = [date(2024, 3, 31), date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31),
         date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31)]
_EIGHT_QUARTERS = ["Q1 2024", "Q2 2024", "Q3 2024", "Q4 2024",
                   "Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025"]


def _instants(concept, values):
    return [_row(concept, end, value) for end, value in zip(_ENDS, values) if value is not None]


def _quarterly_some(concept, values, unit="USD"):
    """_quarterly, skipping the quarters whose value is None."""
    return [row for row in _quarterly(concept, [v if v is not None else 0.0 for v in values], unit)
            if values[_ENDS.index(row["end_date"])] is not None]


def _balance_and_cash_flow():
    rows = _instants("Assets", [1000.0 + 10 * n for n in range(8)])
    rows += _quarterly("NetCashProvidedByUsedInOperatingActivities", [50.0 + n for n in range(8)])
    rows += _quarterly("PaymentsToAcquirePropertyPlantAndEquipment", [20.0] * 8)
    return rows


def _analyze(rows, *, income_identities=None):
    tables = {statement: statements.build_from_rows(
                  rows, statement, Horizon(8, 0), year_end_month=12,
                  fiscal_identities=income_identities if statement == "income" else None)
              for statement in statements.STATEMENTS}
    statements.number_cells(tables)
    return tables, analytics.analyze(tables)


@pytest.fixture(scope="module")
def no_revenue():
    """Net income filed every quarter, no revenue line the catalog recognises."""
    return _analyze(_balance_and_cash_flow() + _quarterly("NetIncomeLoss", [30.0] * 8))


def test_an_income_statement_without_columns_hands_the_axis_to_the_balance_sheet(no_revenue):
    tables, _analysis = no_revenue
    assert analytics._Grid(tables).quarters == _EIGHT_QUARTERS


def test_free_cash_flow_is_derived_when_the_income_statement_has_no_columns(no_revenue):
    _tables, analysis = no_revenue
    assert [f["period_label"] for f in analysis.derived if f["key"] == "free_cash_flow"] \
        == _EIGHT_QUARTERS


def test_income_based_figures_stay_absent_without_a_revenue_column(no_revenue):
    _tables, analysis = no_revenue
    assert not [f["key"] for f in analysis.derived
                if f["key"].startswith(("revenue", "net_income", "net_margin", "eps"))
                or f["key"] in ("cash_conversion", "roe", "roa")]


def test_exact_date_income_labels_hand_the_axis_to_the_balance_sheet():
    rows = _balance_and_cash_flow() + _quarterly("Revenues", [100.0 + n for n in range(8)])
    tables, _analysis = _analyze(rows, income_identities={})
    assert tables["income"]["periods"][0]["label"] == "Quarter ended 2024-03-31"
    assert analytics._Grid(tables).quarters == _EIGHT_QUARTERS


def test_an_income_statement_with_a_fiscal_period_column_keeps_the_axis():
    rows = _balance_and_cash_flow() + _quarterly_some("Revenues", [None] * 4 + [100.0] * 4)
    tables, _analysis = _analyze(rows)
    assert analytics._Grid(tables).quarters == ["Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025"]


def test_the_not_tagged_note_leaves_out_net_income_when_the_filer_reports_it(no_revenue):
    _tables, analysis = no_revenue
    not_tagged = next(note for note in analysis.notes if note.startswith("Not tagged by the filer"))
    assert "net income" not in not_tagged


def test_lines_the_filer_never_reports_stay_in_the_not_tagged_note(no_revenue):
    _tables, analysis = no_revenue
    not_tagged = next(note for note in analysis.notes if note.startswith("Not tagged by the filer"))
    assert "research and development" in not_tagged


def test_an_income_statement_without_columns_says_its_filed_lines_are_not_shown(no_revenue):
    _tables, analysis = no_revenue
    assert ("The income statement has no columns: the catalog finds no quarterly or annual "
            "revenue figure under a concept it recognises in the periods read. These lines are "
            "filed but not shown, and figures derived from them are not computed: net income."
            ) in analysis.notes


@pytest.fixture(scope="module")
def stale_revenue():
    """Revenue stops after 2024 (FITB shape); diluted EPS is filed only for 2025."""
    rows = _balance_and_cash_flow()
    rows += _quarterly_some("Revenues", [100.0] * 4 + [None] * 4)
    rows += _quarterly("NetIncomeLoss", [30.0] * 8)
    rows += _quarterly_some("EarningsPerShareDiluted", [None] * 4 + [1.5] * 4, unit="USD/shares")
    return _analyze(rows)


def test_a_stale_income_axis_gets_a_note_naming_both_end_dates(stale_revenue):
    _tables, analysis = stale_revenue
    assert ("The income statement's latest column ends 2024-12-31 but the balance sheet's ends "
            "2025-12-31: the catalog finds no quarterly or annual revenue figure after "
            "2024-12-31, so later income statement periods are not shown. Derived figures follow "
            "the income statement's columns and do not extend past 2024-12-31.") in analysis.notes


def test_a_line_filed_after_the_latest_column_is_named_instead_of_not_tagged(stale_revenue):
    _tables, analysis = stale_revenue
    assert ("Filed for periods after the income statement's latest column (2024-12-31) but not "
            "shown, because the catalog finds no quarterly or annual revenue figure for those "
            "periods: diluted eps.") in analysis.notes


def test_an_income_axis_one_quarter_behind_the_balance_sheet_gets_no_truncation_note():
    rows = _balance_and_cash_flow() + _quarterly_some("Revenues", [100.0] * 7 + [None])
    _tables, analysis = _analyze(rows)
    assert not any("latest column ends" in note for note in analysis.notes)


def test_a_fallback_axis_note_says_which_columns_the_figures_use():
    rows = _balance_and_cash_flow() + _quarterly_some("Revenues", [100.0] * 2 + [None] * 6)
    _tables, analysis = _analyze(rows, income_identities={})
    assert any(note.endswith("Derived figures use the balance sheet's columns, so no income "
                             "statement figure is derived after 2024-06-30.")
               for note in analysis.notes)
