"""Printed holder summaries preserve table geometry, class meaning and qualifiers."""
from datetime import date, datetime, timezone

import pytest

from api.services.ownership import extract_disclosures
from api.services.ownership_holders import disclosed_holders
from api.services import ownership_demo
from fa import demo_financials

NOW = datetime(2026, 9, 7, tzinfo=timezone.utc)
SOURCE = {"kind": "ownership", "form": "DEF 14A", "accession": "0000000001-26-000001", "filed": date(2026, 2, 1),
    "url": "https://www.sec.gov/Archives/edgar/data/1/proxy.htm"}


def table(rows, notes=""):
    html = f"<p>Table context as of January 2, 2026.</p><table>{rows}</table><p>{notes}</p>".encode()
    return extract_disclosures(html, SOURCE, NOW, True)[0]


SIMPLE = """<tr><td>Name of Beneficial Owner</td><td>Shares</td><td></td><td>Percent of Common Stock</td></tr>
<tr><td>Example Fund (1)</td><td>9,000,000</td><td></td><td>9.0%</td></tr>
<tr><td>Example Person (2)</td><td>100</td><td></td><td>&lt;1%</td></tr>
<tr><td>All directors and officers as a group</td><td>200</td><td></td><td>*</td></tr>"""


def test_blank_cells_do_not_shift_percentages_into_share_counts():
    rows, _notes = disclosed_holders([table(SIMPLE)])
    assert [(row.holder_name_as_printed, row.shares_as_printed, row.ownership_as_printed) for row in rows] == [
        ("Example Fund (1)", "9,000,000", "9.0%"), ("Example Person (2)", "100", "<1%")]


def test_group_ownership_is_not_listed_as_an_additional_independent_holder():
    rows, _notes = disclosed_holders([table(SIMPLE)])
    assert all("group" not in row.holder_name_as_printed for row in rows)


@pytest.mark.parametrize("shares,interest", [("See above", "Not applicable"), ("9,000", "See note"), ("See note", "9%")])
def test_explanatory_rows_are_not_promoted_to_holders(shares, interest):
    source = table(SIMPLE + f"<tr><td>Explanatory note</td><td>{shares}</td><td></td><td>{interest}</td></tr>")
    rows, _notes = disclosed_holders([source])
    assert [row.holder_name_as_printed for row in rows] == ["Example Fund (1)", "Example Person (2)"]


@pytest.mark.parametrize("interest", ["*", "&lt;1%", "9.0 % (1)", "9.0%†"])
def test_qualified_printed_markers_and_percentages_remain_visible(interest):
    source = table(SIMPLE.replace("&lt;1%", interest))
    rows, _notes = disclosed_holders([source])
    assert rows[1].ownership_as_printed == interest.replace("&lt;", "<")


@pytest.mark.parametrize("column", [1, 3])
def test_headers_combining_incompatible_classes_do_not_become_generic_columns(column):
    source = table(SIMPLE)
    source.rows[0][column] += " Class A Common Stock and Class B Common Stock"
    rows, notes = disclosed_holders([source])
    assert (rows, bool(notes)) == ([], True)


def test_a_holder_date_requires_its_own_unambiguous_named_footnote():
    source = table(SIMPLE, "(1) Example Fund holdings as of December 31, 2025. (2) See source details.")
    rows, _notes = disclosed_holders([source])
    assert [(row.observation_text, row.footnote_markers) for row in rows] == [("as of December 31, 2025", ["(1)"]), (None, ["(2)"])]


@pytest.mark.parametrize("note", ["(1) A different holder as of December 31, 2025.",
    "(1) Example Fund as of December 31, 2025 and as of June 30, 2025.",
    "(1) Example Fund as of December 31, 2025. (1) Example Fund as of June 30, 2025.", ""])
def test_ambiguous_footnotes_do_not_fall_back_to_the_table_context_date(note):
    rows, _notes = disclosed_holders([table(SIMPLE, note)])
    assert rows[0].observation_text is None


