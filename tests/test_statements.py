"""The statement builder: columns from the spine line, cells by period end,
labels on the filer's fiscal calendar, and quality flags from the raw rows.
Real Apple fact rows (tests/fixtures/apple_facts.json) give the period shape;
no database is touched."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from fa import statements
from fa.statements import Horizon, LineItem

FIXTURE = Path(__file__).parent / "fixtures" / "apple_facts.json"


def _iso(value):
    return date.fromisoformat(value) if value else None


@pytest.fixture(scope="module")
def apple_rows() -> list[dict]:
    rows = json.loads(FIXTURE.read_text())
    return [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in rows]


def _row(concept, end, val, *, start=None, unit="USD", filed=None, accession="acc",
         frame=None):
    return {"concept": concept, "unit": unit, "val": val, "start_date": start,
            "end_date": end, "frame": frame, "form": "10-Q", "filed": filed,
            "accession": accession, "primary_doc": None}


# ------------------------------------------------------------------ catalog --

def test_catalog_keys_are_unique_and_every_statement_has_one_spine():
    keys = [item.key for item in statements.LINE_ITEMS]
    assert len(keys) == len(set(keys))
    for statement in statements.STATEMENTS:
        spines = [item for item in statements.items_for(statement) if item.spine]
        assert len(spines) == 1, statement
    assert all(item.kind in ("duration", "instant") for item in statements.LINE_ITEMS)
    assert all(item.concepts and item.aliases for item in statements.LINE_ITEMS)
    assert all(item.kind == "instant" for item in statements.items_for("balance"))


def test_statement_scope_resolves_all_one_or_a_list_in_canonical_order():
    assert statements.statements_for("all") == ["income", "balance", "cash_flow"]
    assert statements.statements_for("cash_flow") == ["cash_flow"]
    assert statements.statements_for(["cash_flow", "income"]) == ["income", "cash_flow"]
    assert statements.statements_for(["nonsense"]) == ["income", "balance", "cash_flow"]


# ------------------------------------------------------- Apple period shape --

def test_income_statement_columns_are_eight_quarters_then_fiscal_years(apple_rows):
    table = statements.build_from_rows(apple_rows, "income", Horizon(quarters=8, years=5))
    quarters = [p for p in table["periods"] if p["kind"] == "quarter"]
    annuals = [p for p in table["periods"] if p["kind"] == "annual"]
    assert table["year_end_month"] == 9
    assert len(quarters) == 8
    assert quarters[-1]["end"] == "2026-06-27" and quarters[-1]["label"] == "Q3 2026"
    assert quarters[0]["end"] == "2024-09-28" and quarters[0]["label"] == "Q4 2024"
    # the fixture holds four fiscal years of annual rows; the horizon caps, it never pads
    assert [p["label"] for p in annuals] == ["FY2022", "FY2023", "FY2024", "FY2025"]
    assert annuals[-1]["end"] == "2025-09-27"


def test_the_fourth_quarter_is_derived_and_flagged(apple_rows):
    table = statements.build_from_rows(apple_rows, "income")
    revenue = next(line for line in table["lines"] if line["key"] == "revenue")
    q4 = revenue["cells"]["Q:2025-09-27"]
    assert q4["derived"] is True
    # FY2025 (416,161) minus the three filed quarters of fiscal 2025
    assert q4["value"] == pytest.approx(416161000000 - 124300000000 - 95359000000 - 94036000000)
    assert len(q4["derivation_sources"]) == 4
    assert q4["derived_from"] == "annual"
    assert {"line": "revenue", "period": "Q:2025-09-27", "from": "annual"} in table["flags"]["derived_quarters"]


def test_every_cell_carries_its_filing_identity(apple_rows):
    table = statements.build_from_rows(apple_rows, "income")
    revenue = next(line for line in table["lines"] if line["key"] == "revenue")
    latest = revenue["cells"]["Q:2026-06-27"]
    assert latest["value"] == 109417000000.0
    assert latest["accession"] == "0000320193-26-000020"
    assert latest["form"] == "10-Q" and latest["filed"] == "2026-07-31"
    assert latest["concept"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert latest["start"] == "2026-03-29" and latest["end"] == "2026-06-27"


@pytest.mark.parametrize("key", ["eps_basic", "eps_diluted", "shares_basic", "shares_diluted"])
def test_non_additive_quarters_remain_unavailable_instead_of_being_subtracted(apple_rows, key):
    table = statements.build_from_rows(apple_rows, "income")
    line = next(line for line in table["lines"] if line["key"] == key)

    assert line["cells"]["Q:2025-09-27"] is None


@pytest.mark.parametrize("key", ["eps_basic", "eps_diluted", "shares_basic", "shares_diluted"])
def test_non_additive_series_preserve_reported_quarters_without_ytd_differencing(key):
    item = statements.line_item(key)
    quarter = _row(item.concepts[0], date(2025, 3, 31), 10, start=date(2025, 1, 1), unit=item.unit)
    half = _row(item.concepts[0], date(2025, 6, 30), 15, start=date(2025, 1, 1), unit=item.unit)
    nine = _row(item.concepts[0], date(2025, 9, 30), 20, start=date(2025, 1, 1), unit=item.unit)
    annual = _row(item.concepts[0], date(2025, 12, 31), 25, start=date(2025, 1, 1), unit=item.unit)

    assert statements.canonical_series(item, [quarter, half, nine, annual])["quarter"] == [quarter]


def test_lines_the_filer_never_tags_are_reported_not_invented(apple_rows):
    table = statements.build_from_rows(apple_rows, "income")
    by_key = {line["key"]: line for line in table["lines"]}
    assert by_key["net_interest_income"]["tagged"] is False
    assert all(cell is None for cell in by_key["net_interest_income"]["cells"].values())
    assert "net_interest_income" in table["flags"]["not_tagged"]
    assert by_key["gross_profit"]["tagged"] is True


def test_balance_sheet_year_columns_are_the_fiscal_year_end_instants(apple_rows):
    table = statements.build_from_rows(apple_rows, "balance", Horizon(quarters=4, years=3))
    quarters = [p for p in table["periods"] if p["kind"] == "quarter"]
    annuals = [p for p in table["periods"] if p["kind"] == "annual"]
    assert [p["label"] for p in quarters] == ["Q4 2025", "Q1 2026", "Q2 2026", "Q3 2026"]
    assert [p["end"] for p in annuals] == ["2023-09-30", "2024-09-28", "2025-09-27"]
    assert [p["label"] for p in annuals] == ["FY2023", "FY2024", "FY2025"]
    assert all(p["start"] is None for p in table["periods"])
    assets = next(line for line in table["lines"] if line["key"] == "total_assets")
    assert assets["cells"]["FY:2025-09-27"]["value"] == 359241000000.0
    assert assets["cells"]["Q:2026-06-27"]["value"] == 383266000000.0


def test_cash_flow_statement_uses_operating_cash_flow_as_its_spine(apple_rows):
    table = statements.build_from_rows(apple_rows, "cash_flow", Horizon(quarters=8, years=2))
    by_key = {line["key"]: line for line in table["lines"]}
    assert by_key["operating_cash_flow"]["tagged"] and by_key["capex"]["tagged"]
    assert by_key["share_repurchases"]["flow"] == "outflow"
    assert [p["label"] for p in table["periods"] if p["kind"] == "annual"] == ["FY2024", "FY2025"]
    # the same eight quarter columns as the income statement, not one per year
    assert [p["label"] for p in table["periods"] if p["kind"] == "quarter"][-4:] == [
        "Q4 2025", "Q1 2026", "Q2 2026", "Q3 2026"]


def test_cash_flow_quarters_are_derived_from_year_to_date_rows(apple_rows):
    """10-Q cash flow statements report three, six, and nine months; Q2 is
    six months minus Q1, Q3 is nine minus six, Q4 is the year minus all."""
    table = statements.build_from_rows(apple_rows, "cash_flow", Horizon(quarters=8, years=2))
    ocf = next(line for line in table["lines"] if line["key"] == "operating_cash_flow")
    q1, q2, q3 = (ocf["cells"]["Q:2025-12-27"], ocf["cells"]["Q:2026-03-28"],
                  ocf["cells"]["Q:2026-06-27"])
    assert q1["derived"] is False
    assert q2["derived"] and q2["derived_from"] == "year_to_date"
    assert q3["derived"] and q3["derived_from"] == "year_to_date"
    assert q2["start"] == "2025-12-28" and q2["end"] == "2026-03-28"
    six_months = q2["derivation_sources"][0]
    assert six_months["start"] == "2025-09-28" and six_months["end"] == "2026-03-28"
    assert q2["value"] == pytest.approx(six_months["value"] - q1["value"])
    assert q2["accession"] == six_months["accession"]
    q4 = ocf["cells"]["Q:2025-09-27"]
    assert q4["derived"] and q4["derived_from"] == "annual"
    assert {"line": "operating_cash_flow", "period": "Q:2026-03-28", "from": "year_to_date"} in table["flags"]["derived_quarters"]


def test_evidence_ids_are_assigned_in_a_stable_statement_line_period_order(apple_rows):
    tables = {"income": statements.build_from_rows(apple_rows, "income", Horizon(2, 1)),
              "balance": statements.build_from_rows(apple_rows, "balance", Horizon(2, 1))}
    numbered = statements.number_cells(tables)
    ids = [entry["cell"]["evidence_id"] for entry in numbered]
    assert ids == [f"F{n}" for n in range(1, len(ids) + 1)]
    assert numbered[0]["line"] == "revenue" and numbered[0]["statement"] == "income"
    assert numbered[0]["period"]["kind"] == "quarter"   # oldest quarter first
    assert numbered[-1]["statement"] == "balance"
    revenue = next(line for line in tables["income"]["lines"] if line["key"] == "revenue")
    assert revenue["cells"][tables["income"]["periods"][0]["key"]]["evidence_id"] == "F1"


# -------------------------------------------------------- quality flags --

def _quarters(concept, values, unit="USD"):
    ends = [date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31)]
    starts = [date(2025, 1, 1), date(2025, 4, 1), date(2025, 7, 1), date(2025, 10, 1)]
    return [_row(concept, end, value, start=start, unit=unit, filed=end,
                 accession=f"acc-{end}")
            for end, start, value in zip(ends, starts, values) if value is not None]


def test_a_later_filing_with_a_different_value_is_a_restatement_flag():
    rows = _quarters("Revenues", [100.0, 110.0, 120.0, 130.0])
    rows.append(_row("Revenues", date(2025, 6, 30), 115.0, start=date(2025, 4, 1),
                     filed=date(2026, 2, 1), accession="acc-later"))
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    flag = table["flags"]["restatements"]
    assert len(flag) == 1 and flag[0]["line"] == "revenue"
    assert flag[0]["period"] == "Q:2025-06-30"
    assert [entry["value"] for entry in flag[0]["values"]] == [110.0, 115.0]
    revenue = next(line for line in table["lines"] if line["key"] == "revenue")
    assert revenue["cells"]["Q:2025-06-30"]["value"] == 115.0   # latest filed wins


def test_an_identical_comparative_is_not_a_restatement():
    rows = _quarters("Revenues", [100.0, 110.0, 120.0, 130.0])
    rows.append(_row("Revenues", date(2025, 6, 30), 110.0, start=date(2025, 4, 1),
                     filed=date(2026, 2, 1), accession="acc-later"))
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert table["flags"]["restatements"] == []


def test_a_concept_tagged_in_a_second_unit_is_flagged():
    rows = _quarters("Revenues", [100.0, 110.0, 120.0, 130.0])
    rows.append(_row("Revenues", date(2025, 12, 31), 5.0, start=date(2025, 10, 1),
                     unit="EUR", accession="acc-eur"))
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert table["flags"]["unit_changes"] == [{"line": "revenue", "units": ["EUR"]}]


def test_a_quarter_missing_from_a_tagged_line_is_flagged():
    rows = _quarters("Revenues", [100.0, 110.0, 120.0, 130.0])
    rows += _quarters("GrossProfit", [40.0, None, 48.0, 52.0])
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert table["flags"]["missing_quarters"] == [
        {"line": "gross_profit", "periods": ["Q:2025-06-30"]}]


def test_period_labels_follow_the_filers_fiscal_calendar():
    assert statements.period_label("quarter", date(2026, 6, 27), 9) == "Q3 2026"
    assert statements.period_label("annual", date(2025, 9, 27), 9) == "FY2025"
    assert statements.period_label("quarter", date(2026, 1, 25), 1) == "Q4 2026"
    assert statements.period_label("quarter", date(2025, 12, 31), 12) == "Q4 2025"
    assert statements.period_key("quarter", date(2026, 6, 27)) == "Q:2026-06-27"


def test_a_line_item_can_be_looked_up_with_its_prose_aliases():
    item: LineItem = statements.line_item("operating_cash_flow")
    assert item.statement == "cash_flow" and item.spine
    assert "cash from operations" in item.aliases


def test_two_alias_concepts_with_different_values_on_one_day_are_not_a_restatement():
    rows = _quarters("NonoperatingIncomeExpense", [-382.0, -390.0, -400.0, -410.0])
    rows += _quarters("OtherNonoperatingIncomeExpense", [-565.0, -570.0, -580.0, -590.0])
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert table["flags"]["restatements"] == []


def test_bank_only_lines_are_optional():
    assert statements.line_item("net_interest_income").optional
    assert not statements.line_item("revenue").optional


def test_reconciliation_lines_carry_a_bridge_role_and_stay_optional():
    from fa import statements
    roles = {item.key: item.bridge for item in statements.items_for("cash_flow") if item.bridge}
    assert roles["depreciation_amortization"] == "addback" and roles["share_based_compensation"] == "addback"
    assert roles["change_receivables"] == "asset_change" and roles["change_payables"] == "liability_change"
    assert roles["change_securities_borrowed"] == "asset_change"
    assert roles["change_securities_loaned"] == "liability_change"
    # Every reconciliation change line is optional: no filer tags them all,
    # and an untagged one is never reported as a gap.
    for item in statements.items_for("cash_flow"):
        if item.bridge in ("asset_change", "liability_change"):
            assert item.optional, item.key
    assert statements.line_item("revenue").bridge == ""


# ------------------------------------------------------ concept aliases --

def test_a_plain_marketing_expense_tag_fills_the_sales_and_marketing_row():
    # Robinhood has no sales force and tags the line as MarketingExpense; the
    # row used to look only for the combined SellingAndMarketingExpense tag.
    rows = [_row("MarketingExpense", date(2026, 6, 30), 104, start=date(2026, 4, 1), filed=date(2026, 7, 30)),
            _row("MarketingExpense", date(2026, 3, 31), 107, start=date(2026, 1, 1), filed=date(2026, 4, 29))]
    series = statements.canonical_series(statements.line_item("sales_and_marketing"), rows)
    assert [(row["end_date"], row["val"]) for row in series["quarter"]] == [(date(2026, 6, 30), 104), (date(2026, 3, 31), 107)]


def test_the_combined_selling_and_marketing_tag_is_preferred_when_both_are_filed():
    rows = [_row("MarketingExpense", date(2026, 6, 30), 104, start=date(2026, 4, 1), filed=date(2026, 7, 30)),
            _row("SellingAndMarketingExpense", date(2026, 6, 30), 150, start=date(2026, 4, 1), filed=date(2026, 7, 30))]
    series = statements.canonical_series(statements.line_item("sales_and_marketing"), rows)
    assert [(row["concept"], row["val"]) for row in series["quarter"]] == [("SellingAndMarketingExpense", 150)]



# ------------------------------------------- lines filed outside the columns --

def test_a_line_filed_after_the_latest_column_is_flagged_as_filed_after_columns():
    rows = _quarters("Revenues", [100.0, 110.0, None, None])
    rows += _quarters("EarningsPerShareDiluted", [None, None, 1.2, 1.3], unit="USD/shares")
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert table["flags"]["filed_after_columns"] == ["eps_diluted"]


def test_a_line_filed_after_the_latest_column_stays_in_not_tagged():
    rows = _quarters("Revenues", [100.0, 110.0, None, None])
    rows += _quarters("EarningsPerShareDiluted", [None, None, 1.2, 1.3], unit="USD/shares")
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert "eps_diluted" in table["flags"]["not_tagged"]


def test_a_statement_without_columns_flags_every_line_the_filer_reports():
    rows = _quarters("NetIncomeLoss", [30.0, 31.0, 32.0, 33.0])
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert (table["periods"], table["flags"]["filed_after_columns"]) == ([], ["net_income"])


def test_a_line_filed_only_before_the_columns_is_not_flagged_as_filed_after_columns():
    rows = _quarters("Revenues", [None, None, 120.0, 130.0])
    rows += _quarters("EarningsPerShareDiluted", [1.0, 1.1, None, None], unit="USD/shares")
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert "filed_after_columns" not in table["flags"]


def test_a_line_filed_in_another_unit_is_not_flagged_as_filed_after_columns():
    rows = _quarters("Revenues", [100.0, 110.0, None, None])
    rows += _quarters("EarningsPerShareDiluted", [None, None, 1.2, 1.3], unit="EUR/shares")
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert "filed_after_columns" not in table["flags"]


def test_statements_whose_spine_covers_every_filed_period_keep_their_flag_keys(apple_rows):
    tables = [statements.build_from_rows(apple_rows, statement)
              for statement in statements.STATEMENTS]
    assert all("filed_after_columns" not in table["flags"] for table in tables)


# ------------------------------------------ utility revenue (fallback tier) --
# DTE and XEL file total operating revenue only as
# RegulatedAndUnregulatedOperatingRevenue (docs/coverage/S4.2-REPORT.md).

UTILITY_REVENUE = "RegulatedAndUnregulatedOperatingRevenue"


def _fiscal_years(concept, years, *, q4_value=400.0):
    """Q1-Q3 as filed three-month rows and the calendar year as an annual row,
    so Q4 is derived from the year, as a utility's 10-Qs and 10-K report it."""
    rows = []
    for year in years:
        quarter_values = [100.0 + year % 100, 110.0 + year % 100, 120.0 + year % 100]
        for quarter, value in enumerate(quarter_values, start=1):
            start = date(year, 3 * quarter - 2, 1)
            end = date(year, 3 * quarter, 30 if quarter in (2, 3) else 31)
            rows.append(_row(concept, end, value, start=start, filed=end,
                             accession=f"{concept}-{end}"))
        rows.append(_row(concept, date(year, 12, 31), sum(quarter_values) + q4_value,
                         start=date(year, 1, 1), filed=date(year + 1, 2, 15),
                         accession=f"{concept}-FY{year}"))
    return rows


