"""Filed table periods retain source names and exact comparative dates."""
import pytest

from fa import analytics, tables


def identity(year, quarter, kind="quarter"):
    return {"fiscal_year": year, "fiscal_quarter": quarter, "period_kind": kind,
            "accessions": ["0001397187-26-000127"], "basis": "sec_own_period_focus"}


IDENTITIES = {"2026-08-02": identity(2026, 2), "2025-08-03": identity(2025, 2),
              "2026-02-01": identity(2025, 4, "annual")}
QUARTERS = """Revenue by segment (in thousands)
Category | Three Months Ended August 2, 2026 | Three Months Ended August 3, 2025
Americas | 1,200 | 1,000
Total revenue | 2,400 | 2,000
"""
BLOCK = {"n": 1, "text": QUARTERS, "accession": "0001397187-26-000127", "cik": 1397187,
         "form": "10-Q", "filing_date": "2026-09-03", "period_end": "2026-08-02",
         "url": "https://www.sec.gov/Archives/edgar/data/1397187/000139718726000127/lulu-20260802.htm"}
COMPANY = {"ticker": "LULU", "company": "lululemon athletica inc.", "cik": 1397187}


def parsed(text=QUARTERS, identities=IDENTITIES):
    return tables.parse_tables(text, 1, year_end_month=1, fiscal_identities=identities)[0]


def test_uses_own_period_fiscal_names_without_changing_printed_values():
    table = parsed()
    assert (table.column_periods, table.column_ends, table.rows[0]["values"]) == (
        ["Q2 2026", "Q2 2025"], ["2026-08-02", "2025-08-03"], [1200, 1000])


def test_each_comparative_fact_keeps_its_column_date_instead_of_the_filing_date():
    facts = tables.facts_from(parsed(), BLOCK, COMPANY, 1)
    assert [(fact["period_label"], fact["end"], fact["value"], fact["accession"]) for fact in facts[:2]] == [
        ("Q2 2026", "2026-08-02", 1200000, BLOCK["accession"]),
        ("Q2 2025", "2025-08-03", 1000000, BLOCK["accession"])]


def test_missing_identity_keeps_dates_without_inventing_the_ending_year_name():
    assert parsed(identities={}).column_periods == ["Quarter ended 2026-08-02", "Quarter ended 2025-08-03"]


def test_later_filing_identity_does_not_label_its_unanchored_comparative():
    assert parsed(identities={"2026-08-02": IDENTITIES["2026-08-02"]}).column_periods == [
        "Q2 2026", "Quarter ended 2025-08-03"]


@pytest.mark.parametrize("header,expected", [
    ("Year Ended February 1, 2026", "FY2025"),
    ("Twelve Months Ended February 1, 2026", "FY2025"),
    ("Six Months Ended August 2, 2026", "six months to Q2 2026"),
    ("August 2, 2026", "As of 2026-08-02"),
    ("2026-08-02", "As of 2026-08-02"),
])
def test_distinguishes_annual_cumulative_and_instant_source_periods(header, expected):
    assert tables._period_label_for(header, "", 1, IDENTITIES) == expected


def test_a_quarter_anchor_cannot_turn_an_annual_header_into_a_fiscal_year():
    assert tables._period_label_for("Year Ended August 2, 2026", "", 1, IDENTITIES) == "Year ended 2026-08-02"


def test_invalid_printed_date_is_not_clamped_to_a_month_end():
    table = parsed(QUARTERS.replace("August 2, 2026", "February 31, 2026"))
    assert (table.column_periods[0], table.column_ends[0]) == ("Three Months Ended February 31, 2026", None)


@pytest.mark.parametrize("header,expected", [("Q2 FY2026", "Q2 2026"), ("FY2025", "FY2025"), ("2026", "2026")])
def test_preserves_explicit_source_names_but_does_not_promote_a_bare_year(header, expected):
    assert tables._period_label_for(header, "", 1, {}) == expected