def test_class_specific_share_counts_follow_their_own_multirow_headers():
    source = table("""<tr><th rowspan="2">Name of Beneficial Owner</th><th colspan="2">Class A Common Stock</th><th colspan="2">Class B Common Stock</th></tr>
      <tr><th>Shares</th><th>Percent of class</th><th>Shares</th><th>Percent of class</th></tr>
      <tr><td>Example Fund</td><td>900</td><td>9%</td><td>40</td><td>4%</td></tr>""")
    rows, _notes = disclosed_holders([source])
    assert [(row.share_class_as_printed, row.shares_as_printed, row.ownership_as_printed, row.row_index) for row in rows] == [
        ("Class A Common Stock", "900", "9%", 2), ("Class B Common Stock", "40", "4%", 2)]


def test_voting_power_keeps_its_distinct_label_and_is_not_assigned_class_shares():
    source = table("""<tr><th>Name of Beneficial Owner</th><th>Class A Shares</th><th>Class B Shares</th><th>Percent of voting power</th></tr>
      <tr><td>Example Fund</td><td>900</td><td>40</td><td>15%</td></tr>""")
    rows, _notes = disclosed_holders([source])
    assert (rows[0].interest_label_as_printed, rows[0].shares_as_printed, rows[0].ownership_as_printed) == ("Percent of voting power", None, "15%")


def test_a_single_class_share_column_is_not_assigned_to_an_overall_voting_percentage():
    source = table("""<tr><th>Name of Beneficial Owner</th><th>Class A Shares</th><th>Percent of voting power</th></tr>
      <tr><td>Example Fund</td><td>900</td><td>15%</td></tr>""")
    rows, _notes = disclosed_holders([source])
    assert rows[0].shares_as_printed is None


@pytest.mark.parametrize("heading", ["Shares", "Total Shares of All Classes", "Aggregate shares across all classes"])
def test_a_generic_or_all_class_total_is_not_assigned_to_a_specific_share_class(heading):
    source = table(f"""<tr><th>Name of Beneficial Owner</th><th>{heading}</th><th>Percent of Class A</th></tr>
      <tr><td>Example Fund</td><td>1,000</td><td>5%</td></tr>""")
    rows, _notes = disclosed_holders([source])
    assert (rows[0].share_class_as_printed, rows[0].shares_as_printed, rows[0].ownership_as_printed) == ("Class A", None, "5%")


def test_equivalent_explicit_class_labels_keep_their_own_share_count():
    source = table("""<tr><th>Name of Beneficial Owner</th><th>Shares of Class A Common Stock</th><th>Percent of Class A</th></tr>
      <tr><td>Example Fund</td><td>1,000</td><td>5%</td></tr>""")
    rows, _notes = disclosed_holders([source])
    assert (rows[0].share_class_as_printed, rows[0].shares_as_printed) == ("Class A", "1,000")


@pytest.mark.parametrize("shared_column", ["shares", "percentage"])
def test_one_physical_value_spanning_different_owners_is_not_duplicated_into_holder_cards(shared_column):
    shared = 'rowspan="2"'
    source = table(f"""<tr><th>Name of Beneficial Owner</th><th>Shares</th><th>Percent of Common Stock</th></tr>
      <tr><td>Alice</td><td {shared if shared_column == 'shares' else ''}>1,000</td><td {shared if shared_column == 'percentage' else ''}>5%</td></tr>
      <tr><td>Bob</td><td>{'8%' if shared_column == 'shares' else '2,000'}</td></tr>""")
    rows, notes = disclosed_holders([source])
    assert (rows, bool(notes), len(source.rows)) == ([], True, 3)


