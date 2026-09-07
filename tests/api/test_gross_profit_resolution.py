"""Absent subtotals can be calculated without disguising their filed inputs."""
from copy import deepcopy
from datetime import date

import pytest

from api.financial_schemas import FinancialsOut
from api.runtime import Availability
from api.services import financials
from api.services.financial_values import FinancialValueBuilder
from fa import analytics, statements


def books(*, gross=None, cumulative=False, financing=None):
    """Use the real normalizer and citation builder over small filed-shape books."""
    rows = []
    ends = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    starts = ["2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01"]
    for concept, values in (("Revenues", [100, 200, 300, 400]), ("CostOfRevenue", [40, 100, 120, 180])):
        for index in range(4):
            aggregate = cumulative or index == 3
            rows.append({"concept": concept, "unit": "USD",
                "val": sum(values[:index + 1]) if aggregate else values[index],
                "start_date": date.fromisoformat(starts[0] if aggregate else starts[index]),
                "end_date": date.fromisoformat(ends[index]), "filed": date(2026, 2, 15),
                "form": "10-K" if index == 3 else "10-Q", "accession": f"0000000001-26-00000{index + 1}",
                "primary_doc": f"statement-{index + 1}.htm"})
    for quarter, value in (gross or {}).items():
        index = quarter - 1
        rows.append({"concept": "GrossProfit", "unit": "USD", "val": value,
            "start_date": date.fromisoformat(starts[index]), "end_date": date.fromisoformat(ends[index]),
            "filed": date(2026, 2, 15), "form": "10-Q" if quarter < 4 else "10-K",
            "accession": f"0000000001-26-00000{quarter}", "primary_doc": f"statement-{quarter}.htm"})
    for concept, quarter, value in financing or []:
        index = quarter - 1
        rows.append({"concept": concept, "unit": "USD", "val": value,
            "start_date": date.fromisoformat(starts[index]), "end_date": date.fromisoformat(ends[index]),
            "filed": date(2026, 2, 15), "form": "10-Q" if quarter < 4 else "10-K",
            "accession": f"0000000001-26-00000{quarter}", "primary_doc": f"statement-{quarter}.htm"})
    built = {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=1, year_end_month=12)
             for kind in statements.STATEMENTS}
    entries = statements.number_cells(built)
    analysis = analytics.analyze(built)
    company = {"ticker": "TEST", "company": "Filed-shaped test company", "cik": 1}
    citations = financials._evidence(company, built, analysis, entries, False)
    return FinancialsOut(**company, source="Offline filed-shaped test inputs", is_synthetic=False,
        availability=Availability.HEALTHY, message="Test fixture", statements=list(built.values()),
        calculations=analysis.derived, citations=citations)


def line(data, key):
    return next(row for table in data.statements if table.statement == "income" for row in table.lines if row.key == key)


def cell(data, key, quarter=2):
    period = next(period for period in data.statements[0].periods if period.label == f"Q{quarter} 2025")
    return line(data, key).cells[period.key]


def citation(data, key, quarter=2):
    identifier = cell(data, key, quarter).evidence_id
    return next(source for source in data.citations if str(source.n) == identifier)


def evaluate(builder, identifier):
    source = builder.citations[identifier]
    if not source.derived:
        return source.value
    values = {child: evaluate(builder, child) for child in source.inputs}
    op = source.evidence_span["op"]
    if op == "subtract":
        amounts = [values[child] for child in source.inputs]
        return amounts[0] - sum(amounts[1:])
    return analytics.recompute({"op": op, "inputs": source.inputs}, values)


def test_absent_subtotal_creates_explicit_subtraction_then_margin_with_same_issuer_leaves():
    builder = FinancialValueBuilder(books())
    point = builder.point("gross_margin", "Q2 2025", "quarterly")
    sources = builder.sources([point.evidence_id])
    assert (point.value, point.kind, evaluate(builder, point.evidence_id),
            [(source.value, source.evidence_span["concept"]) for source in sources if not source.derived],
            [source.evidence_span["op"] for source in sources if source.derived],
            {source.cik for source in sources}) == (
        .5, "derived", .5, [(200, "Revenues"), (100, "CostOfRevenue")], ["diff", "ratio"], {1})


def test_a_valid_filed_subtotal_keeps_priority_even_when_revenue_less_cost_differs():
    builder = FinancialValueBuilder(books(gross={2: 90}))
    point = builder.gross_profit("Q2 2025", "quarterly")
    assert (point.value, point.kind, builder.point("gross_margin", "Q2 2025", "quarterly").value) == (90, "filed", .45)


