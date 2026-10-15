"""A trailing four quarters ending on a fiscal year end must reconcile to the filed year.

Earnings attribution (docs/DECISIONS-v1.2.md, 2026-09-08): a derived amount
needs complete, compatible inputs; otherwise it is withheld and explained while
the filed observations stay. The mismatch fixture is NiSource's shape: its 10-K
tags the full-year revenue in a fourth-quarter context, so the quarters sum to
far more than the filed year.
"""
from datetime import date

import pytest

from fa import analytics, fiscal_identity, statements

CIK = 7
QUARTERS = [("2025-01-01", "2025-03-31", "0000000007-25-000011"),
            ("2025-04-01", "2025-06-30", "0000000007-25-000022"),
            ("2025-07-01", "2025-09-30", "0000000007-25-000033")]
TEN_K = "0000000007-26-000044"
NEXT_Q1 = ("2026-01-01", "2026-03-31", "0000000007-26-000055")


def fact(concept, value, start, end, accession, form):
    return {"concept": concept, "unit": "USD", "val": value, "start_date": date.fromisoformat(start),
            "end_date": date.fromisoformat(end), "frame": None, "form": form,
            "filed": date.fromisoformat(end) if form == "10-Q" else date(2026, 2, 20),
            "accession": accession, "primary_doc": "doc.htm"}


LINES = (("Revenues", (100, 110, 120), 460, 140), ("NetIncomeLoss", (10, 11, 12), 46, 14),
         ("NetCashProvidedByUsedInOperatingActivities", (20, 21, 22), 90, 24),
         ("PaymentsToAcquirePropertyPlantAndEquipment", (5, 5, 5), 20, 6))


def rows(*, filed_q4=None, year_start="2025-01-01"):
    """Quarters from 10-Qs and the year from the 10-K; Q4 is derived as the
    year minus three quarters unless `filed_q4` ({concept: value}) files one."""
    out = []
    for concept, quarters, year, next_q1 in LINES:
        out += [fact(concept, value, start, end, accession, "10-Q")
                for value, (start, end, accession) in zip(quarters, QUARTERS)]
        out.append(fact(concept, year, year_start, "2025-12-31", TEN_K, "10-K"))
        out.append(fact(concept, next_q1, *NEXT_Q1, "10-Q"))
    for concept, value in (filed_q4 or {}).items():
        out.append(fact(concept, value, "2025-10-01", "2025-12-31", TEN_K, "10-K"))
    return out


def identities():
    def own(end, year, focus, accession):
        form = "10-K" if focus == "FY" else "10-Q"
        return {"cik": CIK, "filing_cik": CIK, "accession": accession, "filing_accession": accession,
                "end_date": end, "report_date": end, "form": form, "filing_form": form, "fy": year, "fp": focus}
    return fiscal_identity.resolve_identities(
        [own(end, 2025, f"Q{index}", accession) for index, (_, end, accession) in enumerate(QUARTERS, start=1)]
        + [own("2025-12-31", 2025, "FY", TEN_K), own(NEXT_Q1[1], 2026, "Q1", NEXT_Q1[2])])


def tables(**changes):
    built = {kind: statements.build_from_rows(rows(**changes), kind, statements.Horizon(8, 3), cik=CIK,
                                              year_end_month=12, fiscal_identities=identities())
             for kind in statements.STATEMENTS}
    statements.number_cells(built)
    return built


def find(result, key, label="Q4 2025"):
    return next((fact for fact in result.derived if fact["key"] == key and fact["period_label"] == label), None)


def dependents(result, root):
    """(key, label) of every derived fact built on `root`, directly or not."""
    ids, out = {root["evidence_id"]}, set()
    for fact in result.derived:
        if ids & set(fact["inputs"]):
            ids.add(fact["evidence_id"])
            out.add((fact["key"], fact["period_label"]))
    return out


