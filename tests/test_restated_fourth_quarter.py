"""A fourth quarter is not derived across a restatement its quarters may not share (S4.9).

derive_q4 computes Q4 as the filed year minus its first three quarters. When
the year's amount is a restatement filed after one or more of those quarters
(it differs from the amount first filed for the year), the difference can mix
two presentations: GPN's FY2024, recast in a 10-K filed in 2026, minus a
first quarter as filed in 2024 gave a fourth quarter of 1,347M instead of
about 1,933M. Under the 2026-09-08 earnings attribution decision a derivation
needs compatible inputs, so that fourth quarter is withheld, not recovered,
with a note; its column stays, and every trailing figure and calculation that
needs it is withheld by the existing completeness rules. Quarters restated in
the same or a later filing than the year, and a year equal to its original
amount, derive Q4 as before. The Rust mirror's tests carry the same names.
"""
from datetime import date

import pytest

from fa import analytics, facts, fiscal_identity, statements
from fa.statements import Horizon

CIK = 1123360
QUARTERS_2024 = [(date(2024, 1, 1), date(2024, 3, 31), 100.0, date(2024, 4, 30), "0001123360-24-000011"),
                 (date(2024, 4, 1), date(2024, 6, 30), 110.0, date(2024, 7, 30), "0001123360-24-000022"),
                 (date(2024, 7, 1), date(2024, 9, 30), 120.0, date(2024, 10, 30), "0001123360-24-000033")]
QUARTERS_2025 = [(date(2025, 1, 1), date(2025, 3, 31), 90.0, date(2025, 4, 30), "0001123360-25-000011"),
                 (date(2025, 4, 1), date(2025, 6, 30), 95.0, date(2025, 7, 30), "0001123360-25-000022"),
                 (date(2025, 7, 1), date(2025, 9, 30), 100.0, date(2025, 10, 30), "0001123360-25-000033")]
ORIGINAL_10K = ("0001123360-25-000005", date(2025, 2, 13))
RESTATING_10K = ("0001123360-26-000008", date(2026, 2, 20))


def row(concept, start, end, value, *, form, filed, accession):
    return {"concept": concept, "unit": "USD", "val": value, "start_date": start, "end_date": end,
            "frame": None, "form": form, "filed": filed, "accession": accession, "primary_doc": "doc.htm"}


def year_rows(concept="Revenues", *, original=460.0, restated=400.0):
    """The FY2024 amount as first filed and as restated in the next 10-K, and FY2025."""
    return [row(concept, date(2024, 1, 1), date(2024, 12, 31), original, form="10-K",
                filed=ORIGINAL_10K[1], accession=ORIGINAL_10K[0]),
            row(concept, date(2024, 1, 1), date(2024, 12, 31), restated, form="10-K",
                filed=RESTATING_10K[1], accession=RESTATING_10K[0]),
            row(concept, date(2025, 1, 1), date(2025, 12, 31), 390.0, form="10-K",
                filed=RESTATING_10K[1], accession=RESTATING_10K[0])]


def quarter_rows(concept="Revenues", quarters=QUARTERS_2024 + QUARTERS_2025):
    return [row(concept, start, end, value, form="10-Q", filed=filed, accession=accession)
            for start, end, value, filed, accession in quarters]


def restated():
    """GPN's shape, as Rust's restated_year(): the annual row, the original, the quarters."""
    original, annual, _next_year = year_rows(original=10_106.0, restated=7_736.0)
    quarters = [row("Revenues", date(2024, 1, 1), date(2024, 3, 31), 2_420.0, form="10-Q", filed=date(2025, 4, 30), accession="a"),
                row("Revenues", date(2024, 4, 1), date(2024, 6, 30), 2_570.0, form="10-Q", filed=date(2025, 7, 30), accession="b"),
                row("Revenues", date(2024, 7, 1), date(2024, 9, 30), 1_998.0, form="10-Q", filed=date(2025, 10, 30), accession="c")]
    return annual, original, quarters


# ------------------------------------------------------------ derive_q4 --