def test_ttm_sums_mixed_filed_and_derived_quarters_without_replacing_filed_values():
    builder = FinancialValueBuilder(books(gross={1: 45, 3: 165}))
    point = builder.point("gross_margin", "Q4 2025", "ttm")
    gross = builder.gross_profit("Q4 2025", "ttm")
    assert (gross.value, point.value, evaluate(builder, point.evidence_id), point.period_start, point.period_end) == (
        530, .53, .53, "2025-01-01", "2025-12-31")


def test_a_tagged_earlier_quarter_does_not_prevent_an_absent_current_subtotal():
    data = books(gross={1: 45})
    assert (line(data, "gross_profit").tagged,
            FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value) == (True, 100)


def test_nested_ytd_and_q4_sources_recompute_before_the_cross_concept_subtraction():
    builder = FinancialValueBuilder(books(cumulative=True))
    point = builder.point("gross_margin", "Q4 2025", "ttm")
    sources = builder.sources([point.evidence_id])
    assert (point.value, evaluate(builder, point.evidence_id),
            {source.value for source in sources if not source.derived},
            {source.evidence_span["op"] for source in sources if source.derived}) == (
        .56, .56, {100, 300, 600, 1000, 40, 140, 260, 440}, {"subtract", "diff", "sum", "ratio"})


@pytest.mark.parametrize("mode", ["quarterly", "ttm"])
def test_an_invalid_present_subtotal_never_falls_back_to_other_valid_inputs(mode):
    data = books(gross={2: 90})
    data.citations.remove(citation(data, "gross_profit"))
    builder = FinancialValueBuilder(data)
    assert builder.point("gross_margin", "Q2 2025" if mode == "quarterly" else "Q4 2025", mode).value is None


@pytest.mark.parametrize("reason", ["The complete calculation source graph is unavailable.", "Conflicting filed sources."])
def test_a_withheld_null_subtotal_preserves_its_source_failure(reason):
    data = books()
    line(data, "gross_profit").missing_reasons["Q:2025-06-30"] = reason
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


@pytest.mark.parametrize("fault", ["span_value", "span_boolean", "span_unit", "span_start", "span_end", "root_end",
    "root_unit", "root_cik", "root_ticker", "root_accession", "root_filed", "root_url", "cell_start", "cell_value", "cell_unit",
    "cell_accession", "cell_form", "cell_filed", "missing_source", "duplicate_source"])
def test_conflicting_cost_source_identity_or_period_withholds_the_calculated_subtotal(fault):
    data = books()
    source, value = citation(data, "cost_of_revenue"), cell(data, "cost_of_revenue")
    if fault == "span_value": source.evidence_span["value"] = 1
    elif fault == "span_boolean": source.evidence_span["value"] = True
    elif fault == "span_unit": source.evidence_span["unit"] = "EUR"
    elif fault == "span_start": source.evidence_span["start_date"] = "2025-01-01"
    elif fault == "span_end": source.evidence_span["period_end"] = "2024-06-30"
    elif fault == "root_end": source.period_end = "2024-06-30"
    elif fault == "root_unit": source.unit = "EUR"
    elif fault == "root_cik": source.cik = 2
    elif fault == "root_ticker": source.ticker = "OTHER"
    elif fault == "root_accession": source.accession = "0000000001-26-000099"
    elif fault == "root_filed": source.filed_date = "2025-01-01"
    elif fault == "root_url": source.url = source.source_url = "https://www.sec.gov/Archives/edgar/data/2/wrong/source.htm"
    elif fault == "cell_start": value.start = "2025-04-02"
    elif fault == "cell_value": value.value = 80
    elif fault == "cell_unit": value.unit = "EUR"
    elif fault == "cell_accession": value.accession = "0000000001-26-000099"
    elif fault == "cell_form": value.form = "10-K"
    elif fault == "cell_filed": value.filed = "2026-02-16"
    elif fault == "missing_source": data.citations.remove(source)
    else: data.citations.append(source.model_copy(deep=True))
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


@pytest.mark.parametrize("fault", ["duplicate_line", "duplicate_period", "same_key_period", "missing_key", "wrong_table_cik",
                                  "quarter_is_annual", "wrong_period_start", "missing_company_cik"])
def test_ambiguous_statement_geometry_does_not_establish_a_missing_subtotal(fault):
    data = books(); income = data.statements[0]
    period = next(period for period in income.periods if period.label == "Q2 2025")
    if fault == "duplicate_line": income.lines.append(line(data, "gross_profit").model_copy(deep=True))
    elif fault == "duplicate_period": income.periods.append(period.model_copy(deep=True))
    elif fault == "same_key_period": income.periods.append(period.model_copy(update={"label": "Other quarter"}))
    elif fault == "missing_key": line(data, "gross_profit").cells.pop(period.key)
    elif fault == "wrong_table_cik": income.cik = 2
    elif fault == "quarter_is_annual": period.kind = "annual"
    elif fault == "wrong_period_start": period.start = "2025-01-01"
    else: data.cik = None
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


