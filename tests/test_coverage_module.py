"""fa/coverage.py: the product-only rules and the API's coverage row."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from fa import coverage as cov
from scripts import coverage_matrix as cm


def _period(kind: str, end: str, cells: dict, *, post_cutoff: bool = False, report: dict | None = None) -> dict:
    key = f"{'Q' if kind == 'quarter' else 'FY'}:{end}"
    return {"key": key, "kind": kind, "end": end, "label": key, "observed": True, "post_cutoff": post_cutoff,
            "report": report, "cells": cells}


def _cells(**overrides) -> dict:
    cells = {source: cov.cell("supported", "column_built", label="Q1 2026") for source in cov.PERIOD_SOURCES}
    cells.update(overrides)
    return cells


def _record(periods: list[dict], *, cache_status: str = "cached") -> dict:
    return {"ticker": "ACME", "cik": 1, "name": "Acme Corp", "fiscal_year_end": "1231",
            "submissions_cache": {"status": cache_status, "fetched_at": "2026-09-09T02:50:18+00:00"},
            "periodic_facts_max_filed": "2026-08-05", "periods": periods,
            "company_sources": cov.company_source_cells(), "analysis_error": None}


CUTOFFS = {"acceptance": datetime(2026, 9, 8, 16, 31, tzinfo=timezone.utc), "filing_date": date(2026, 9, 8)}


def test_the_script_reexports_the_module_rules_unchanged():
    assert cm.cell is cov.cell and cm.build_company is cov.build_company
    assert len(cm.RULES) == 27


def test_the_product_rule_is_kept_out_of_the_published_rule_table():
    assert ("unassessed", "calendar_unavailable") not in cov.RULES


def test_a_cell_accepts_the_product_rule():
    assert cov.cell("unassessed", "calendar_unavailable")["rule"] == "calendar_unavailable"


def test_a_cell_rejects_an_unknown_rule():
    with pytest.raises(ValueError):
        cov.cell("supported", "guessed")


def test_column_periods_keep_the_latest_eight_quarters_and_three_years():
    columns = [{"kind": "quarter", "end": f"{2023 + i // 4}-{3 * (i % 4) + 3:02d}-28"} for i in range(12)]
    columns += [{"kind": "annual", "end": f"{year}-12-28"} for year in range(2020, 2026)]
    periods = cov.column_periods({"income": {"periods": columns}})
    assert [p["kind"] for p in periods].count("quarter") == 8 and [p["kind"] for p in periods].count("annual") == 3


def test_column_periods_are_never_observed_reports():
    periods = cov.column_periods({"income": {"periods": [{"kind": "quarter", "end": "2026-06-30"}]}})
    assert periods[0]["report"] is None and periods[0]["observed"] is False


def test_masking_marks_filing_cells_unassessed_without_the_calendar():
    masked = cov.mask_calendar_cells(_cells(periodic_filing=cov.cell("supported", "listed_and_registered")))
    assert masked["periodic_filing"]["rule"] == "calendar_unavailable"


def test_masking_keeps_a_built_statement_column():
    assert cov.mask_calendar_cells(_cells())["xbrl_income"]["rule"] == "column_built"


def test_masking_replaces_a_calendar_dependent_absence():
    masked = cov.mask_calendar_cells(_cells(xbrl_income=cov.cell("unavailable", "not_filed", why="no_original_report_listed")))
    assert masked["xbrl_income"]["class"] == "unassessed"


def test_a_rate_limited_ingestion_reads_as_a_pending_retry():
    value = cov.cell("unavailable", "missing_in_corpus", why="ingestion_failed:RateLimitError")
    assert cov.plain_reason(value) == "Indexing failed on a rate limit; retry pending."


def test_a_skipped_release_without_an_exhibit_says_so():
    value = cov.cell("unavailable", "missing_in_corpus", why="skipped:PressReleaseExhibitNotFound")
    assert cov.plain_reason(value) == "No EX-99 press-release exhibit was filed with the 8-K."


def test_several_outcomes_are_all_named():
    value = cov.cell("unavailable", "missing_in_corpus", why="ingestion_failed:RateLimitError;skipped:PressReleaseExhibitNotFound")
    assert "rate limit" in cov.plain_reason(value) and "EX-99" in cov.plain_reason(value)


def test_every_rule_has_a_plain_reason():
    for cls, rule in [*cov.RULES, *cov.PRODUCT_RULES]:
        assert cov.plain_reason({"class": cls, "rule": rule}).strip()


def test_the_view_counts_window_cells_and_company_sources():
    view = cov.coverage_view(_record([_period("quarter", "2026-06-30", _cells())]), [], {}, CUTOFFS, date(2026, 10, 15))
    assert view["counts"]["supported"] == 8 and sum(view["counts"].values()) == 11


def test_the_view_counts_post_cutoff_periods_apart():
    record = _record([_period("quarter", "2026-09-30", _cells(), post_cutoff=True)])
    view = cov.coverage_view(record, [], {}, CUTOFFS, date(2026, 10, 15))
    assert view["post_cutoff_counts"]["supported"] == 8


def test_the_top_gaps_put_conflicts_first():
    cells = _cells(xbrl_income=cov.cell("conflicting", "restatement", label="Q2 2026", lines=["revenue"]),
                   primary_document=cov.cell("unavailable", "missing_in_corpus", why="ingestion_failed:RateLimitError"))
    view = cov.coverage_view(_record([_period("quarter", "2026-06-30", cells)]), [], {}, CUTOFFS, date(2026, 10, 15))
    assert view["gaps"][0]["rule"] == "restatement"


def test_a_statement_gap_carries_the_facts_as_of_date():
    cells = _cells(xbrl_income=cov.cell("conflicting", "restatement", label="Q2 2026", lines=["revenue"]))
    view = cov.coverage_view(_record([_period("quarter", "2026-06-30", cells)]), [], {}, CUTOFFS, date(2026, 10, 15))
    assert view["gaps"][0]["as_of"] == "2026-08-05"


def test_a_withheld_fiscal_name_is_listed():
    cells = _cells(fiscal_identity=cov.cell("conflicting", "identity_ambiguous"))
    view = cov.coverage_view(_record([_period("quarter", "2026-06-30", cells)]), [], {}, CUTOFFS, date(2026, 10, 15))
    assert view["withheld"][0]["rule"] == "conflicting.identity_ambiguous"


def test_a_withheld_fourth_quarter_is_listed_with_its_note():
    tables = {"income": {"periods": [{"key": "Q:2024-12-31", "label": "Q4 2024"}],
                         "flags": {"withheld_quarters": [{"line": "revenue", "period": "Q:2024-12-31", "note": "Q4 withheld."}]}}}
    view = cov.coverage_view(_record([]), [], tables, CUTOFFS, date(2026, 10, 15))
    assert view["withheld"] == [{"period_key": "Q:2024-12-31", "period_label": "Q4 2024", "end": "2024-12-31",
                                 "what": "xbrl_income:revenue", "rule": "withheld.derived_q4_restated_year", "reason": "Q4 withheld."}]


def test_a_failed_filing_is_not_indexed_with_its_reason():
    row = {"accession": "0000000001-26-000001", "form": "10-Q", "filing_date": date(2026, 8, 5),
           "report_date": date(2026, 6, 30), "status": "failed", "error_code": "RateLimitError",
           "primary_chunks": 0, "ex99_chunks": 0}
    view = cov.coverage_view(_record([]), [row], {}, CUTOFFS, date(2026, 10, 15))
    assert view["filings"][0]["state"] == "not_indexed" and "rate limit" in view["filings"][0]["reason"]


def test_an_8k_is_indexed_only_through_its_exhibit():
    row = {"accession": "0000000001-26-000002", "form": "8-K", "filing_date": date(2026, 8, 5), "report_date": None,
           "status": "ingested", "error_code": None, "primary_chunks": 4, "ex99_chunks": 0}
    view = cov.coverage_view(_record([]), [row], {}, CUTOFFS, date(2026, 10, 15))
    assert view["filings"][0]["state"] == "not_indexed"


def test_an_uncached_calendar_is_reported_with_its_reason():
    view = cov.coverage_view(_record([], cache_status="not_cached"), [], {}, CUTOFFS, date(2026, 10, 15))
    assert view["calendar"]["status"] == "unavailable" and "not in the local EDGAR cache" in view["calendar"]["reason"]


def test_the_view_lists_the_meaning_of_each_rule_it_uses():
    view = cov.coverage_view(_record([_period("quarter", "2026-06-30", _cells())]), [], {}, CUTOFFS, date(2026, 10, 15))
    assert view["rules"]["supported.column_built"] == cov.RULES[("supported", "column_built")]


def test_uncached_submissions_are_read_as_missing_without_creating_files(tmp_path):
    submissions, meta = cov.cached_submissions(320193, tmp_path)
    assert (submissions, meta, list(tmp_path.iterdir())) == (None, {"status": "not_cached"}, [])
