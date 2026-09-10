"""Revenue streaks retain missing-history bounds, fiscal continuity and exact source inputs."""
from datetime import date, timedelta

import pytest

from api.services.calendar_context import growth_streak, metric_evidence


def quarters(values):
    ends = [date(year, month, day) for year in (2024, 2025, 2026)
            for month, day in ((3, 31), (6, 30), (9, 30), (12, 31))]
    return [{"val": value, "concept": "Revenues", "unit": "USD", "start_date": (ends[index-1]+timedelta(days=1)) if index else date(2024, 1, 1),
             "end_date": ends[index], "fixture_year": ends[index].year, "fixture_quarter": index % 4 + 1} for index, value in enumerate(values)]



def identities(rows, offset=0):
    return {str(row["end_date"]): {"fiscal_year": row["fixture_year"] + (row["fixture_quarter"] + offset > 4),
        "fiscal_quarter": (row["fixture_quarter"] - 1 + offset) % 4 + 1,
        "period_kind": "quarter", "accessions": ["fixture"], "basis": "sec_own_period_focus"} for row in rows}


def test_a_streak_with_no_observed_stopping_quarter_is_a_lower_bound():
    rows = quarters(range(1, 13))
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (8, "at_least")


def test_a_sourced_non_growing_quarter_ends_an_exact_streak():
    rows = quarters([10, 10, 10, 10, 9, 11, 12, 13])
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (3, "exact")


def test_a_flat_latest_comparison_is_an_exact_zero_streak():
    rows = quarters([10, 11, 12, 13, 10])
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (0, "exact")


@pytest.mark.parametrize("prior", [0, -10])
def test_nonpositive_prior_year_revenue_makes_the_latest_growth_comparison_unknown(prior):
    rows = quarters([prior, 11, 12, 13, 14])
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_a_missing_quarter_cannot_be_skipped_to_continue_the_streak():
    rows = quarters(range(1, 9)); del rows[4]
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_older_missing_history_keeps_only_the_verified_recent_lower_bound():
    rows = quarters(range(1, 13)); del rows[1]
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (6, "at_least")


def test_contiguous_fiscal_labels_cannot_hide_a_gap_in_actual_dates():
    rows = quarters(range(1, 6)); rows[-1]["start_date"] += timedelta(days=12)
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_quarters_sharing_an_inclusive_end_day_cannot_continue_a_streak():
    rows = quarters(range(1, 6)); rows[-1]["start_date"] = rows[-2]["end_date"]
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_different_revenue_concepts_are_not_assumed_comparable():
    rows = quarters(range(1, 6)); rows[0]["concept"] = "NetInterestIncome"
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_quarter_duration_changes_beyond_one_week_are_not_compared():
    rows = quarters(range(1, 6)); rows[-1]["end_date"] -= timedelta(days=9)
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_week_based_fiscal_quarters_can_differ_by_one_week():
    rows = quarters(range(1, 6)); rows[-1]["end_date"] += timedelta(days=7)
    assert growth_streak(rows, identities(rows), rows[-1]["end_date"])[:2] == (1, "at_least")


def test_a_streak_cannot_describe_a_different_latest_quarter():
    rows = quarters(range(1, 6))
    assert growth_streak(rows, identities(rows), date(2026, 9, 30))[:2] == (None, "unavailable")


def test_a_non_calendar_fiscal_year_preserves_consecutive_periods():
    rows = quarters(range(1, 9))
    assert growth_streak(rows, identities(rows, offset=1), rows[-1]["end_date"])[:2] == (4, "at_least")