def _revenue_line(table):
    return next(line for line in table["lines"] if line["key"] == "revenue")


def test_a_utility_filing_only_regulated_operating_revenue_gets_eight_quarters_and_five_years():
    rows = _fiscal_years(UTILITY_REVENUE, range(2021, 2026))
    table = statements.build_from_rows(rows, "income", Horizon(8, 5), year_end_month=12)
    kinds = [period["kind"] for period in table["periods"]]
    assert (kinds.count("quarter"), kinds.count("annual")) == (8, 5)


def test_every_revenue_cell_of_such_a_utility_cites_the_regulated_operating_revenue_concept():
    rows = _fiscal_years(UTILITY_REVENUE, range(2021, 2026))
    table = statements.build_from_rows(rows, "income", Horizon(8, 5), year_end_month=12)
    cells = _revenue_line(table)["cells"].values()
    assert {cell["concept"] for cell in cells} == {UTILITY_REVENUE}


def test_a_utility_fourth_quarter_derived_from_its_year_keeps_the_filed_concept():
    rows = _fiscal_years(UTILITY_REVENUE, range(2021, 2026))
    table = statements.build_from_rows(rows, "income", Horizon(8, 5), year_end_month=12)
    q4 = _revenue_line(table)["cells"]["Q:2025-12-31"]
    assert (q4["derived"], q4["value"], q4["concept"]) == (True, 400.0, UTILITY_REVENUE)


