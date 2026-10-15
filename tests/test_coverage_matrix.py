"""The coverage matrix classes every cell by an explicit rule (phase 4, C2/C3).

Pure functions over fixtures: no database, no EDGAR cache.
"""
from datetime import date, datetime, timezone
import json

import pytest

from scripts import coverage_matrix as cm

CUTOFF = datetime(2026, 9, 8, 16, 31, 19, tzinfo=timezone.utc)
CUTOFF_DATE = date(2026, 9, 8)
TODAY = date(2026, 10, 15)


def report(end, form="10-Q", accession=None, filed=None, accepted=None):
    end = date.fromisoformat(end)
    filed = date.fromisoformat(filed) if filed else date.fromordinal(end.toordinal() + 35)
    accepted = accepted or datetime(filed.year, filed.month, filed.day, 16, tzinfo=timezone.utc)
    return {"accession": accession or f"acc-{end.isoformat()}-{form}", "form": form, "filing_date": filed,
            "report_date": end, "acceptance": accepted, "items": [], "primary_doc": "doc.htm"}


def quarterly_reports(year_end_month=12, years=(2023, 2024, 2025, 2026)):
    """10-Qs and 10-Ks for a calendar-year filer through the 2026-06-30 10-Q."""
    rows = []
    for year in years:
        for month, form in ((3, "10-Q"), (6, "10-Q"), (9, "10-Q"), (12, "10-K")):
            end = date(year, month, 30 if month in (6, 9) else 31)
            if end > date(2026, 6, 30):
                continue
            rows.append(report(end.isoformat(), form, filed=None if form == "10-Q" else
                               date(year + 1, 2, 20).isoformat()))
    return rows


def calendar_for(rows, fye="1231"):
    return cm.period_calendar(rows, fye, since=date(2022, 9, 1), until=TODAY)


def window(rows, fye="1231"):
    return cm.select_window(calendar_for(rows, fye), CUTOFF, CUTOFF_DATE, TODAY)


def period(end="2026-06-30", kind="quarter", **changes):
    base = {"kind": kind, "end": date.fromisoformat(end), "observed": True, "fiscal_year_end": False,
            "report": report(end), "other_originals": [], "amendments": [], "before_first_report": False,
            "accepted_after_cutoff": False, "post_cutoff": False}
    return {**base, **changes}


def context(**changes):
    base = {"facts_max_filed": date(2026, 8, 5), "fact_accessions": frozenset({"acc-2026-06-30-10-Q"})}
    return cm.StatementContext(**{**base, **changes})


def table(*ends, kind="quarter", flags=None):
    return {"periods": [{"key": f"{'Q' if kind == 'quarter' else 'FY'}:{end}", "kind": kind, "end": end,
                         "label": f"label {end}"} for end in ends], "flags": flags or {}}


# ------------------------------------------------------------- the window --

def test_a_calendar_year_filer_gets_eight_quarters_and_three_years_expected_by_the_cutoff():
    periods = window(quarterly_reports())
    assert ([p["end"].isoformat() for p in periods if p["kind"] == "quarter" and not p["post_cutoff"]],
            [p["end"].isoformat() for p in periods if p["kind"] == "annual"]) == (
        ["2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31",
         "2026-03-31", "2026-06-30"], ["2023-12-31", "2024-12-31", "2025-12-31"])


def test_the_fiscal_fourth_quarter_is_the_10k_report_date():
    periods = window(quarterly_reports())
    q4 = next(p for p in periods if p["kind"] == "quarter" and p["end"] == date(2025, 12, 31))
    assert q4["report"]["form"] == "10-K"


def test_a_quarter_not_yet_due_at_the_cutoff_is_neither_in_the_window_nor_post_cutoff():
    periods = window(quarterly_reports())
    assert date(2026, 9, 30) not in {p["end"] for p in periods}


