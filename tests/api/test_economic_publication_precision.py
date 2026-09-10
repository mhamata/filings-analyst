"""Publication precision preserves what a source actually states."""
from datetime import datetime, timezone

from pydantic import ValidationError
import pytest

from api.economic_release_schemas import EconomicReading, EconomicRelease


def index_reading(**changes):
    return EconomicReading.model_validate({
        "id": "consumer_sentiment", "label": "Consumer sentiment", "value": 51.7,
        "unit": "index_points", "change_basis": "index_level",
        "prior_period": {"value": 55.2, "period_label": "July 2026", "note": "Same snapshot."},
        "prior_year": {"value": 58.2, "period_label": "August 2025", "note": "Same snapshot."},
        "percent_change_from_prior_period": -6.3, "percent_change_from_prior_year": -11.2,
        "source_excerpt": "Index of Consumer Sentiment | 51.7 | 55.2 | 58.2 | -6.3% | -11.2%",
        **changes,
    })


def snapshot(**changes):
    return EconomicRelease.model_validate({
        "id": "michigan-2026-08-final", "family": "michigan_sentiment",
        "title": "Final Results for August 2026", "published_at": None,
        "publication_precision": "unknown", "publication_basis": "official_page_snapshot",
        "reference_period_label": "August 2026", "reference_period_basis": "reference_month",
        "estimate_stage": "final", "vintage": "page_snapshot", "vintage_note": "Mutable official page.",
        "is_latest_release": True, "readings": [index_reading()],
        "source_url": "https://www.sca.isr.umich.edu/", "source_sha256": "a" * 64,
        "retrieved_at": datetime(2026, 9, 7, 21, tzinfo=timezone.utc), **changes,
    })


def test_an_undated_official_snapshot_does_not_acquire_a_publication_or_measurement_interval():
    value = snapshot()
    assert (value.published_at, value.published_date, value.reference_period_start, value.reference_period_end) == (None,) * 4


def test_a_source_that_states_only_a_date_keeps_it_without_creating_midnight():
    value = snapshot(publication_precision="date", published_date="2026-08-28")
    assert (str(value.published_date), value.published_at) == ("2026-08-28", None)


def test_a_stated_publication_clock_retains_its_timezone_and_timestamp_precision():
    value = snapshot(publication_precision="timestamp", published_at="2026-08-28T10:00:00-04:00")
    assert value.published_at.isoformat() == "2026-08-28T10:00:00-04:00"


@pytest.mark.parametrize("changes", [
    {"published_at": "2026-08-28T14:00:00Z"}, {"published_date": "2026-08-28"},
    {"publication_precision": "date"},
    {"publication_precision": "date", "published_date": "2026-08-28", "published_at": "2026-08-28T00:00:00Z"},
    {"publication_precision": "timestamp"},
    {"publication_precision": "timestamp", "published_at": "2026-08-28T10:00:00"},
    {"publication_precision": "timestamp", "published_at": "2026-08-28T14:00:00Z", "published_date": "2026-08-28"},
    {"publication_precision": "timestamp", "published_at": "2026-09-11T14:00:00Z"},
    {"publication_precision": "date", "published_date": "2026-09-11"},
    {"retrieved_at": "2026-09-07T10:00:00"},
])
def test_publication_shapes_reject_inferred_conflicting_or_future_timing(changes):
    with pytest.raises(ValidationError):
        snapshot(**changes)


@pytest.mark.parametrize("changes", [
    {"publication_basis": "official_release"}, {"vintage": "release_snapshot"},
    {"publication_basis": "feed_entry", "vintage": "feed_snapshot"},
    {"family": "cpi"}, {"estimate_stage": "monthly_release"},
    {"reference_period_start": "2026-08-01", "reference_period_end": "2026-08-31"},
    {"source_sha256": None}, {"source_sha256": "unknown"}, {"source_sha256": "A" * 64},
    {"source_url": "https://example.com/sentiment"}, {"readings": []},
])
def test_survey_snapshots_retain_their_source_family_stage_and_reference_month(changes):
    with pytest.raises(ValidationError):
        snapshot(**changes)


@pytest.mark.parametrize("stage", ["preliminary", "final"])
def test_both_explicit_survey_stages_can_be_preserved(stage):
    assert snapshot(estimate_stage=stage).estimate_stage == stage


def test_an_index_keeps_the_level_and_printed_percentage_changes_in_separate_fields():
    value = index_reading()
    assert (value.value, value.unit, value.percent_change_from_prior_period, value.change_from_prior_period) == (51.7, "index_points", -6.3, None)


@pytest.mark.parametrize("changes", [
    {"unit": "percent"}, {"change_basis": "mom"}, {"value": -1},
    {"value": float("nan")}, {"value": None},
    {"percent_change_from_prior_year": float("inf")},
    {"prior_period": None}, {"prior_year": None},
    {"prior_period": {"value": 0, "period_label": "July 2026", "note": "Zero divisor."}},
    {"prior_year": {"value": -1, "period_label": "August 2025", "note": "Invalid index."}},
    {"change_from_prior_period": -6.3}, {"seasonal_adjustment": "seasonally_adjusted"},
    {"prior_estimate": {"value": 51.7, "period_label": "August 2026", "note": "Unstated preliminary."}},
])
def test_index_readings_do_not_relabel_percentages_or_infer_revision_inputs(changes):
    with pytest.raises(ValidationError):
        index_reading(**changes)


def test_other_release_measures_cannot_inherit_index_comparisons():
    with pytest.raises(ValidationError):
        EconomicReading(id="cpi", label="CPI", value=0.2, change_basis="mom", source_excerpt="Source.",
                        percent_change_from_prior_period=-6.3)
