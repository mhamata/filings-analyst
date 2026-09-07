"""Producer-price changes retain their source, adjustment and release basis."""
from pydantic import ValidationError
import pytest

from api.economic_release_schemas import EconomicRelease


def release(**changes):
    return {
        "id": "ppi-2026-07", "family": "ppi", "title": "Producer Price Indexes — July 2026",
        "published_at": "2026-08-13T08:30:00-04:00", "publication_basis": "official_release",
        "reference_period_label": "July 2026", "reference_period_basis": "reference_month",
        "estimate_stage": "monthly_release", "vintage": "release_snapshot",
        "vintage_note": "Values remain preliminary in this source snapshot.", "is_latest_release": True,
        "readings": [{"id": "ppi_final_demand_mom", "label": "PPI · final demand", "value": 0.0,
            "unit": "percent", "change_basis": "mom", "seasonal_adjustment": "seasonally_adjusted",
            "prior_period": {"value": -0.1, "period_label": "June 2026", "note": "As reported in this same release."},
            "source_excerpt": "Final demand | July 2026 | 0.0; June 2026 | -0.1"}],
        "source_url": "https://www.bls.gov/news.release/pdf/ppi.pdf", "source_sha256": "a" * 64,
        "retrieved_at": "2026-09-07T22:23:18+00:00", **changes,
    }


def test_an_unchanged_month_preserves_its_negative_prior_without_inventing_observation_boundaries():
    value = EconomicRelease.model_validate(release())
    assert (value.readings[0].value, value.readings[0].prior_period.value,
            value.reference_period_start, value.reference_period_end) == (0.0, -0.1, None, None)


@pytest.mark.parametrize("changes", [
    {"source_sha256": None}, {"source_sha256": "A" * 64},
    {"source_url": "https://www.bls.gov/news.release/pdf/cpi.pdf"},
    {"publication_basis": "feed_entry", "vintage": "feed_snapshot"},
    {"estimate_stage": "advance"}, {"estimate_stage": "preliminary"},
    {"reference_period_basis": "calendar_interval", "reference_period_start": "2026-07-01", "reference_period_end": "2026-07-31"},
    {"reference_period_start": "2026-07-01"}, {"reference_period_end": "2026-07-31"},
    {"publication_precision": "unknown", "published_at": None},
    {"publication_precision": "date", "published_at": None, "published_date": "2026-08-13"},
    {"readings": []},
])
def test_missing_or_incompatible_ppi_source_and_publication_identity_is_rejected(changes):
    with pytest.raises(ValidationError):
        EconomicRelease.model_validate(release(**changes))


@pytest.mark.parametrize("changes", [
    {"unit": "index_points"}, {"unit": "USD"}, {"change_basis": "monthly_level"},
    {"seasonal_adjustment": "unspecified"}, {"seasonal_adjustment": "not_seasonally_adjusted"},
    {"prior_estimate": {"value": 0.1, "period_label": "July 2026", "note": "Unverified earlier estimate."}},
    {"prior_period_unrevised": {"value": -0.3, "period_label": "June 2026", "note": "Unverified earlier release."}},
    {"change_from_prior_period": 0.1}, {"upper_value": 0.2},
])
def test_monthly_ppi_cannot_be_relabelled_as_an_index_or_an_inferred_revision(changes):
    data = release()
    data["readings"][0].update(changes)
    with pytest.raises(ValidationError):
        EconomicRelease.model_validate(data)


def test_annual_ppi_retains_unadjusted_percent_and_no_prior_rate():
    data = release()
    data["readings"][0].update(id="ppi_final_demand_yoy", value=4.7, change_basis="yoy",
                               seasonal_adjustment="not_seasonally_adjusted", prior_period=None)
    value = EconomicRelease.model_validate(data)
    assert (value.readings[0].value, value.readings[0].seasonal_adjustment, value.readings[0].prior_period) == (4.7, "not_seasonally_adjusted", None)


@pytest.mark.parametrize("wrong_field", ["seasonal_adjustment", "prior_period"])
def test_annual_ppi_rejects_a_monthly_basis_or_unsupported_prior_rate(wrong_field):
    data = release()
    data["readings"][0].update(id="ppi_final_demand_yoy", value=4.7, change_basis="yoy",
                               seasonal_adjustment="not_seasonally_adjusted", prior_period=None)
    data["readings"][0][wrong_field] = "seasonally_adjusted" if wrong_field == "seasonal_adjustment" else {
        "value": -0.1, "period_label": "June 2026", "note": "Monthly rate cannot act as an annual comparison."}
    with pytest.raises(ValidationError):
        EconomicRelease.model_validate(data)