NOTE = ("Revenue, trailing four quarters, for Q4 2025 is withheld: the four quarters sum to 790 USD, but the "
        "filed FY2025 amount is 460 USD. The quarters come from 0000000007-25-000011 (10-Q), "
        "0000000007-25-000022 (10-Q), 0000000007-25-000033 (10-Q) and 0000000007-26-000044 (10-K); the year "
        "comes from 0000000007-26-000044 (10-K). The trailing figure and every calculation that uses it are "
        "not shown.")


def test_a_fiscal_year_ttm_that_reconciles_to_the_filed_year_is_unchanged():
    result = analytics.analyze(tables())
    assert (find(result, "revenue_ttm")["value"], [n for n in result.notes if "is withheld" in n]) == (460.0, [])


def test_a_fiscal_year_ttm_that_does_not_reconcile_is_withheld_with_both_amounts_and_sources():
    result = analytics.analyze(tables(filed_q4={"Revenues": 460}))
    assert find(result, "revenue_ttm") is None
    assert NOTE in result.notes


def test_every_calculation_built_on_the_withheld_ttm_is_withheld_with_it():
    reconciled = analytics.analyze(tables())
    built_on_it = dependents(reconciled, find(reconciled, "operating_cash_flow_ttm"))
    assert ("free_cash_flow_ttm", "Q4 2025") in built_on_it
    mismatched = analytics.analyze(tables(filed_q4={"NetCashProvidedByUsedInOperatingActivities": 90}))
    shown = {(fact["key"], fact["period_label"]) for fact in mismatched.derived}
    assert (("operating_cash_flow_ttm", "Q4 2025") in shown, shown & built_on_it) == (False, set())


def test_the_count_note_names_the_reconciliation_reason():
    result = analytics.analyze(tables(filed_q4={"Revenues": 460}))
    assert any(note.endswith("or a fiscal-year trailing sum does not reconcile to the filed year.")
               for note in result.notes)


def test_other_lines_and_the_filed_amounts_are_unaffected():
    built = tables(filed_q4={"Revenues": 460})
    result = analytics.analyze(built)
    revenue = next(line for line in built["income"]["lines"] if line["key"] == "revenue")
    assert find(result, "net_income_ttm")["value"] == 46.0
    assert (revenue["cells"]["Q:2025-12-31"]["value"], revenue["cells"]["FY:2025-12-31"]["value"]) == (460.0, 460.0)


LATER_NOTE = ("Revenue, trailing four quarters, for Q1 2026 is withheld because it includes Q4 2025, a quarter "
              "that does not reconcile to its filed year: the four quarters ending with Q4 2025 sum to 790 USD, "
              "but the filed FY2025 amount is 460 USD. The trailing figure and every calculation that uses it "
              "are not shown.")


def test_a_later_ttm_that_includes_an_unreconciled_fourth_quarter_is_withheld():
    # Changed deliberately 2026-10-15 (S4.8, docs/coverage/S4.8-REPORT.md):
    # S4.7 compared only windows that close a fiscal year, so the window
    # ending Q1 2026 kept the filed Q4 2025 that does not reconcile (830).
    # That quarter is now shown to be incompatible, and every later window
    # that includes it is withheld with a note naming it.
    result = analytics.analyze(tables(filed_q4={"Revenues": 460}))
    assert (find(result, "revenue_ttm", "Q1 2026"), LATER_NOTE in result.notes) == (None, True)


def test_the_later_note_follows_the_fiscal_year_note():
    notes = analytics.analyze(tables(filed_q4={"Revenues": 460})).notes
    assert notes.index(NOTE) < notes.index(LATER_NOTE)


def test_every_calculation_built_on_the_later_withheld_ttm_is_withheld_with_it():
    reconciled = analytics.analyze(tables())
    built_on_it = dependents(reconciled, find(reconciled, "operating_cash_flow_ttm", "Q1 2026"))
    assert ("free_cash_flow_ttm", "Q1 2026") in built_on_it
    mismatched = analytics.analyze(tables(filed_q4={"NetCashProvidedByUsedInOperatingActivities": 90}))
    shown = {(fact["key"], fact["period_label"]) for fact in mismatched.derived}
    assert (("operating_cash_flow_ttm", "Q1 2026") in shown, shown & built_on_it) == (False, set())


