"""Sample statements reconcile across views without acquiring filed identities."""
from decimal import Decimal

import pytest

from fa import demo_data, demo_financials, statements


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_sample_income_subtotals_reconcile_for_every_quarter(ticker):
    for book in demo_financials.quarterly_books(ticker):
        value = book["values"]
        if "gross_profit" in value:
            assert value["revenue"] - value["cost_of_revenue"] == value["gross_profit"]
        assert (value.get("gross_profit", value["revenue"]) - value["total_operating_expenses"],
                value["pretax_income"] - value["income_tax"]) == (value["operating_income"], value["net_income"])


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_sample_cash_and_equity_changes_close_across_quarters(ticker):
    books = demo_financials.quarterly_books(ticker)
    for before, after in zip(books, books[1:]):
        prior, value = before["values"], after["values"]
        assert (value["cash"] - prior["cash"], value["stockholders_equity"] - prior["stockholders_equity"]) == (
            value["operating_cash_flow"] + value["investing_cash_flow"] + value["financing_cash_flow"],
            value["net_income"] + value["share_based_compensation"] - value["dividends_paid"] - value["share_repurchases"])


@pytest.mark.parametrize("ticker", demo_data.COMPANIES)
def test_sample_assets_equal_liabilities_and_equity_without_negative_sample_cash(ticker):
    books = demo_financials.quarterly_books(ticker)
    assert all(book["values"]["total_assets"] == book["values"]["total_liabilities"] + book["values"]["stockholders_equity"]
               and min(book["values"]["cash"], book["values"]["ppe_net"], book["values"]["total_operating_expenses"]) > 0 for book in books)


def test_annual_income_and_cash_flows_equal_their_exact_sample_quarters():
    books = demo_financials.quarterly_books("AAPL")
    rows = demo_financials.raw_rows("AAPL")
    for key in ("revenue", "net_income", "operating_cash_flow", "capex", "financing_cash_flow"):
        concept = statements.line_item(key).concepts[0]
        for year in range(2021, 2026):
            annual = next(row for row in rows if row["concept"] == concept and row["start_date"].year == year
                          and (row["end_date"] - row["start_date"]).days > 350)
            assert annual["val"] == sum(book["values"][key] for book in books if book["end"].year == year)


def test_annual_sample_eps_uses_annual_weighted_shares_instead_of_summed_quarterly_eps():
    rows = demo_financials.raw_rows("AAPL")
    annual = {row["concept"]: row["val"] for row in rows if row["start_date"]
              and row["start_date"].year == 2025 and (row["end_date"] - row["start_date"]).days > 350}
    assert annual["EarningsPerShareDiluted"] == annual["NetIncomeLoss"] / annual["WeightedAverageNumberOfDilutedSharesOutstanding"]


@pytest.mark.parametrize("ticker", demo_data.CAPEX_FY2025_B)
def test_annual_capex_agrees_exactly_with_the_existing_ask_comparison(ticker):
    books = demo_financials.quarterly_books(ticker)
    assert sum(book["values"]["capex"] for book in books if book["end"].year == 2025) == Decimal(str(demo_data.CAPEX_FY2025_B[ticker])) * 1_000_000_000


def test_the_original_eight_quarter_income_series_remains_unchanged():
    books = demo_financials.quarterly_books("AAPL")[-8:]
    for key, source, factor in (("revenue", "revenue", Decimal(1_000_000_000)),
                                ("net_income", "net_income", Decimal(1_000_000_000)), ("eps_diluted", "eps", Decimal(1))):
        assert [book["values"][key] for book in books] == [Decimal(str(value)) * factor for value in demo_data.series("AAPL", source)]


def test_every_synthetic_source_lacks_a_filed_date_and_accession():
    assert {(row["form"], row["filed"], row["accession"], row["primary_doc"]) for row in demo_financials.raw_rows("AAPL")} == {
        ("SYNTHETIC", None, None, None)}


def test_an_unknown_company_never_borrows_another_companys_sample_books():
    with pytest.raises(LookupError):
        demo_financials.raw_rows("UNKNOWN")
