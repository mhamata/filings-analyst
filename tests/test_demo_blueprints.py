"""The remaining Report actions preserve requested scope and source closure."""
import re

import pytest

from fa import analytics, demo_data, demo_financials, statements


def review_question(ticker):
    return f"Run an analytical review of {ticker}'s filed statements"


def peer_question(first, second):
    return f"Compare {first} with {second} on growth, margins and cash"


def changes_question(ticker):
    return f"What changed in {ticker}'s risk factors between its two latest 10-Ks?"


@pytest.mark.parametrize("question,route,frame", [
    (review_question("AAPL"), "analysis", "analytical_review"),
    (peer_question("MSFT", "AAPL"), "analysis", "peer_comparison"),
    (changes_question("AAPL"), "comparison", "filing_changes"),
])
def test_each_remaining_blueprint_returns_its_requested_report(question, route, frame):
    result = demo_data.answer(question)
    assert (result["route"], result["report"]["frame"]["key"], result["is_synthetic"]) == (route, frame, True)


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_reviews_and_peer_comparisons_have_recomputable_issuer_bound_evidence(ticker):
    for question in (review_question(ticker), peer_question(ticker, "MSFT" if ticker != "MSFT" else "AAPL")):
        result = demo_data.answer(question)
        values, owners = {}, {}
        for source in result["citations"]:
            identifier = source["n"]
            assert identifier not in values
            if source["derived"]:
                assert analytics.recompute(source, values) == pytest.approx(source["value"])
                assert all(owners[child] == source["ticker"] for child in source["inputs"])
            values[identifier], owners[identifier] = source["value"], source["ticker"]
        assert set(re.findall(r"\[([FD]\d+)\]", result["answer"])) <= values.keys()


@pytest.mark.parametrize("question", [review_question("AAPL"), peer_question("MU", "HOOD")])
def test_every_numeric_source_is_an_exact_shared_statement_cell_for_its_own_issuer(question):
    result = demo_data.answer(question)
    for ticker in {source["ticker"] for source in result["citations"]}:
        tables = demo_financials.built_statements(ticker, statements.Horizon(8, 5))
        expected = {(entry["line"], entry["cell"]["start"] or None, entry["cell"]["end"],
            entry["unit"], entry["cell"]["value"]) for entry in statements.number_cells(tables)}
        assert all((source["key"], source["start"], source["end"], source["unit"], source["value"]) in expected
            for source in result["report"]["sources"] if source["ticker"] == ticker)


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_review_checks_are_computed_from_the_shared_books_without_claiming_an_audit(ticker):
    result = demo_data.answer(review_question(ticker))
    by_key = {source["key"]: source for source in result["citations"]}
    # Exact recomputation is checked separately; binary arithmetic can leave
    # a residual well below one cent when EPS is multiplied by share count.
    assert all(by_key[key]["value"] == pytest.approx(0, abs=0.01) for key in ("balance_sheet_gap", "cash_flow_gap", "eps_gap"))
    assert all(key in by_key for key in ("accruals_ratio", "sbc_to_revenue", "cash_conversion", "dso"))
    assert "not an audit or assurance" in result["answer"] and "Auditor opinions" in result["answer"]


def test_annual_screen_keeps_its_own_annual_period_and_never_appears_under_a_quarter_headline():
    result = demo_data.answer(review_question("AAPL"))
    screen = next(source for source in result["citations"] if source["key"] == "m_score")
    assert (screen["period_label"], screen["start"], screen["end"]) == ("FY2025", "2025-01-01", "2025-12-31")
    assert "for FY2025" in result["answer"] and result["report"]["headline"] == []


def test_robinhood_review_withholds_unsupported_screen_and_cycle_inputs():
    result = demo_data.answer(review_question("HOOD"))
    assert "Beneish M-score is unavailable" in result["answer"]
    assert not {"m_score", "dio", "dpo", "cash_conversion_cycle"} & {source["key"] for source in result["citations"]}