def test_a_reconciled_chain_keeps_its_later_ttm():
    assert find(analytics.analyze(tables()), "revenue_ttm", "Q1 2026")["value"] == 500.0


def test_a_later_ttm_of_another_line_is_unaffected():
    result = analytics.analyze(tables(filed_q4={"Revenues": 460}))
    assert find(result, "net_income_ttm", "Q1 2026")["value"] == 50.0


def test_a_filed_fourth_quarter_without_a_filed_year_keeps_its_later_ttm():
    # Nothing shows the quarter to be incompatible when the line has no
    # filed year to reconcile it to.
    built = tables(filed_q4={"Revenues": 460})
    revenue = next(line for line in built["income"]["lines"] if line["key"] == "revenue")
    del revenue["cells"]["FY:2025-12-31"]
    assert find(analytics.analyze(built), "revenue_ttm", "Q1 2026")["value"] == 830.0


def test_a_filed_year_over_other_dates_does_not_reconcile_even_with_an_equal_amount():
    result = analytics.analyze(tables(filed_q4={"Revenues": 130}, year_start="2024-12-30"))
    assert find(result, "revenue_ttm") is None
    assert any(note.startswith("Revenue, trailing four quarters, for Q4 2025 is withheld: the four quarters sum "
                               "to 460 USD over 2025-01-01 to 2025-12-31, but the filed FY2025 amount is 460 USD "
                               "over 2024-12-30 to 2025-12-31.") for note in result.notes)


def test_no_filed_year_for_the_line_leaves_the_ttm_unchanged():
    built = tables(filed_q4={"Revenues": 460})
    revenue = next(line for line in built["income"]["lines"] if line["key"] == "revenue")
    del revenue["cells"]["FY:2025-12-31"]
    assert find(analytics.analyze(built), "revenue_ttm")["value"] == 790.0


def test_company_metrics_and_the_trailing_view_withhold_the_same_figure(monkeypatch):
    from api.services.financial_values import FinancialValueBuilder
    from tests.test_earnings_meaning_acceptance import _adapt_tables
    builder = FinancialValueBuilder(_adapt_tables(monkeypatch, tables(filed_q4={"Revenues": 460}), "TEST", CIK))
    revenue = builder.flow("revenue", "Q4 2025", "ttm")
    assert (revenue.value, revenue.reason) == (None, NOTE)
    assert builder.point("net_margin", "Q4 2025", "ttm").value is None
    assert builder.flow("net_income", "Q4 2025", "ttm").value == 46.0


def test_the_metrics_path_keeps_a_reconciling_year(monkeypatch):
    from api.services.financial_values import FinancialValueBuilder
    from tests.test_earnings_meaning_acceptance import _adapt_tables
    builder = FinancialValueBuilder(_adapt_tables(monkeypatch, tables(), "TEST", CIK))
    assert builder.flow("revenue", "Q4 2025", "ttm").value == pytest.approx(460.0)
    assert builder.point("net_margin", "Q4 2025", "ttm").value == pytest.approx(46.0 / 460.0)


def test_company_metrics_and_the_trailing_view_withhold_the_later_figure_too(monkeypatch):
    from api.services.financial_values import FinancialValueBuilder
    from tests.test_earnings_meaning_acceptance import _adapt_tables
    builder = FinancialValueBuilder(_adapt_tables(monkeypatch, tables(filed_q4={"Revenues": 460}), "TEST", CIK))
    revenue = builder.flow("revenue", "Q1 2026", "ttm")
    assert (revenue.value, revenue.reason) == (None, LATER_NOTE)
    assert builder.flow("net_income", "Q1 2026", "ttm").value == pytest.approx(50.0)


def test_the_metrics_path_keeps_a_reconciled_later_window(monkeypatch):
    from api.services.financial_values import FinancialValueBuilder
    from tests.test_earnings_meaning_acceptance import _adapt_tables
    builder = FinancialValueBuilder(_adapt_tables(monkeypatch, tables(), "TEST", CIK))
    assert builder.flow("revenue", "Q1 2026", "ttm").value == pytest.approx(500.0)