def test_an_owner_name_spanning_two_rows_does_not_hide_separately_printed_values():
    source = table("""<tr><th>Name of Beneficial Owner</th><th>Shares</th><th>Percent of Common Stock</th></tr>
      <tr><td rowspan="2">Example Fund</td><td>1,000</td><td>5%</td></tr>
      <tr><td>2,000</td><td>8%</td></tr>""")
    rows, _notes = disclosed_holders([source])
    assert [(row.holder_name_as_printed, row.shares_as_printed, row.row_index) for row in rows] == [
        ("Example Fund", "1,000", 1), ("Example Fund", "2,000", 2)]


@pytest.mark.parametrize("different_owner", ["Example Fund II", "Example Fund Advisors", "Example Fund Holdings"])
def test_a_similarly_named_footnote_owner_does_not_donate_its_observation_date(different_owner):
    source = table(SIMPLE, f"(1) {different_owner} holdings as of December 31, 2025.")
    rows, _notes = disclosed_holders([source])
    assert rows[0].observation_text is None


def test_case_and_spacing_do_not_change_an_exact_named_observation():
    source = table(SIMPLE, "(1) EXAMPLE   FUND holdings as of December 31, 2025.")
    rows, _notes = disclosed_holders([source])
    assert rows[0].observation_text == "as of December 31, 2025"


def test_identical_physical_tables_keep_their_own_preceding_context_and_following_footnotes():
    printed = f"<table>{SIMPLE}</table>"
    html = ("<p>as of January 2, 2025</p>" + printed + "<p>(1) Example Fund holdings as of December 31, 2024.</p>"
        + "<p>as of January 2, 2026</p>" + printed + "<p>(1) Example Fund holdings as of December 31, 2025.</p>")
    sources = extract_disclosures(html.encode(), SOURCE, NOW, True)
    assert (sources[0].as_of_text, sources[1].as_of_text, sources[1].footnotes.strip(), sources[0].rows == sources[1].rows) == (
        "as of January 2, 2025", "as of January 2, 2026", "(1) Example Fund holdings as of December 31, 2025.", True)


def test_colspan_groups_keep_numeric_and_percent_tokens_in_the_same_printed_interest():
    source = table("""<tr><th colspan="2">Name of Beneficial Owner</th><th colspan="3">Shares</th><th colspan="3">Percent of Common Stock</th></tr>
      <tr><td colspan="2">Example Fund</td><td colspan="3">9,000,000</td><td>9.0</td><td>%</td><td>(1)</td></tr>""")
    rows, _notes = disclosed_holders([source])
    assert (rows[0].shares_as_printed, rows[0].ownership_as_printed, rows[0].row_index) == ("9,000,000", "9.0 % (1)", 1)


@pytest.mark.parametrize("variant", ["crossing_span", "duplicate_interest", "truncated"])
def test_ambiguous_or_truncated_tables_remain_available_without_guessed_holder_summaries(variant):
    source = table(SIMPLE)
    if variant == "crossing_span": source.colspans[1][1] = 3
    if variant == "duplicate_interest": source.rows[0][2] = source.rows[0][3]
    if variant == "truncated": source.limited = True
    rows, notes = disclosed_holders([source])
    assert (rows, bool(notes), bool(source.rows)) == ([], True, True)


def test_holder_summaries_keep_source_order_and_stop_at_twenty_five_rows():
    body = "".join(f"<tr><td>Holder {index}</td><td>{index}</td><td>{index}%</td></tr>" for index in range(1, 31))
    source = table("<tr><td>Name of Beneficial Owner</td><td>Shares</td><td>Percent of Common Stock</td></tr>" + body)
    rows, notes = disclosed_holders([source])
    assert (len(rows), rows[0].holder_name_as_printed, rows[-1].holder_name_as_printed, "first 25" in notes[0]) == (25, "Holder 1", "Holder 25", True)