@pytest.mark.parametrize("fault", ["gap", "overlap", "missing_quarter", "invalid_present_gross"])
def test_ttm_requires_four_complete_contiguous_individually_valid_subtotals(fault):
    data = books(gross={2: 90})
    if fault == "gap":
        source, value = citation(data, "revenue"), cell(data, "revenue")
        source.evidence_span["start_date"] = value.start = "2025-04-02"
    elif fault == "overlap":
        source, value = citation(data, "revenue"), cell(data, "revenue")
        source.evidence_span["start_date"] = value.start = "2025-03-31"
    elif fault == "missing_quarter": line(data, "cost_of_revenue").cells["Q:2025-09-30"] = None
    else: citation(data, "gross_profit").evidence_span["value"] = 91
    assert FinancialValueBuilder(data).point("gross_margin", "Q4 2025", "ttm").value is None


@pytest.mark.parametrize("fault", ["nested_value", "nested_unit", "nested_period", "nested_concept", "duplicate_input", "formula"])
def test_derived_q4_inputs_keep_their_full_valid_cumulative_source_partition(fault):
    data = books(cumulative=True)
    root = citation(data, "cost_of_revenue", 4)
    child = next(source for source in data.citations if str(source.n) == root.inputs[-1])
    if fault == "nested_value": child.value = child.evidence_span["value"] = 999
    elif fault == "nested_unit": child.unit = child.evidence_span["unit"] = "shares"
    elif fault == "nested_period": child.evidence_span["start_date"] = "2025-07-02"
    elif fault == "nested_concept": child.evidence_span["concept"] = "DifferentConcept"
    elif fault == "duplicate_input": child.inputs.append(child.inputs[-1]); child.evidence_span["inputs"] = child.inputs
    else: child.formula = child.evidence_span["formula"] = "Unknown operation"
    assert FinancialValueBuilder(data).gross_profit("Q4 2025", "quarterly").value is None


def test_zero_revenue_preserves_the_subtotal_but_withholds_an_undefined_margin():
    data = books()
    value, source = cell(data, "revenue"), citation(data, "revenue")
    value.value = source.value = source.evidence_span["value"] = 0
    builder = FinancialValueBuilder(data)
    assert (builder.gross_profit("Q2 2025", "quarterly").value,
            builder.point("gross_margin", "Q2 2025", "quarterly").value) == (-100, None)


def test_genuine_zero_and_negative_gross_profit_are_not_replaced_by_missing_values():
    values = []
    for cost in (200, 220):
        data = books(); value, source = cell(data, "cost_of_revenue"), citation(data, "cost_of_revenue")
        value.value = source.value = source.evidence_span["value"] = cost
        values.append(FinancialValueBuilder(data).point("gross_margin", "Q2 2025", "quarterly").value)
    assert values == [0, -.1]


def test_resolving_subtotals_never_mutates_the_statement_cells_or_original_citations():
    data = books(cumulative=True); before = deepcopy(data.model_dump())
    builder = FinancialValueBuilder(data)
    for period in builder.quarters:
        for mode in ("quarterly", "ttm"):
            builder.point("gross_margin", period.label, mode)
    assert data.model_dump() == before


@pytest.mark.parametrize("extra", [{"ticker": "OTHER"}, {"cik": 2}, {"cik": True}])
def test_optional_raw_source_issuer_fields_cannot_disagree_with_the_citation(extra):
    data = books()
    citation(data, "cost_of_revenue").evidence_span.update(extra)
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


@pytest.mark.parametrize("key,wrong_concept", [("cost_of_revenue", "Revenues"), ("revenue", "CostOfRevenue"),
                                             ("gross_profit", "OperatingIncomeLoss")])
def test_agreeing_raw_and_cited_concepts_still_have_to_belong_to_the_requested_line(key, wrong_concept):
    data = books(gross={2: 90}) if key == "gross_profit" else books()
    cell(data, key).concept = citation(data, key).evidence_span["concept"] = wrong_concept
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


def test_boolean_raw_zero_is_not_an_exact_numeric_source_value():
    data = books(); value, source = cell(data, "cost_of_revenue"), citation(data, "cost_of_revenue")
    value.value = source.value = 0
    source.evidence_span["value"] = False
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


@pytest.mark.parametrize("fault", ["invalid_accession", "accession_directory", "wrong_primary_document", "conflicting_cell_url", "future_filed"])
def test_the_exact_filed_document_cannot_be_replaced_by_a_directory_or_conflicting_identity(fault):
    data = books(); value, source = cell(data, "cost_of_revenue"), citation(data, "cost_of_revenue")
    if fault == "invalid_accession":
        value.accession = source.accession = "invalid"
        value.source_url = source.source_url = source.url = "https://www.sec.gov/Archives/edgar/data/1/invalid/statement.htm"
    elif fault == "accession_directory":
        value.source_url = source.source_url = source.url = "https://www.sec.gov/Archives/edgar/data/1/000000000126000002/"
    elif fault == "wrong_primary_document": value.primary_doc = "another-statement.htm"
    elif fault == "conflicting_cell_url": value.source_url = "https://www.sec.gov/Archives/edgar/data/1/000000000126000002/another.htm"
    else: value.filed = source.filed_date = "2099-07-30"
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


