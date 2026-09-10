"""Statement demos show the requested books and close every evidence reference."""
import re

import pytest

from fa import analytics, demo_data, demo_financials

QUESTIONS = {
    "income": "Analyze AAPL's income statement",
    "balance": "How strong is AAPL's balance sheet?",
    "cash_flow": "Analyze AAPL's cash flow statement",
}


# These assertions replace brittle F1/D1 IDs with the actual source contract.
@pytest.mark.parametrize("statement,charts,first_key", [
    ("income", {"income", "margins"}, "revenue"),
    ("balance", {"balance"}, "cash_and_securities"),
    ("cash_flow", {"cash_flow"}, "operating_cash_flow"),
])
def test_each_statement_blueprint_returns_its_own_headline_and_charts(statement, charts, first_key):
    result = demo_data.answer(QUESTIONS[statement])
    report = result["report"]
    assert (result["route"], report["statements"], set(report["series"]), report["headline"][0]["key"]) == (
        "analysis", [statement], charts, first_key)


def test_an_ordinary_revenue_question_keeps_its_numeric_route():
    assert demo_data.answer("What was Apple's revenue last quarter?")["route"] != "analysis"


@pytest.mark.parametrize("statement", QUESTIONS)
def test_all_current_prior_and_change_cells_have_matching_exact_evidence(statement):
    result = demo_data.answer(QUESTIONS[statement])
    citations = {citation["n"]: citation for citation in result["citations"]}
    cells = [cell for row in result["report"]["headline"] for cell in (row["latest"], row["prior"], row["change"]) if cell]
    assert all(citations[cell["evidence_id"]]["value"] == cell["value"]
        and citations[cell["evidence_id"]]["unit"] == cell["unit"]
        and ("period_label" not in cell or citations[cell["evidence_id"]]["period_label"] == cell["period_label"]) for cell in cells)


@pytest.mark.parametrize("statement", QUESTIONS)
def test_every_formula_closes_over_recomputable_inputs_and_no_missing_markers(statement):
    result = demo_data.answer(QUESTIONS[statement])
    citations = {citation["n"]: citation for citation in result["citations"]}
    values = {}
    for identifier, citation in citations.items():
        if citation["derived"]:
            assert analytics.recompute(citation, values) == pytest.approx(citation["value"])
        values[identifier] = citation["value"]
    assert set(re.findall(r"\[([FD]\d+)\]", result["answer"])) <= citations.keys()


@pytest.mark.parametrize("statement", QUESTIONS)
def test_chart_points_have_exact_period_and_value_bindings(statement):
    result = demo_data.answer(QUESTIONS[statement])
    citations = {citation["n"]: citation for citation in result["citations"]}
    points = [(period, value, identifier) for chart in result["report"]["series"].values() for line in chart["lines"]
        for period, value, identifier in zip(chart["periods"], line["values"], line["evidence_ids"])]
    assert all(identifier is not None and (citations[identifier]["period_label"], citations[identifier]["value"]) == (period, value)
        for period, value, identifier in points if value is not None)


@pytest.mark.parametrize("statement", QUESTIONS)
def test_report_sources_match_the_same_quarterly_books_used_by_financials(statement):
    result = demo_data.answer(QUESTIONS[statement])
    books = {book["end"].isoformat(): book for book in demo_financials.quarterly_books("AAPL")}
    assert all(source["value"] == float(books[source["end"]]["values"][source["key"]])
        for source in result["report"]["sources"])


@pytest.mark.parametrize("statement", QUESTIONS)
def test_structured_source_spans_retain_exact_dates_for_source_cards_and_pins(statement):
    result = demo_data.answer(QUESTIONS[statement])
    sources = [citation for citation in result["citations"] if not citation["derived"]]
    assert all((source["evidence_span"]["start_date"], source["evidence_span"]["end_date"])
        == (source["period_start"], source["period_end"]) for source in sources)


def test_report_source_cards_keep_readable_metric_labels_and_exact_concepts():
    result = demo_data.answer(QUESTIONS["balance"])
    sources = [citation for citation in result["citations"] if not citation["derived"]]
    assert all(source["metric"] == source["label"] and source["concept"] == source["evidence_span"]["concept"] for source in sources)


@pytest.mark.parametrize("statement", QUESTIONS)
def test_synthetic_reports_never_claim_a_filed_source_or_real_document(statement):
    result = demo_data.answer(QUESTIONS[statement])
    assert result["is_synthetic"] and result["report"]["is_synthetic"] and result["report"]["filing_count"] == 0
    assert all(citation["is_synthetic"] and citation["url"] is None and citation["source_url"] is None
        and citation["accession"] is None and citation["value"] is not None for citation in result["citations"])


@pytest.mark.parametrize("statement", QUESTIONS)
def test_synthetic_reports_explain_their_fixed_calendar_window_and_inference_limits(statement):
    result = demo_data.answer(QUESTIONS[statement])
    assert all(phrase in result["answer"] for phrase in ("Synthetic demo fixture", "fictional calendar-quarter books", "no management explanation"))


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_every_supported_company_has_closed_statement_report_calculations(ticker):
    for question in QUESTIONS.values():
        result = demo_data.answer(question.replace("AAPL", ticker))
        values = {}
        for citation in result["citations"]:
            if citation["derived"]:
                assert analytics.recompute(citation, values) == pytest.approx(citation["value"])
            values[citation["n"]] = citation["value"]


@pytest.mark.parametrize("ticker,name", [("F", "Ford"), ("MU", "Micron"), ("HOOD", "Robinhood")])
def test_remaining_calendar_companies_are_selectable_by_ticker_and_name(ticker, name):
    assert (demo_data.find_tickers(f"Analyze {ticker}'s income statement"), demo_data.find_tickers(f"Analyze {name}'s income statement")) == ([ticker], [ticker])


@pytest.mark.parametrize("ticker", ["F", "MU", "HOOD"])
def test_new_company_capex_answers_match_their_exact_annual_statement_sample(ticker):
    books = demo_financials.quarterly_books(ticker)
    annual = sum(book["values"]["capex"] for book in books if book["end"].year == 2025)
    assert float(annual) == demo_data.CAPEX_FY2025_B[ticker] * 1_000_000_000


def test_robinhoods_unsupported_gross_margin_stays_missing_in_series_and_overview():
    overview = demo_data.overview("HOOD")
    assert (demo_data.series("HOOD", "gross_margin"), overview["gross_margin"], overview["gross_margin_pp"]) == ([None] * 8, None, None)


def test_robinhoods_gross_margin_question_explains_the_missing_fixture_without_a_numeric_source():
    result = demo_data.answer("What was HOOD's gross margin last quarter?")
    assert result["route"] == "out_of_scope" and result["citations"] == [] and "unavailable" in result["answer"]


def test_robinhoods_income_report_omits_unsupported_gross_margin_and_explains_why():
    result = demo_data.answer("Analyze HOOD's income statement")
    assert all(row["key"] != "gross_margin" for row in result["report"]["headline"]) and "Gross margin is unavailable" in result["answer"]