def test_a_report_accepted_after_the_cutoff_is_a_post_cutoff_period():
    rows = quarterly_reports() + [report("2026-08-31", accepted=datetime(2026, 9, 9, 12, tzinfo=timezone.utc),
                                         filed="2026-09-09")]
    rows = [row for row in rows if row["report_date"] != date(2026, 6, 30)]
    later = [p for p in window(rows) if p["post_cutoff"]]
    assert [(p["end"].isoformat(), p["accepted_after_cutoff"]) for p in later] == [("2026-08-31", True)]


def test_an_unlisted_quarter_due_by_today_under_the_shortest_deadline_is_post_cutoff():
    # A November fiscal year: the 2026-08-31 quarter is due 2026-10-10 (40 days),
    # after the 2026-09-08 cutoff and before 2026-10-15, and is not listed.
    ends = [("2023-11-30", "10-K"), ("2024-02-29", "10-Q"), ("2024-05-31", "10-Q"), ("2024-08-31", "10-Q"),
            ("2024-11-30", "10-K"), ("2025-02-28", "10-Q"), ("2025-05-31", "10-Q"), ("2025-08-31", "10-Q"),
            ("2025-11-30", "10-K"), ("2026-02-28", "10-Q"), ("2026-05-31", "10-Q")]
    periods = window([report(end, form) for end, form in ends], fye="1130")
    later = [(p["end"].isoformat(), p["observed"]) for p in periods if p["post_cutoff"]]
    assert later == [("2026-08-31", False)]


def test_a_missing_quarter_between_reports_is_projected_and_unfiled():
    rows = [row for row in quarterly_reports() if row["report_date"] != date(2025, 9, 30)]
    gap = next(p for p in window(rows) if p["end"] == date(2025, 9, 30))
    assert (gap["observed"], gap["report"]) == (False, None)


def test_periods_before_a_new_registrants_first_report_are_marked():
    rows = [report("2026-06-30")]
    periods = window(rows)
    assert sum(p["before_first_report"] for p in periods) == 10


def test_month_end_projections_step_by_calendar_quarters():
    assert [cm.shift_quarters(date(2026, 6, 30), -k).isoformat() for k in (1, 2)] == ["2026-03-31", "2025-12-31"]


def test_week_based_projections_step_by_ninety_one_days():
    assert cm.shift_quarters(date(2026, 6, 27), -1) == date(2026, 3, 28)


def test_a_projected_end_near_the_fiscal_year_end_anniversary_is_a_year_end():
    assert cm.near_year_end(date(2026, 1, 3), "1231")


def test_a_projected_end_snaps_to_a_nearby_xbrl_column():
    snapped = cm.snap_projected(period("2025-06-28", observed=False, report=None), [date(2025, 6, 30)])
    assert (snapped["end"], snapped["end_source"]) == (date(2025, 6, 30), "xbrl_column")


# ---------------------------------------------------------------- 8-K 2.02 --

def test_an_item_202_release_belongs_to_the_latest_period_end_before_its_filing_date():
    release = {**report("2025-09-30", form="8-K", filed="2025-11-04"), "items": ["2.02"]}
    assigned = cm.assign_releases([release], [date(2025, 6, 30), date(2025, 9, 30)])
    assert list(assigned) == [date(2025, 9, 30)]


def test_a_release_more_than_100_days_after_any_period_end_is_unassigned():
    release = {**report("2025-09-30", form="8-K", filed="2026-02-01"), "items": ["2.02"]}
    assert cm.assign_releases([release], [date(2025, 9, 30)]) == {}


def test_only_8ks_listing_item_202_count_as_earnings_releases():
    rows = [{**report("2026-07-30", form="8-K"), "items": ["7.01", "9.01"]},
            {**report("2026-07-31", form="8-K"), "items": ["2.02", "9.01"]}]
    assert [row["report_date"] for row in cm.earnings_releases(rows)] == [date(2026, 7, 31)]


def test_an_ingested_release_with_exhibit_chunks_is_supported():
    release = report("2026-07-31", form="8-K", accession="r1")
    result = cm.classify_earnings_release(period(), [release], {"r1": {"status": "ingested"}},
                                          {"r1": {"ex99_chunks": 4}}, CUTOFF)
    assert result["class"] == "supported"


