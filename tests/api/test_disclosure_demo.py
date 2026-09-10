"""Company-specific disclosure examples stay fictional, source-bound and coherent."""
from datetime import date
from decimal import Decimal

import pytest

from api.services import company_disclosures
from api.services.disclosure_demo import disclosure_text
from fa import demo_data, demo_financials


def parsed(ticker, period="2026-Q2"):
    company = demo_data.COMPANIES[ticker]
    text = disclosure_text(period, ticker=ticker)
    block = {"id": 101, "candidate_id": 101, "candidate_ordinal": 1, "ordinal": 1,
        "document_id": 22, "text": text, "cik": company.cik, "accession": "demo-disclosure-fixture",
        "form": "10-Q" if "Q" in period else "10-K", "filing_date": date(2026, 8, 3),
        "report_date": date(2026, 6, 30), "filename": "synthetic.htm", "doc_type": "primary",
        "url": None, "section_label": "DISCLOSURES"}
    return company_disclosures._build_tables(ticker, company.name, [block], True)


@pytest.mark.parametrize("ticker", list(demo_data.COMPANIES))
@pytest.mark.parametrize("period", ["2024", "2025", "2026-Q1", "2026-Q2"])
def test_every_printed_revenue_total_and_its_categories_close_to_the_shared_books(ticker, period):
    table = next(table for table in parsed(ticker, period) if table.category == "segments")
    books = demo_financials.quarterly_books(ticker)
    for index, column in enumerate(table.periods):
        end = date.fromisoformat(column.end)
        selected = [book for book in books if book["end"].year == end.year and (column.months == 12 or book["end"] == end)]
        revenue = sum(book["values"]["revenue"] for book in selected)
        printed = [Decimal(row.cells[index].printed.replace(",", "")) * 1_000_000 for row in table.rows]
        assert (sum(printed[:-1]), printed[-1]) == (revenue, revenue)


@pytest.mark.parametrize("ticker,labels", [
    ("AAPL", {"Products", "Services"}),
    ("HOOD", {"Transaction-based revenues", "Net interest revenues", "Gold subscribers (millions)"}),
    ("F", {"Ford Blue", "Ford Model e", "Ford Pro", "Wholesale units (thousands)"}),
    ("MU", {"Compute and Networking", "HBM revenue (USD millions)", "DRAM share of revenue (percentage)"}),
])
def test_company_labels_replace_unrelated_generic_customer_examples(ticker, labels):
    found = {row.label for table in parsed(ticker) for row in table.rows}
    assert labels <= found and "Example platform" not in found and "Example subscribers (millions)" not in found


@pytest.mark.parametrize("ticker", list(demo_data.COMPANIES))
def test_table_titles_keep_short_headings_instead_of_unit_explanations(ticker):
    assert all(table.title.startswith(("Example segment / revenue-category table", "Example key performance indicators"))
        for table in parsed(ticker))


def test_brokerage_customer_counts_and_custody_dollars_keep_separate_units():
    rows = {row.label: row for table in parsed("HOOD") for row in table.rows}
    assert [(rows[label].cells[0].value, rows[label].cells[0].unit, rows[label].cells[0].period_kind) for label in (
        "Funded customers (millions)", "Assets under custody (USD millions)", "Net deposits (USD millions)")] == [
        (25_600_000, "customers", "instant"), (190_000_000_000, "USD", "instant"), (12_500_000_000, "USD", "duration")]


def test_vehicle_units_and_energy_units_never_receive_a_dollar_scale():
    rows = {row.label: row for table in parsed("TSLA") for row in table.rows}
    assert [(rows[label].cells[0].value, rows[label].cells[0].unit) for label in (
        "Vehicle deliveries (thousands)", "Energy storage deployed (GWh)")] == [(462_000, "deliveries"), (9.4, "GWh")]


def test_installed_base_has_an_annual_source_without_interpolated_quarters():
    annual = [row for table in parsed("AAPL", "2025") for row in table.rows if "installed base" in row.label]
    quarterly = [row for table in parsed("AAPL", "2026-Q2") for row in table.rows if "installed base" in row.label]
    assert len(annual) == 1 and annual[0].cells[0].period_kind == "instant" and quarterly == []


def test_explicit_fictional_discontinuation_keeps_last_supplied_membership_values():
    rows = {row.label: row for table in parsed("NFLX") for row in table.rows}
    row = rows["Average paid memberships (millions)"]
    assert [cell.value for cell in row.cells] == [None, None, 250_200_000] and "January 1, 2025" in row.definition


def test_product_and_service_margin_examples_reconcile_to_the_shared_gross_profit():
    rows = {row.label: row for table in parsed("AAPL") for row in table.rows}
    book = demo_financials.quarterly_books("AAPL")[-1]["values"]
    blended = .75 * rows["Products gross margin (percentage)"].cells[0].value + .25 * rows["Services gross margin (percentage)"].cells[0].value
    assert blended / 100 == pytest.approx(float(book["gross_profit"] / book["revenue"]), abs=1e-8)


@pytest.mark.parametrize("ticker,label", [("AAPL", "Products"), ("HOOD", "Transaction-based revenues"), ("F", "Ford Pro"), ("MU", "Compute and Networking")])
def test_reader_opens_the_exact_demo_document_and_disclosure_chunk(demo_client, ticker, label):
    output = demo_client.get(f"/api/companies/{ticker}/disclosures").json()
    table = next(table for table in output["tables"] if any(row["label"] == label for row in table["rows"]))
    source = next(citation for citation in table["bundle"]["citations"] if citation["n"] == table["evidence_id"])
    response = demo_client.get(f"/api/documents/{ticker}/{table['filing']['accession']}", params={
        "item": "DISCLOSURES", "document_id": table["filing"]["document_id"], "chunk_id": source["chunk_ids"][0]})
    page = response.json()
    assert response.status_code == 200 and page["filing"]["document_id"] == table["filing"]["document_id"]
    assert source["chunk_ids"][0] in [chunk for block in page["blocks"] for chunk in block["chunk_ids"]]
    assert any(label + " |" in block["text"] for block in page["blocks"]) and output["is_synthetic"]


@pytest.mark.parametrize("ticker", list(demo_data.COMPANIES))
def test_company_examples_disclose_fictional_values_and_calendar_dates(ticker):
    text = disclosure_text("2026-Q2", ticker=ticker)
    assert "not actual company results" in text and "issuer's fiscal calendar" in text and "fictional" in text.lower()


def test_unknown_demo_companies_do_not_borrow_another_companys_disclosures():
    with pytest.raises(LookupError):
        disclosure_text("2026-Q2", ticker="UNKNOWN")


def test_unavailable_demo_periods_are_not_clipped_to_another_quarter():
    with pytest.raises(ValueError):
        disclosure_text("2027-Q1", ticker="AAPL")