def test_a_standard_revenue_concept_in_some_periods_keeps_the_utility_concept_out_of_every_period():
    rows = _fiscal_years(UTILITY_REVENUE, range(2021, 2026))
    rows += _quarters("Revenues", [100.0, 110.0, 120.0, 130.0])   # 2025 quarters only
    table = statements.build_from_rows(rows, "income", Horizon(8, 5), year_end_month=12)
    cells = [cell for cell in _revenue_line(table)["cells"].values() if cell]
    assert ({cell["concept"] for cell in cells}, len(table["periods"])) == ({"Revenues"}, 4)


def test_a_standard_revenue_row_in_any_unit_or_period_keeps_the_primary_tier():
    rows = _fiscal_years(UTILITY_REVENUE, range(2021, 2026))
    rows.append(_row("Revenues", date(2020, 12, 31), 5.0, start=date(2020, 1, 1), unit="EUR"))
    table = statements.build_from_rows(rows, "income", Horizon(8, 5), year_end_month=12)
    assert table["periods"] == []


def test_lease_income_never_fills_the_revenue_line():
    rows = _quarters("OperatingLeaseLeaseIncome", [20.0, 20.0, 21.0, -368.0])
    rows += _quarters("NetIncomeLoss", [30.0, 31.0, 32.0, 33.0])
    table = statements.build_from_rows(rows, "income", Horizon(4, 0), year_end_month=12)
    assert (table["periods"], _revenue_line(table)["tagged"]) == ([], False)