def test_missing_fiscal_metadata_does_not_invent_fiscal_continuity():
    rows = quarters(range(1, 6))
    assert growth_streak(rows, None, rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_metric_evidence_keeps_separate_filing_dates_and_input_periods():
    evidence = metric_evidence({"period": "Q2 FY2026", "period_end": "2026-06-30", "unit": "USD", "sources": [
        {"concept": "us-gaap:Revenues", "value": 120, "period_start": "2026-04-01", "period_end": "2026-06-30",
         "filed_date": "2026-08-02", "form": "10-Q", "accession": "0000000001-26-000001", "url": "https://www.sec.gov/Archives/edgar/data/1/source.htm"}]}, "revenue")
    assert (evidence.sources[0].period_end, evidence.sources[0].filed_date) == ("2026-06-30", "2026-08-02")


@pytest.mark.parametrize("value", [None, float("inf"), True])
def test_metric_evidence_rejects_missing_or_nonfinite_source_inputs(value):
    provenance = {"sources": [{"url": "https://www.sec.gov/Archives/edgar/data/1/source.htm", "accession": "source", "period_end": "2026-06-30", "value": value}]}
    assert metric_evidence(provenance, "revenue") is None


def test_a_single_source_link_without_the_calculation_inputs_is_not_full_evidence():
    assert metric_evidence({"url": "https://www.sec.gov/Archives/edgar/data/1/source.htm"}, "revenue_yoy") is None


def test_a_derived_quarter_cannot_masquerade_as_a_filed_leaf():
    provenance = {"sources": [{"url": "https://www.sec.gov/Archives/edgar/data/1/source.htm", "accession": "source",
        "period_end": "2026-06-30", "value": 25.0, "derived": True}]}
    assert metric_evidence(provenance, "revenue") is None


def test_a_revenue_evidence_input_cannot_use_per_share_units():
    provenance = {"sources": [{"url": "https://www.sec.gov/Archives/edgar/data/1/source.htm", "accession": "source",
        "period_end": "2026-06-30", "value": 25.0, "unit": "USD/shares"}]}
    assert metric_evidence(provenance, "revenue") is None


def test_a_calculation_with_missing_source_inputs_is_withheld():
    provenance = {"sources": [{"id": "source", "url": "https://www.sec.gov/Archives/edgar/data/1/source.htm", "accession": "source",
        "period_end": "2026-06-30", "value": 25.0}], "derivations": [{"id": "quarter", "concept": "Revenues", "value": 10,
        "unit": "USD", "period_start": "2026-04-01", "period_end": "2026-06-30", "derived": True, "derived_from": "year_to_date",
        "op": "subtract", "formula": "source - missing", "inputs": ["source", "missing"]}], "root_inputs": ["quarter"]}
    assert metric_evidence(provenance, "revenue") is None


def test_explicit_empty_metric_roots_do_not_invent_a_complete_graph():
    provenance = {"root_inputs": [], "sources": [{"id": "source", "url": "https://www.sec.gov/Archives/edgar/data/1/source.htm",
        "accession": "source", "period_end": "2026-06-30", "value": 25.0}]}
    assert metric_evidence(provenance, "revenue") is None


def test_finite_decimal_filed_values_remain_available_after_source_graph_normalization():
    from decimal import Decimal
    provenance = {"sources": [{"url": "https://www.sec.gov/Archives/edgar/data/1/source.htm", "accession": "source",
        "period_end": "2026-06-30", "value": Decimal("25.25")}]}
    assert metric_evidence(provenance, "revenue").sources[0].value == 25.25


def nested_quarter_provenance():
    # Exercise the actual engine's annual/YTD graph, including nested quarters.
    from fa import pipeline, statements
    rows = [{"concept": "Revenues", "unit": "USD", "val": value, "start_date": date(2025, 1, 1), "end_date": end,
        "filed": date(2026, 2, 1), "form": "10-K" if end.month == 12 else "10-Q", "accession": f"0000000001-26-00000{index}",
        "primary_doc": "financials.htm", "frame": None} for index, (value, end) in enumerate([
            (10., date(2025, 3, 31)), (35., date(2025, 6, 30)), (77., date(2025, 9, 30)), (140., date(2025, 12, 31))], 1)]
    quarter = statements.canonical_series(statements.line_item("revenue"), rows)["quarter"][0]
    return pipeline._metric_provenance(1, "revenue", [quarter], year_end_month=12)


def test_nested_quarter_derivations_expose_filed_ytd_leaves_and_explicit_intermediates():
    evidence = metric_evidence(nested_quarter_provenance(), "revenue")
    assert (sorted(source.value for source in evidence.sources), sorted(value.value for value in evidence.derivations)) == ([10., 35., 77., 140.], [25., 42., 63.])


@pytest.mark.parametrize("index", [0, 1, 2])
@pytest.mark.parametrize("change", [{"value": 999}, {"unit": "shares"}, {"concept": "us-gaap:NetIncomeLoss"},
    {"period_start": "2025-09-30"}, {"period_end": "2025-12-30"}, {"formula": "The company reported 999"}, {"value": True}])
def test_every_intermediate_must_reproduce_its_value_units_concept_and_residual_period(index, change):
    provenance = nested_quarter_provenance()
    provenance["derivations"][index].update(change)
    assert metric_evidence(provenance, "revenue") is None


def test_subtraction_cannot_remove_the_same_input_twice_even_with_a_matching_total():
    provenance = nested_quarter_provenance()
    node = provenance["derivations"][-1]
    node["inputs"].append(node["inputs"][1])
    node["value"] -= 10
    node["formula"] = " − ".join(node["inputs"])
    assert metric_evidence(provenance, "revenue") is None


def test_calculation_inputs_cannot_overlap_even_when_the_arithmetic_matches():
    provenance = nested_quarter_provenance()
    source = next(source for source in provenance["sources"] if source["value"] == 10)
    source["period_end"] = "2025-04-01"
    assert metric_evidence(provenance, "revenue") is None


def test_extra_filed_leaves_that_do_not_support_any_metric_root_are_withheld():
    provenance = nested_quarter_provenance()
    provenance["sources"].append({**provenance["sources"][0], "id": "unrelated-source"})
    assert metric_evidence(provenance, "revenue") is None


def test_derived_dollar_values_match_only_their_own_scaled_quarter_value():
    from api.services.calendar_context import matches_displayed_metric
    evidence = metric_evidence(nested_quarter_provenance(), "revenue")
    assert (matches_displayed_metric(evidence, 63 / 1e9), matches_displayed_metric(evidence, 999 / 1e9)) == (True, False)


def test_a_large_dollar_amount_does_not_grant_a_percentage_sized_arithmetic_tolerance():
    provenance = nested_quarter_provenance()
    for node in [*provenance["sources"], *provenance["derivations"]]:
        node["value"] *= 1e9
    provenance["derivations"][-1]["value"] += 1
    assert metric_evidence(provenance, "revenue") is None


def test_a_missing_source_identity_cannot_be_reconstructed_from_fiscal_geometry():
    rows = quarters(range(1, 6))
    proven = identities(rows)
    del proven[str(rows[0]["end_date"])]
    assert growth_streak(rows, proven, rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_an_issuer_year_transition_cannot_be_counted_as_consecutive_growth():
    rows = quarters(range(1, 6))
    proven = identities(rows)
    proven[str(rows[-1]["end_date"])]["fiscal_year"] += 1
    assert growth_streak(rows, proven, rows[-1]["end_date"])[:2] == (None, "unavailable")


def test_calendar_context_reads_one_issuer_identity_map_and_retains_it_in_metric_sources(monkeypatch):
    from contextlib import contextmanager
    from api.services import calendar_context
    from fa import pipeline

    connection = object()
    rows = quarters(range(1, 6))
    for index, row in enumerate(rows):
        row.update(accession=f"0000000001-25-00000{index}", primary_doc="issuer.htm",
                   filed=row["end_date"] + timedelta(days=40), form="10-Q", derived=False)
    proven = identities(rows)
    for item in proven.values():
        item["fiscal_year"] += 1
    loads = []

    @contextmanager
    def connect():
        yield connection

    def load(selected, cik):
        loads.append((selected, cik))
        return proven

    monkeypatch.setattr(calendar_context.documents, "_connection", connect)
    monkeypatch.setattr(calendar_context.documents, "_query", lambda *_: [{"cik": 1}])
    monkeypatch.setattr(calendar_context.fiscal_identity, "load_identities", load)
    monkeypatch.setattr(pipeline, "_series", lambda *_: rows)
    result = calendar_context.growth_context.__wrapped__("ISSUER", str(rows[-1]["end_date"]))

    assert (loads, result["growth_streak"], result["growth_streak_evidence"].period,
            result["current_revenue_evidence"].period, result["revenue_yoy_evidence"].period) == (
        [(connection, 1)], 1, "Q1 2026", "Q1 2026", "Q1 2026")