def test_actual_meta_quarter_uses_the_two_verified_filed_inputs_and_preserves_its_accession():
    # Two source rows from the locally verified META 2026 Q2 10-Q; no provider
    # or database is needed to reproduce the source/definition discrepancy.
    accession = "0001628280-26-050705"
    rows = [{"concept": concept, "val": value, "unit": "USD", "start_date": date(2026, 4, 1),
             "end_date": date(2026, 6, 30), "form": "10-Q", "filed": date(2026, 7, 30),
             "accession": accession, "primary_doc": "meta-20260630.htm"}
            for concept, value in [("RevenueFromContractWithCustomerExcludingAssessedTax", 60801000000),
                                   ("CostOfRevenue", 11330000000)]]
    built = {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=1326801, year_end_month=12)
             for kind in statements.STATEMENTS}
    entries = statements.number_cells(built); analysis = analytics.analyze(built)
    company = {"ticker": "META", "company": "Meta Platforms, Inc.", "cik": 1326801}
    citations = financials._evidence(company, built, analysis, entries, False)
    data = FinancialsOut(**company, source="Saved verified filing rows", is_synthetic=False,
        availability=Availability.HEALTHY, message="Offline actual-source regression", statements=list(built.values()),
        calculations=analysis.derived, citations=citations)
    builder = FinancialValueBuilder(data); point = builder.point("gross_margin", "Q2 2026", "quarterly")
    leaves = [source for source in builder.sources([point.evidence_id]) if not source.derived]
    assert (point.value, point.period_start, point.period_end, {source.accession for source in leaves},
            {source.value for source in leaves}, line(data, "gross_profit").cells["Q:2026-06-30"]) == (
        0.8136543806845282, "2026-04-01", "2026-06-30", {accession}, {60801000000, 11330000000}, None)


@pytest.mark.parametrize("concept", ["InterestIncomeExpenseNet", "NoninterestExpense", "ProvisionForLoanLeaseAndOtherLosses"])
@pytest.mark.parametrize("amount", [0, 173])
def test_separately_reported_financing_or_credit_activity_withholds_an_absent_subtotal(concept, amount):
    builder = FinancialValueBuilder(books(financing=[(concept, 2, amount)]))
    point = builder.gross_profit("Q2 2025", "quarterly")
    assert (point.value, point.reason, builder.point("gross_margin", "Q2 2025", "quarterly").reason) == (
        None, statements.GROSS_PROFIT_SCOPE_REASON, statements.GROSS_PROFIT_SCOPE_REASON)


def test_a_filed_gross_profit_subtotal_keeps_priority_when_financing_activity_is_present():
    builder = FinancialValueBuilder(books(gross={2: 90}, financing=[("ProvisionForLoanLeaseAndOtherLosses", 2, 173)]))
    point = builder.gross_profit("Q2 2025", "quarterly")
    assert (point.value, point.kind) == (90, "filed")


def test_a_single_unresolved_credit_quarter_prevents_a_mixed_ttm_subtotal():
    builder = FinancialValueBuilder(books(gross={1: 45, 3: 165}, financing=[("ProvisionForLoanLeaseAndOtherLosses", 2, 173)]))
    assert builder.gross_profit("Q4 2025", "ttm").value is None


@pytest.mark.parametrize("fault", ["withheld", "duplicate_line", "foreign_table", "missing_period", "wrong_unit"])
def test_unknown_or_conflicting_financial_activity_geometry_does_not_approve_the_fallback(fault):
    data = books(); activity = line(data, "net_interest_income")
    if fault == "withheld": activity.missing_reasons["Q:2025-06-30"] = "The complete calculation source graph is unavailable."
    elif fault == "duplicate_line": data.statements[0].lines.append(activity.model_copy(deep=True))
    elif fault == "foreign_table":
        data.statements[0].lines.remove(activity)
        data.statements[1].lines.append(activity)
    elif fault == "missing_period": activity.cells.pop("Q:2025-06-30")
    else: activity.unit = "shares"
    assert FinancialValueBuilder(data).gross_profit("Q2 2025", "quarterly").value is None


def test_a_prior_quarter_activity_marker_is_not_relabelled_as_a_current_quarter_disclosure():
    builder = FinancialValueBuilder(books(financing=[("ProvisionForLoanLeaseAndOtherLosses", 1, 173)]))
    assert builder.gross_profit("Q2 2025", "quarterly").value == 100