def test_a_release_skipped_without_a_press_release_exhibit_is_missing_in_corpus():
    release = report("2026-07-31", form="8-K", accession="r1")
    result = cm.classify_earnings_release(
        period(), [release], {"r1": {"status": "skipped", "error_code": "PressReleaseExhibitNotFound"}},
        {"r1": {"ex99_chunks": 0}}, CUTOFF)
    assert (result["rule"], result["detail"]["why"]) == ("missing_in_corpus", "skipped:PressReleaseExhibitNotFound")


def test_no_listed_release_for_a_reported_period_is_not_filed():
    assert cm.classify_earnings_release(period(), [], {}, {}, CUTOFF)["rule"] == "not_filed"


def test_a_release_accepted_only_after_the_cutoff_is_stale():
    late = report("2026-07-31", form="8-K", accepted=datetime(2026, 9, 10, tzinfo=timezone.utc))
    assert cm.classify_earnings_release(period(), [late], {}, {}, CUTOFF)["class"] == "stale"


# ------------------------------------------------- filings and documents --

def test_a_listed_and_registered_report_is_supported():
    p = period()
    assert cm.classify_periodic_filing(p, {"accession": p["report"]["accession"],
                                           "report_date": p["end"]})["class"] == "supported"


def test_a_listed_report_absent_from_filings_is_missing_in_corpus():
    assert cm.classify_periodic_filing(period(), None)["rule"] == "missing_in_corpus"


def test_an_unlisted_period_in_the_window_is_not_filed():
    assert cm.classify_periodic_filing(period(report=None, observed=False), None)["rule"] == "not_filed"


def test_a_report_date_disagreeing_with_the_corpus_row_is_conflicting():
    p = period()
    result = cm.classify_periodic_filing(p, {"accession": p["report"]["accession"],
                                             "report_date": date(2026, 6, 29)})
    assert result["rule"] == "report_date_mismatch"


def test_a_post_cutoff_period_without_a_listing_is_stale():
    assert cm.classify_periodic_filing(period(report=None, post_cutoff=True), None)["rule"] == "corpus_cutoff"


def test_a_failed_ingestion_leaves_the_primary_document_missing_in_corpus():
    filing = cm.cell("supported", "listed_and_registered")
    result = cm.classify_primary_document(filing, {"accession": "a", "status": "failed",
                                                   "error_code": "RateLimitError"}, {"primary_chunks": 0})
    assert result["detail"]["why"] == "ingestion_failed:RateLimitError"


def test_an_ingested_primary_document_with_chunks_is_indexed():
    filing = cm.cell("supported", "listed_and_registered")
    result = cm.classify_primary_document(filing, {"accession": "a", "status": "ingested"}, {"primary_chunks": 9})
    assert result["rule"] == "indexed"


def test_the_primary_document_inherits_an_unfiled_report():
    filing = cm.cell("unavailable", "not_filed")
    assert cm.classify_primary_document(filing, None, None)["rule"] == "not_filed"


# ----------------------------------------------------- statement columns --

def test_a_built_column_at_the_exact_end_is_supported():
    assert cm.classify_statement(period(), "income", table("2026-06-30"), context())["rule"] == "column_built"


def test_a_restated_column_is_conflicting():
    flags = {"restatements": [{"line": "revenue", "period": "Q:2026-06-30"}]}
    result = cm.classify_statement(period(), "income", table("2026-06-30", flags=flags), context())
    assert (result["rule"], result["detail"]["lines"]) == ("restatement", ["revenue"])


def test_a_column_with_another_units_row_at_its_end_is_conflicting():
    result = cm.classify_statement(period(), "balance", table("2026-06-30"),
                                   context(unit_conflict_ends={"balance": {"total_assets": {"2026-06-30"}}}))
    assert result["rule"] == "unit_change"


def test_a_statement_ending_before_the_period_is_truncated():
    result = cm.classify_statement(period(), "income", table("2024-06-30", "2024-09-30"), context())
    assert (result["rule"], result["detail"]["latest_column"]) == ("statement_truncated", "2024-09-30")


