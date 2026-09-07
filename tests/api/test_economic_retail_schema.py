"""Monthly sales totals retain their dollars and survey-period identity."""
from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from api.economic_release_schemas import EconomicReading, EconomicRelease


def sales_reading(**changes):
    return EconomicReading.model_validate({
        "id": "retail_sales_total", "label": "Retail and food services sales",
        "value": 763_602_000_000, "unit": "USD", "change_basis": "monthly_total",
        "seasonal_adjustment": "seasonally_adjusted", "source_excerpt": "763,602 million dollars",
        **changes,
    })


def retail_release(**changes):
    return EconomicRelease.model_validate({
        "id": "retail-example", "family": "retail_sales", "title": "Retail sales — July 2026",
        "published_at": datetime(2026, 8, 14, 12, 30, tzinfo=timezone.utc),
        "reference_period_label": "July 2026", "reference_period_basis": "reference_month",
        "estimate_stage": "advance", "vintage_note": "Dated source snapshot",
        "is_latest_release": True, "readings": [sales_reading()],
        "source_url": "https://www.census.gov/retail/marts/www/marts_current.pdf",
        "retrieved_at": datetime(2026, 9, 7, tzinfo=timezone.utc), **changes,
    })


def test_monthly_sales_keep_their_full_dollar_value_without_annualizing():
    assert sales_reading().value == 763_602_000_000


@pytest.mark.parametrize("changes", [
    {"unit": "percent"}, {"unit": "claims"}, {"unit": "jobs"},
    {"change_basis": "monthly_level"}, {"change_basis": "mom"},
    {"change_basis": "annualized_qoq"}, {"value": -1}, {"value": 10.25},
    {"prior_period": {"value": -1, "period_label": "June 2026", "note": "Prior sales"}},
])
def test_sales_totals_cannot_be_rates_counts_or_negative_fractional_dollars(changes):
    with pytest.raises(ValidationError):
        sales_reading(**changes)


def test_an_advance_retail_release_keeps_a_reference_month_without_invented_survey_dates():
    release = retail_release()
    assert (release.reference_period_basis, release.reference_period_start, release.reference_period_end) == ("reference_month", None, None)


@pytest.mark.parametrize("changes", [
    {"reference_period_start": date(2026, 7, 1), "reference_period_end": date(2026, 7, 31)},
    {"reference_period_end": date(2026, 7, 31)}, {"estimate_stage": "monthly_release"},
    {"estimate_stage": "second"}, {"family": "gdp"},
])
def test_an_advance_sales_reference_month_cannot_acquire_another_release_basis(changes):
    with pytest.raises(ValidationError):
        retail_release(**changes)