def test_peer_table_preserves_requested_order_instead_of_the_fixture_dictionary_order():
    result = demo_data.answer(peer_question("MU", "AAPL"))
    assert [company["ticker"] for company in result["report"]["companies"]] == ["MU", "AAPL"]


def test_robinhood_missing_gross_margin_is_a_missing_peer_cell_not_zero():
    result = demo_data.answer(peer_question("HOOD", "F"))
    margin = next(row for row in result["report"]["peer_table"] if row["metric"] == "gross_margin")
    assert [value["ticker"] for value in margin["values"]] == ["F"]
    assert any("Gross margin is unavailable for HOOD" in note for note in result["report"]["notes"])


def test_every_peer_cell_opens_its_exact_company_period_value_and_unit():
    result = demo_data.answer(peer_question("MSFT", "AAPL"))
    evidence = {source["n"]: source for source in result["citations"]}
    cells = [value for row in result["report"]["peer_table"] for value in row["values"]]
    assert all(all(cell[key] == evidence[cell["evidence_id"]][key]
        for key in ("ticker", "company", "period_label", "value", "unit")) for cell in cells)


@pytest.mark.parametrize("question", [peer_question("AAPL", "XYZ"), peer_question("XYZ", "MU"),
    peer_question("AAPL", "AAPL"), peer_question("AAPL and TSLA", "MSFT"),
    peer_question("AAPL and XYZ", "MSFT"), "Run an analytical review of AAPL and XYZ's filed statements",
    "Run an analytical review of AAPL and MSFT's filed statements", changes_question("AAPL and TSLA")])
def test_unsupported_or_ambiguous_company_scope_never_substitutes_a_single_company_answer(question):
    result = demo_data.answer(question)
    assert result["route"] == "out_of_scope" and not result.get("report") and result["citations"] == []


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_changes_report_keeps_exact_requested_company_and_two_fictional_annual_identities(ticker):
    result = demo_data.answer(changes_question(ticker))
    assert [source["accession"] for source in result["citations"]] == [f"demo-{ticker}-10-K-2025", f"demo-{ticker}-10-K-2024"]
    assert all(source["ticker"] == ticker and source["is_synthetic"] and source["url"] is None for source in result["citations"])
    assert "not a complete redline" in result["answer"] and "does not prove a business risk" in result["answer"]


def test_changes_quotes_come_verbatim_from_the_corresponding_source_text():
    result = demo_data.answer(changes_question("TSLA"))
    sources = {str(source["n"]): source["evidence_span"]["text"] for source in result["citations"]}
    quotes = re.findall(r'“([^”]+)” \[(\d+)\]', result["answer"])
    assert quotes and all(quote in sources[identifier] for quote, identifier in quotes)


@pytest.mark.parametrize("question", [review_question("AAPL"), peer_question("AAPL", "MSFT")])
def test_numeric_blueprints_do_not_invent_live_filings_or_source_urls(question):
    result = demo_data.answer(question)
    assert result["report"]["filing_count"] == 0
    assert all(source["is_synthetic"] and source["form"] == "SYNTHETIC" and source["accession"] is None
        and source["url"] is None and source["source_url"] is None for source in result["citations"])


def test_the_original_capex_comparison_retains_its_distinct_route():
    result = demo_data.answer("Compare Microsoft's and Alphabet's capital expenditures for the last fiscal year.")
    assert result["route"] == "comparison" and not result.get("report")


@pytest.mark.parametrize("question", [
    "What changed in AAPL risk factors between FY2023 and FY2022?",
    "Run an analytical review of AAPL's 2024 statements",
    "Run an analytical review of AAPL's prior quarter",
])
def test_explicit_historical_period_requests_do_not_silently_receive_the_current_blueprint(question):
    result = demo_data.answer(question)
    assert result["route"] == "out_of_scope" and "no other period is substituted" in result["answer"]