def test_a_statement_with_no_columns_is_a_catalog_gap():
    assert cm.classify_statement(period(), "income", table(), context())["rule"] == "catalog_gap"


def test_a_report_without_stored_facts_after_the_last_periodic_fact_is_a_facts_cutoff():
    result = cm.classify_statement(period(), "income", table("2026-03-31"),
                                   context(facts_max_filed=date(2026, 6, 10), fact_accessions=frozenset()))
    assert result["rule"] == "company_facts_cutoff"


def test_a_report_without_stored_facts_while_later_periodic_facts_exist_is_missing_in_corpus():
    result = cm.classify_statement(period(), "income", table("2026-03-31"),
                                   context(facts_max_filed=date(2026, 9, 1), fact_accessions=frozenset()))
    assert (result["rule"], result["detail"]["why"]) == ("missing_in_corpus", "report_has_no_stored_facts")


def test_a_gap_inside_the_statements_columns_has_no_xbrl_value():
    result = cm.classify_statement(period("2025-06-30", report=report("2025-06-30")), "cash_flow",
                                   table("2025-03-31", "2025-09-30"),
                                   context(fact_accessions=frozenset({"acc-2025-06-30-10-Q"})))
    assert result["rule"] == "no_xbrl_value"


def test_a_column_a_few_days_off_the_report_date_is_a_period_end_mismatch():
    assert cm.classify_statement(period(), "income", table("2026-06-27"), context())["rule"] == "period_end_mismatch"


def test_an_annual_balance_column_without_a_proven_annual_identity_takes_the_identity_class():
    identity = cm.cell("conflicting", "identity_repeated_name")
    p = period("2025-12-31", kind="annual", report=report("2025-12-31", "10-K"))
    result = cm.classify_statement(p, "balance", table("2025-12-31"),
                                   context(identity_cell=identity,
                                           fact_accessions=frozenset({"acc-2025-12-31-10-K"})))
    assert result["rule"] == "identity_repeated_name"


def test_an_analysis_error_leaves_the_statement_unassessed():
    assert cm.classify_statement(period(), "income", None, context(analysis_error="boom"))["class"] == "unassessed"


# --------------------------------------------------------- derived facts --

def test_derived_facts_at_the_period_are_supported():
    identity = cm.cell("supported", "proven")
    axis = cm.cell("supported", "column_built")
    assert cm.classify_derived(period(), 12, "income", axis, identity, "Q2 2026", None)["class"] == "supported"


def test_no_derived_facts_under_an_unproven_label_take_the_identity_class():
    identity = cm.cell("conflicting", "identity_ambiguous")
    axis = cm.cell("supported", "column_built")
    result = cm.classify_derived(period(), 0, "income", axis, identity, "Quarter ended 2026-06-30", None)
    assert result["rule"] == "identity_ambiguous"


def test_no_derived_facts_without_an_axis_column_take_the_axis_class():
    axis = cm.cell("stale", "statement_truncated")
    result = cm.classify_derived(period(), 0, "income", axis, cm.cell("supported", "proven"), None, None)
    assert (result["rule"], result["detail"]["inherited_from"]) == ("statement_truncated", "xbrl_income")


# -------------------------------------------------------- fiscal identity --

def explanation(**ends):
    return {"ends": ends}


def test_a_proven_quarter_identity_is_supported_with_its_name():
    entry = {"status": "proven", "identity": {"fiscal_year": 2026, "fiscal_quarter": 2,
                                              "period_kind": "quarter", "accessions": ["a"]}}
    result = cm.classify_identity(period(), explanation(**{"2026-06-30": entry}), {}, context())
    assert result["detail"]["label"] == "Q2 2026"


@pytest.mark.parametrize("rule", ["invalid", "ambiguous", "repeated_name"])
def test_a_withheld_identity_is_conflicting_with_its_rule(rule):
    result = cm.classify_identity(period(), explanation(**{"2026-06-30": {"status": "withheld", "rule": rule}}),
                                  {}, context())
    assert (result["class"], result["rule"]) == ("conflicting", f"identity_{rule}")