def test_the_utility_revenue_names_the_fiscal_year_when_none_is_given():
    rows = [{**row, "end_date": date(row["end_date"].year, 6, 30),
             "start_date": date(row["end_date"].year - 1, 7, 1)}
            for row in _fiscal_years(UTILITY_REVENUE, range(2021, 2026))
            if row["accession"].startswith(f"{UTILITY_REVENUE}-FY")]
    rows.append(_row("Assets", date(2025, 6, 30), 9000.0))
    table = statements.build_from_rows(rows, "balance", Horizon(4, 2))
    assert table["year_end_month"] == 6


_COLUMNS = ("concept", "unit", "val", "start_date", "end_date", "frame", "form", "filed",
            "accession", "primary_doc")


class _FakeConnection:
    """Answers `fetch_rows` from fixture rows and records each concept list read."""

    def __init__(self, rows):
        self.rows, self.queries, self.result = rows, [], []
        self.description = [type("Column", (), {"name": name}) for name in _COLUMNS]

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.queries.append(list(params[1]))
        self.result = [row for row in self.rows if row["concept"] in params[1]]

    def fetchall(self):
        return [tuple(row[name] for name in _COLUMNS) for row in self.result]


ALL_STATEMENTS = list(statements.STATEMENTS)


def test_a_company_filing_a_standard_revenue_concept_reads_one_query_without_the_utility_concept():
    conn = _FakeConnection(_quarters("Revenues", [1.0, 2.0, 3.0, 4.0])
                           + _fiscal_years(UTILITY_REVENUE, [2025]))
    statements.fetch_statement_rows(conn, 1, ALL_STATEMENTS)
    assert conn.queries == [statements.statement_concepts(ALL_STATEMENTS)]