def test_a_year_restated_after_its_quarters_withholds_the_derived_fourth_quarter():
    annual, original, quarters = restated()
    assert facts.derive_q4(annual, quarters, original) is None
    assert facts.restated_after_quarters(annual, quarters, original)


def test_a_year_equal_to_its_original_amount_still_derives_the_fourth_quarter():
    annual, original, quarters = restated()
    same = dict(original, val=annual["val"])
    assert facts.derive_q4(annual, quarters, same)["val"] == 748.0


def test_quarters_restated_in_the_same_filing_as_the_year_still_derive_the_fourth_quarter():
    annual, original, quarters = restated()
    quarters = [dict(quarter, filed=annual["filed"]) for quarter in quarters]
    assert facts.derive_q4(annual, quarters, original)["val"] == 748.0


def test_quarters_restated_in_a_later_filing_than_the_year_still_derive_the_fourth_quarter():
    annual, original, quarters = restated()
    quarters = [dict(quarter, filed=date(2026, 5, 1)) for quarter in quarters]
    assert facts.derive_q4(annual, quarters, original)["val"] == 748.0


def test_one_quarter_filed_before_the_restated_year_is_enough_to_withhold():
    annual, original, quarters = restated()
    quarters = [dict(quarters[0], filed=date(2025, 4, 30))] + [dict(q, filed=annual["filed"]) for q in quarters[1:]]
    assert facts.derive_q4(annual, quarters, original) is None


def test_without_an_original_row_the_fourth_quarter_is_derived_as_before():
    annual, _original, quarters = restated()
    assert facts.derive_q4(annual, quarters)["val"] == 748.0
    assert facts.derive_q4(annual, quarters, None)["val"] == 748.0


def test_the_original_is_the_earliest_periodic_row_of_the_same_concept_and_dates():
    first, restated_year, _next = year_rows()
    candidates = [restated_year, first,
                  dict(first, form="8-K", filed=date(2024, 2, 1), accession="8k"),
                  dict(first, concept="RevenueFromContractWithCustomerExcludingAssessedTax", filed=date(2024, 2, 1)),
                  dict(first, start_date=date(2024, 1, 2), filed=date(2024, 2, 1))]
    assert facts.original_annual(restated_year, candidates) is first
    assert facts.original_annual(restated_year, [dict(first, form="8-K")]) is None


# ------------------------------------------------- statement and notes --

def identities():
    def own(end, year, focus, accession):
        form = "10-K" if focus == "FY" else "10-Q"
        return {"cik": CIK, "filing_cik": CIK, "accession": accession, "filing_accession": accession,
                "end_date": end.isoformat(), "report_date": end.isoformat(), "form": form,
                "filing_form": form, "fy": year, "fp": focus}
    names = [own(end, 2024, f"Q{index}", accession) for index, (_, end, _v, _f, accession) in enumerate(QUARTERS_2024, 1)]
    names += [own(end, 2025, f"Q{index}", accession) for index, (_, end, _v, _f, accession) in enumerate(QUARTERS_2025, 1)]
    names += [own(date(2024, 12, 31), 2024, "FY", ORIGINAL_10K[0]), own(date(2025, 12, 31), 2025, "FY", RESTATING_10K[0])]
    return fiscal_identity.resolve_identities(names)


def income(rows):
    return statements.build_from_rows(rows, "income", Horizon(8, 2), cik=CIK, year_end_month=12,
                                      fiscal_identities=identities())


def line(table, key):
    return next(item for item in table["lines"] if item["key"] == key)


NOTE = ("Revenue for Q4 2024 is withheld. It would be the year minus its first three quarters, but the year, "
        "400 USD in 0001123360-26-000008 (10-K, filed 2026-02-20), restates the amount first filed for it, "
        "460 USD in 0001123360-25-000005 (10-K, filed 2025-02-13), and was filed after quarters that come from "
        "0001123360-24-000011 (10-Q, filed 2024-04-30), 0001123360-24-000022 (10-Q, filed 2024-07-30) and "
        "0001123360-24-000033 (10-Q, filed 2024-10-30). Quarters filed before the restated year are not shown "
        "to share its restatement, so the difference is not shown as a fourth quarter, and no calculation uses it.")