def test_a_row_cap_leaves_the_identity_unassessed():
    result = cm.classify_identity(period(), explanation(**{"2026-06-30": {"status": "withheld", "rule": "row_cap"}}),
                                  {}, context())
    assert result["class"] == "unassessed"


def test_an_annual_period_proven_only_as_a_quarter_is_conflicting():
    entry = {"status": "proven", "identity": {"fiscal_year": 2026, "fiscal_quarter": 2,
                                              "period_kind": "quarter", "accessions": ["a"]}}
    result = cm.classify_identity(period(kind="annual"), explanation(**{"2026-06-30": entry}), {}, context())
    assert result["rule"] == "identity_kind_mismatch"


def test_no_bound_row_for_a_registered_report_with_facts_is_missing_in_corpus():
    result = cm.classify_identity(period(), explanation(), {"accession": "acc-2026-06-30-10-Q"}, context())
    assert result["detail"]["why"] == "no_fact_at_report_date"


def test_no_bound_row_for_an_unregistered_report_is_missing_in_corpus():
    result = cm.classify_identity(period(), explanation(), None, context())
    assert result["detail"]["why"] == "own_period_filing_not_registered"


# --------------------------------------------------------- company level --

def test_transcripts_are_unsupported_by_decision():
    assert cm.company_source_cells()["earnings_call_transcript"]["rule"] == "by_decision"


def test_consensus_estimates_are_unavailable_pending_the_g3_gate():
    assert cm.company_source_cells()["consensus_estimates"]["rule"] == "pending_gate"


def test_an_unknown_rule_is_refused():
    with pytest.raises(ValueError):
        cm.cell("supported", "made_up")


def test_every_rule_names_one_of_the_six_classes():
    assert {cls for cls, _ in cm.RULES} <= set(cm.CLASSES)


def test_the_payload_writes_one_company_per_line_as_valid_json():
    payload = {"schema": "x", "companies": [{"ticker": "B", "z": 1}, {"ticker": "A"}]}
    text = cm.dumps_payload(payload)
    assert (json.loads(text), len(text.splitlines())) == (payload, 7)


# ------------------------------------------------- fiscal name sequence --

def proven_identity(year, quarter, kind="quarter"):
    return {"fiscal_year": year, "fiscal_quarter": quarter, "period_kind": kind, "accessions": ["a"]}


def test_a_year_end_named_ahead_of_the_companys_sequence_is_flagged():
    # Seagate shape: FY2024 ends 2024-06-28, the next 10-K names its year FY2027.
    identities = {"2024-06-28": proven_identity(2024, 4, "annual"), "2024-09-27": proven_identity(2025, 1),
                  "2024-12-27": proven_identity(2025, 2), "2025-03-28": proven_identity(2025, 3),
                  "2025-06-27": proven_identity(2027, 4, "annual"), "2025-10-03": proven_identity(2026, 1)}
    assert list(cm.identity_sequence_breaks(identities)) == ["2025-06-27"]


def test_a_52_53_week_year_end_early_in_january_keeps_the_companys_offset():
    identities = {"2023-01-01": proven_identity(2022, 4, "annual"), "2023-12-31": proven_identity(2023, 4, "annual"),
                  "2024-12-29": proven_identity(2024, 4, "annual")}
    assert cm.identity_sequence_breaks(identities) == {}


def test_an_out_of_sequence_proven_name_is_conflicting_in_the_matrix():
    entry = {"status": "proven", "identity": proven_identity(2027, 4, "annual")}
    breaks = {"2025-06-27": {"name": "FY2027", "offset_quarters": 8, "company_offset_quarters": 0,
                             "accessions": ["a"]}}
    result = cm.classify_identity(period("2025-06-27", kind="annual"), explanation(**{"2025-06-27": entry}),
                                  {}, context(), breaks)
    assert result["rule"] == "identity_out_of_sequence"