def test_unverified_explicit_fiscal_name_does_not_borrow_current_report_end():
    table = parsed("Category | FY2025 | FY2024\nAmericas | 10 | 8\nTotal revenue | 20 | 16", {})
    assert [fact["end"] for fact in tables.facts_from(table, BLOCK, COMPANY, 1)] == ["", "", "", ""]


def test_dated_headers_can_take_duration_from_their_direct_table_heading():
    table = parsed("Three Months Ended\nCategory | August 2, 2026 | August 3, 2025\nAmericas | 10 | 8\nTotal revenue | 20 | 16")
    assert table.column_periods == ["Q2 2026", "Q2 2025"]


def test_split_date_headers_use_each_printed_year():
    table = parsed("Category | Three Months Ended August 2, | Three Months Ended August 2,\nYear | 2026 | 2025\nAmericas | 10 | 8\nTotal revenue | 20 | 16", {})
    assert table.column_ends == ["2026-08-02", "2025-08-02"]


def test_latest_first_date_fallbacks_keep_growth_direction_and_evidence_closure():
    result = tables.extract([{**BLOCK, "fiscal_identities": {}}], COMPANY, 1, "segments")
    growth = next(fact for fact in result["derived"] if fact["kind"] == "growth")
    values = {fact["evidence_id"]: fact["value"] for fact in result["facts"]}
    assert (growth["value"], analytics.recompute(growth, values), growth["end"], growth["period_label"]) == (
        0.2, 0.2, "2026-08-02", "Quarter ended 2026-08-02")


def test_date_fallback_growth_does_not_compare_quarter_and_cumulative_columns():
    text = """Category | Three Months Ended August 2, 2026 | Three Months Ended August 3, 2025 | Six Months Ended August 2, 2026 | Six Months Ended August 3, 2025
Americas | 120 | 100 | 300 | 150
Total revenue | 240 | 200 | 600 | 300
"""
    result = tables.extract([{**BLOCK, "text": text, "fiscal_identities": {}}], COMPANY, 1, "segments")
    assert [(fact["value"], fact["period_label"]) for fact in result["derived"] if fact["kind"] == "growth"] == [
        (0.2, "Quarter ended 2026-08-02"), (0.2, "Quarter ended 2026-08-02")]


def test_block_identity_map_takes_precedence_over_optional_extraction_default():
    result = tables.extract([{**BLOCK, "fiscal_identities": {}}], COMPANY, 1, "segments", fiscal_identities=IDENTITIES)
    assert result["facts"][0]["period_label"] == "Quarter ended 2026-08-02"


def test_split_table_carries_comparative_dates_into_the_next_source_block():
    head = QUARTERS.split("Total revenue")[0]
    blocks = [{**BLOCK, "text": head, "fiscal_identities": IDENTITIES, "ordinal": 1},
              {**BLOCK, "n": 2, "text": "Total revenue | 2,400 | 2,000", "fiscal_identities": IDENTITIES, "ordinal": 2}]
    result = tables.extract(blocks, COMPANY, 1, "segments")
    assert [(fact["block_n"], fact["end"]) for fact in result["facts"] if fact["label"] == "Total revenue"] == [
        (2, "2026-08-02"), (2, "2025-08-03")]


def test_flat_tables_keep_printed_fiscal_names_with_no_calendar_lookup():
    table = parsed("Q2-2025 Q1-2026 Q2-2026 Revenue 100 110 120 Operating income 10 11 12", {})
    assert (table.column_periods, table.column_ends) == (["Q2 2025", "Q1 2026", "Q2 2026"], [None, None, None])


def test_bare_comparative_year_does_not_inherit_another_columns_full_date():
    assert tables._column_period("2025", "As of August 2, 2026", 1, IDENTITIES) == ("2025", None)


def test_cumulative_column_does_not_inherit_a_neighboring_annual_basis():
    assert tables._column_period("Six Months Ended August 2, 2026", "Year Ended February 1, 2026", 1,
                                 IDENTITIES) == ("six months to Q2 2026", "2026-08-02")