def test_synthetic_capital_return_totals_close_over_their_explicit_quarter_inputs():
    output = ownership_demo.demo_ownership("AAPL")
    citations = {str(citation.n): citation for citation in output.citations}
    totals = [metric for metric in output.metrics if metric.id in {"share_repurchases_ttm", "dividends_paid_ttm", "capital_returned_ttm", "dps_ttm"}]
    assert all(metric.value == pytest.approx(sum(citations[key].value for key in citations[metric.evidence_id].inputs)) for metric in totals)


def test_synthetic_dividend_per_share_inputs_agree_with_the_example_dividend_cash():
    output = ownership_demo.demo_ownership("AAPL")
    citations = {str(citation.n): citation for citation in output.citations}
    books = demo_financials.quarterly_books("AAPL")[-4:]
    assert [citations[f"DEMO-P{index}"].value * float(book["values"]["shares_outstanding"]) for index, book in enumerate(books, 1)] == pytest.approx(
        [float(book["values"]["dividends_paid"]) for book in books])


def test_synthetic_share_change_uses_supplied_balance_dates_instead_of_income_or_eps():
    output = ownership_demo.demo_ownership("AAPL")
    metric = next(metric for metric in output.metrics if metric.id == "shares_change_2y")
    books = demo_financials.quarterly_books("AAPL")
    prior = next(book for book in books if book["end"] == date(2024, 6, 30))
    assert metric.value == pytest.approx(float(books[-1]["values"]["shares_outstanding"] / prior["values"]["shares_outstanding"] - 1))


@pytest.mark.parametrize("ticker", list(ownership_demo.COMPANIES))
def test_each_companys_ownership_inputs_match_its_shared_statement_books(ticker):
    output = ownership_demo.demo_ownership(ticker)
    citations = {str(citation.n): citation for citation in output.citations}
    books = demo_financials.quarterly_books(ticker)
    actual = [(citations[f"DEMO-R{index}"].value, citations[f"DEMO-D{index}"].value, citations[f"DEMO-P{index}"].value)
        for index in range(1, 5)]
    expected = [(float(book["values"]["share_repurchases"]), float(book["values"]["dividends_paid"]), float(book["dividends_per_share"]))
        for book in books[-4:]]
    assert actual == expected


def test_fictional_holder_counts_follow_the_selected_companys_common_share_example():
    output = ownership_demo.demo_ownership("AAPL")
    current = int(demo_financials.quarterly_books("AAPL")[-1]["values"]["shares_outstanding"])
    assert [holder.shares_as_printed for holder in output.holders] == [f"{round(current * ratio):,}" for ratio in (.09, .055, .0015)]


def test_synthetic_remaining_authorization_does_not_move_with_repurchase_spending(monkeypatch):
    books = demo_financials.quarterly_books("AAPL")
    for index, book in enumerate(books):
        book["values"]["share_repurchases"] = index
    monkeypatch.setattr(demo_financials, "quarterly_books", lambda _ticker: books)
    output = ownership_demo.demo_ownership("AAPL")
    assert next(metric.value for metric in output.metrics if metric.id == "authorization_remaining") == 3_000_000_000


def test_synthetic_remaining_authorization_matches_the_independently_printed_program_table():
    output = ownership_demo.demo_ownership("AAPL")
    metric = next(metric for metric in output.metrics if metric.id == "authorization_remaining")
    source = next(source for source in output.disclosures if source.id == metric.evidence_id)
    assert metric.value == float(source.rows[1][1].replace(",", "")) * 1_000_000


def test_synthetic_evidence_contains_no_sec_link_or_invented_indexed_filing_identity():
    output = ownership_demo.demo_ownership("AAPL")
    assert all(citation.url is None and citation.source_url is None and citation.accession is None for citation in output.citations)


def test_unsupported_demo_companies_do_not_receive_another_companys_fixture():
    output = ownership_demo.demo_ownership("UNLISTED")
    assert (output.metrics, output.holders, output.is_synthetic, output.availability.value) == ([], [], True, "unavailable")