def test_the_standard_revenue_query_is_the_one_read_before_the_fallback_tier_existed():
    expected = sorted({concept for item in statements.LINE_ITEMS for concept in item.concepts})
    assert statements.statement_concepts(ALL_STATEMENTS) == expected


def test_a_company_without_a_standard_revenue_concept_reads_the_utility_concept_in_a_second_query():
    conn = _FakeConnection(_fiscal_years(UTILITY_REVENUE, [2025]) + _quarters("NetIncomeLoss", [1.0, 2.0, 3.0, 4.0]))
    rows = statements.fetch_statement_rows(conn, 1, ALL_STATEMENTS)
    assert (conn.queries[1:], {row["concept"] for row in rows}) == (
        [[UTILITY_REVENUE]], {UTILITY_REVENUE, "NetIncomeLoss"})


def test_neither_query_reads_lease_income():
    read = set(statements.statement_concepts(ALL_STATEMENTS)) | set(
        statements.fallback_concepts_for(ALL_STATEMENTS, []))
    assert read & {"OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue"} == set()


def test_the_q_and_a_revenue_metric_is_unchanged_by_the_statement_fallback():
    from fa.facts import METRICS
    assert list(statements.line_item("revenue").concepts) == METRICS["revenue"]


def _filed_quarters(concept, values, cik=936340):
    """2025 quarters as a 10-Q/10-K filer reports them, with source-shaped accessions."""
    quarters = ((date(2025, 1, 1), date(2025, 3, 31)), (date(2025, 4, 1), date(2025, 6, 30)),
                (date(2025, 7, 1), date(2025, 9, 30)), (date(2025, 10, 1), date(2025, 12, 31)))
    return [{"concept": concept, "unit": "USD", "val": value, "start_date": start, "end_date": end,
             "frame": None, "form": "10-Q", "filed": end + timedelta(days=30),
             "accession": f"{cik:010d}-25-{index:06d}", "primary_doc": "q.htm"}
            for index, ((start, end), value) in enumerate(zip(quarters, values), start=1)]


def test_the_gross_margin_of_a_utility_reads_its_regulated_operating_revenue(monkeypatch):
    from api.services.financial_values import FinancialValueBuilder
    from tests.test_earnings_meaning_acceptance import _adapt_tables
    rows = (_filed_quarters(UTILITY_REVENUE, [1000.0, 1100.0, 1200.0, 1300.0])
            + _filed_quarters("CostOfRevenue", [600.0, 650.0, 700.0, 750.0]))
    tables = {kind: statements.build_from_rows(rows, kind, Horizon(4, 0), cik=936340, year_end_month=12)
              for kind in statements.STATEMENTS}
    builder = FinancialValueBuilder(_adapt_tables(monkeypatch, tables, "DTE", 936340))
    assert builder.point("gross_margin", "Q4 2025", "quarterly").value == pytest.approx(550.0 / 1300.0)