def test_bare_year_cannot_rewrite_another_columns_explicit_dated_duration():
    assert tables._column_period("2025", "Three Months Ended August 2, 2026", 1, IDENTITIES) == ("2025", None)


def test_an_unsupported_printed_month_does_not_crash_or_invent_a_date():
    assert tables._column_period("2026", "Three Months Ended Smarch 2,", 1, IDENTITIES) == ("2026", None)


def test_explicit_instant_column_does_not_inherit_an_annual_table_heading():
    assert tables._column_period("As of August 2, 2026", "Year Ended February 1, 2026", 1,
                                 IDENTITIES) == ("As of 2026-08-02", "2026-08-02")


def test_iso_column_uses_its_printed_duration_heading():
    assert tables._column_period("2026-08-02", "Three Months Ended", 1, IDENTITIES) == ("Q2 2026", "2026-08-02")


def test_an_explicit_annual_header_keeps_its_basis_beside_a_cumulative_heading():
    assert tables._column_period("Year Ended February 1, 2026", "Six Months Ended", 1,
                                 IDENTITIES) == ("FY2025", "2026-02-01")


@pytest.mark.parametrize("hint,expected", [
    ("Six Months Ended", "six months to Q2 2026"),
    ("Nine Months Ended", "nine months to Q2 2026"),
    ("Year Ended", "twelve months to Q2 2026"),
    ("As of", "As of Q2 2026"),
    ("Three Months Ended", "Q2 2026"),
])
def test_printed_quarter_name_preserves_its_own_table_basis(hint, expected):
    assert tables._column_period("Q2 2026", hint, 1, IDENTITIES) == (expected, "2026-08-02")


def test_only_source_printed_quarter_names_get_printed_header_proof():
    explicit = parsed("Category | Q2 2026 | Q2 2025\nAmericas | 12 | 10\nTotal revenue | 24 | 20", {})
    direct = tables.facts_from(explicit, BLOCK, COMPANY, 1)
    dated = tables.facts_from(parsed(), BLOCK, COMPANY, 1)
    assert ([(fact["period_basis"], fact["end"]) for fact in direct],
            any("period_basis" in fact for fact in dated)) == ([("printed_header", "")] * 4, False)


def test_printed_period_proof_survives_exact_shares_and_growth_without_inventing_dates():
    table = parsed("Category | Q2 2026 | Q2 2025\nAmericas | 12 | 10\nTotal revenue | 24 | 20", {})
    direct = tables.facts_from(table, BLOCK, COMPANY, 1)
    derived = tables.derived_from(table, direct, 1)
    assert derived and all(fact["period_basis"] == "printed_header" and fact["extracted"]
                           and fact["end"] == "" and fact["fiscal_identities"] == {} for fact in derived)


def test_flat_printed_headers_retain_cumulative_basis_in_the_facts_and_shares():
    table = parsed("Six Months Ended Q2-2024 Q2-2025 Q2-2026 Americas 10 11 12 Total revenue 20 22 24", {})
    direct = tables.facts_from(table, BLOCK, COMPANY, 1)
    shares = [fact for fact in tables.derived_from(table, direct, 1) if fact["kind"] == "share"]
    assert (direct[-1]["period_label"], direct[-1]["period_basis"], shares[-1]["period_label"],
            shares[-1]["period_basis"]) == ("six months to Q2 2026", "printed_header", "six months to Q2 2026", "printed_header")


def test_growth_cannot_claim_printed_header_proof_when_one_input_lacks_it():
    table = parsed("Category | Q2 2026 | Q2 2025\nAmericas | 12 | 10\nTotal revenue | 24 | 20", {})
    direct = tables.facts_from(table, BLOCK, COMPANY, 1)
    direct[0].pop("period_basis")
    growth = next(fact for fact in tables.derived_from(table, direct, 1) if fact["key"] == "americas_growth")
    assert "period_basis" not in growth
