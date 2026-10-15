"""The period and TTM inventory checks each TTM window and names each withholding rule.

Pure functions over fixtures: no database, no EDGAR cache.
"""
from scripts import period_inventory as pi


def quarter(label, start, end):
    return {"label": label, "start": start, "end": end}


FOUR = [quarter("Q3 2025", "2025-07-01", "2025-09-30"), quarter("Q4 2025", "2025-10-01", "2025-12-31"),
        quarter("Q1 2026", "2026-01-01", "2026-03-31"), quarter("Q2 2026", "2026-04-01", "2026-06-30")]


def failed(quarters):
    return [name for name, result in pi.check_window(quarters).items() if not result["ok"]]


def test_four_consecutive_contiguous_quarters_pass_every_window_check():
    assert failed(FOUR) == []


def test_a_skipped_fiscal_quarter_breaks_consecutiveness():
    skipped = FOUR[:1] + [quarter("Q1 2026", "2025-10-01", "2025-12-31")] + FOUR[2:]
    assert "a_consecutive_fiscal_quarters" in failed(skipped)


def test_a_duplicated_quarter_is_incomplete():
    assert "b_complete_no_duplicates" in failed(FOUR[:3] + [FOUR[2]])


def test_a_sixteen_week_quarter_is_outside_the_quarter_length():
    long_first = [quarter("Q3 2025", "2025-06-10", "2025-09-30")] + FOUR[1:]
    assert "b_complete_no_duplicates" in failed(long_first)


def test_a_window_longer_than_380_days_fails_the_span_check():
    late = FOUR[:3] + [quarter("Q2 2026", "2026-04-01", "2026-07-31")]
    assert "c_span_350_380" in failed(late)


def test_three_quarters_are_not_a_window():
    assert set(failed(FOUR[:3])) >= {"a_consecutive_fiscal_quarters", "b_complete_no_duplicates"}


def test_a_q4_ttm_equal_to_the_filed_year_is_exactly_equal():
    result = pi.check_fiscal_year("Q4 2025", 100.0, ("2025-01-01", "2025-12-31"),
                                  {"value": 100.0, "start": "2025-01-01", "end": "2025-12-31"})
    assert (result["exact_equal"], result["difference"]) == (True, 0.0)


def test_a_q4_ttm_differing_from_the_filed_year_reports_the_difference_without_tolerance():
    result = pi.check_fiscal_year("Q4 2025", -779.0, ("2025-01-01", "2025-12-31"),
                                  {"value": 88.0, "start": "2025-01-01", "end": "2025-12-31"})
    assert (result["exact_equal"], result["difference"]) == (False, -867.0)


def test_the_fiscal_year_check_applies_only_at_a_fiscal_q4():
    assert pi.check_fiscal_year("Q3 2025", 1.0, ("a", "b"), {"value": 1.0})["applies"] is False


def test_a_q4_difference_is_a_listed_violation():
    year = {"applies": True, "exact_equal": False, "same_window": True, "difference": 1.0}
    assert pi.violations_of(pi.check_window(FOUR), year, True) == ["d_q4_ttm_differs_from_fy"]


EXPLAINED = {"ends": {
    "2026-06-30": {"status": "proven", "identity": {"fiscal_year": 2026, "fiscal_quarter": 2,
                                                    "period_kind": "quarter", "accessions": ["q2"]}},
    "2025-12-31": {"status": "withheld", "rule": "repeated_name", "ends": ["2024-12-31", "2025-12-31"]},
}}


def test_a_proven_end_reports_its_name():
    assert pi.identity_status("quarter", "2026-06-30", EXPLAINED, None, None, frozenset())["name"] == "Q2 2026"


def test_an_annual_column_proven_only_as_a_quarter_is_withheld():
    status = pi.identity_status("annual", "2026-06-30", EXPLAINED, None, None, frozenset())
    assert status["rule"] == "quarter_identity_for_annual_period"


def test_a_withheld_end_keeps_the_explain_rule():
    assert pi.identity_status("annual", "2025-12-31", EXPLAINED, None, None, frozenset())["rule"] == "repeated_name"


def test_a_comparative_only_end_has_no_sec_report():
    assert pi.identity_status("quarter", "2025-06-28", EXPLAINED, None, None, frozenset())["why"] == \
        "no_sec_report_at_end"


def test_an_sec_report_missing_from_filings_is_not_registered():
    sec = {"accession": "k", "form": "10-K"}
    assert pi.identity_status("annual", "2021-12-31", EXPLAINED, sec, None, frozenset())["why"] == \
        "own_period_filing_not_registered"


def test_a_registered_report_without_stored_facts_says_so():
    sec = {"accession": "k", "form": "10-K"}
    status = pi.identity_status("annual", "2024-12-31", EXPLAINED, sec, {"accession": "k"}, frozenset())
    assert status["why"] == "own_period_filing_has_no_stored_facts"


def test_labels_agree_when_withheld_ends_carry_exact_dates():
    assert pi.label_agrees("Year ended 2025-12-31", {"status": "withheld", "rule": "repeated_name"})


def test_a_prior_quarter_missing_inside_the_axis_breaks_the_chain():
    quarters = ["Q1 2025", "Q2 2025", "Q3 2025", "Q1 2026"]
    missing = pi.missing_chain_label(quarters, set(quarters), "Q1 2026")
    assert (missing["missing"], missing["why"]) == ("Q4 2025", "chain_broken")


def test_the_oldest_axis_quarters_lack_a_chain_by_construction():
    quarters = ["Q1 2025", "Q2 2025"]
    assert pi.missing_chain_label(quarters, set(quarters), "Q2 2025")["why"] == "before_axis_start"