def test_the_withheld_fourth_quarter_keeps_its_column_and_explains_the_empty_cell():
    table = income(quarter_rows() + year_rows())
    revenue = line(table, "revenue")
    assert [period["label"] for period in table["periods"] if period["kind"] == "quarter"] == [
        "Q1 2024", "Q2 2024", "Q3 2024", "Q4 2024", "Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025"]
    assert revenue["cells"]["Q:2024-12-31"] is None
    assert revenue["missing_reasons"] == {"Q:2024-12-31": NOTE}


def test_the_statement_flags_name_the_year_the_original_and_the_quarters():
    flags = income(quarter_rows() + year_rows())["flags"]
    assert flags["withheld_quarters"] == [{
        "line": "revenue", "period": "Q:2024-12-31",
        "annual": {"value": 400.0, "accession": RESTATING_10K[0], "form": "10-K", "filed": "2026-02-20"},
        "original": {"value": 460.0, "accession": ORIGINAL_10K[0], "form": "10-K", "filed": "2025-02-13"},
        "quarters": [{"value": value, "accession": accession, "form": "10-Q", "filed": filed.isoformat()}
                     for _s, _e, value, filed, accession in QUARTERS_2024],
        "note": NOTE}]


def test_a_year_equal_to_its_original_amount_derives_the_statement_quarter_as_before():
    table = income(quarter_rows() + year_rows(restated=460.0))
    cell = line(table, "revenue")["cells"]["Q:2024-12-31"]
    assert (cell["value"], cell["derived"]) == (130.0, True)
    assert "withheld_quarters" not in table["flags"]
    assert "missing_reasons" not in line(table, "revenue")


def test_net_income_is_not_recovered_from_the_nine_month_amount():
    nine = row("NetIncomeLoss", date(2024, 1, 1), date(2024, 9, 30), 33.0, form="10-Q",
               filed=date(2024, 10, 30), accession="0001123360-24-000033")
    rows = quarter_rows() + year_rows() + [
        dict(item, val=item["val"] / 10) for item in quarter_rows("NetIncomeLoss") + year_rows("NetIncomeLoss")] + [nine]
    net = line(income(rows), "net_income")
    assert net["cells"]["Q:2024-12-31"] is None
    assert net["missing_reasons"]["Q:2024-12-31"].startswith("Net income for Q4 2024 is withheld.")


def test_every_trailing_figure_that_needs_the_withheld_quarter_is_withheld():
    built = {kind: statements.build_from_rows(quarter_rows() + year_rows(), kind, Horizon(8, 2), cik=CIK,
                                              year_end_month=12, fiscal_identities=identities())
             for kind in statements.STATEMENTS}
    statements.number_cells(built)
    result = analytics.analyze(built)
    ttm = {fact["period_label"] for fact in result.derived if fact["key"] == "revenue_ttm"}
    assert ttm == {"Q4 2025"}


def test_the_q_and_a_fourth_quarter_is_withheld_with_a_note():
    from tests.test_periodic_form_facts import _FactsDatabase
    notes = []
    rows = facts.get_metric(_FactsDatabase(quarter_rows() + year_rows()), CIK, "revenue", period="quarter", n=8,
                            notes=notes)
    assert date(2024, 12, 31) not in [item["end_date"] for item in rows]
    assert [item["end_date"] for item in rows][:2] == [date(2025, 12, 31), date(2025, 9, 30)]
    assert notes == [NOTE.replace("Revenue for Q4 2024", "Revenue for the quarter ended 2024-12-31")]


def test_the_analysis_notes_explain_the_withheld_quarter_and_never_call_it_untagged():
    built = {kind: statements.build_from_rows(quarter_rows() + year_rows(), kind, Horizon(8, 2), cik=CIK,
                                              year_end_month=12, fiscal_identities=identities())
             for kind in statements.STATEMENTS}
    statements.number_cells(built)
    notes = analytics.analyze(built).notes
    assert NOTE in notes
    assert not any(note.startswith("Revenue is not tagged for") for note in notes)
    assert built["income"]["flags"]["missing_quarters"] == []
