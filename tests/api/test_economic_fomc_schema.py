"""Ranges and policy dates cannot silently change other economic reading units."""
from datetime import date, datetime, timezone
import pytest

from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from tests.api.test_economic_fomc import parse, PRIOR


def range_reading(**changes):
    data=dict(id="federal_funds_target_range",label="Federal funds target range",value=3.5,upper_value=3.75,
              change_basis="target_range",source_excerpt="Printed policy decision.")
    data.update(changes)
    return EconomicReading(**data)


def comparison(**changes):
    data=dict(value=3.5,upper_value=3.75,period_label="June17 decision",source_url=PRIOR,
              published_at=datetime(2026,6,17,18,tzinfo=timezone.utc),note="Prior statement.")
    data.update(changes)
    return EconomicComparison(**data)


@pytest.mark.parametrize("changes",[{"value":None},{"upper_value":None},{"value":4},{"upper_value":float("inf")},
    {"value":float("nan")},{"unit":"jobs"},{"unit":"USD"},{"change_from_prior_period":0.25},
    {"seasonal_adjustment":"seasonally_adjusted"}])
def test_target_range_requires_finite_ordered_paired_percent_endpoints(changes):
    with pytest.raises(ValueError):range_reading(**changes)


@pytest.mark.parametrize("changes",[{"upper_value":None},{"upper_value":float("nan")},{"upper_value":3},
    {"source_url":None},{"published_at":None},{"published_at":datetime(2026,6,17,18)}])
def test_prior_policy_comparison_requires_both_bounds_and_its_own_source_clock(changes):
    with pytest.raises(ValueError):range_reading(prior_period=comparison(**changes))


@pytest.mark.parametrize("field",["prior_period","prior_estimate","prior_period_unrevised"])
def test_nonrange_readings_reject_upper_endpoints_in_any_comparison(field):
    with pytest.raises(ValueError):
        EconomicReading(id="cpi",label="CPI",value=0.2,change_basis="mom",source_excerpt="source",**{field:comparison()})


def test_nonrange_readings_reject_an_upper_endpoint_on_the_main_value():
    with pytest.raises(ValueError):range_reading(change_basis="mom")


@pytest.mark.parametrize("field",["prior_estimate","prior_period_unrevised"])
def test_policy_range_does_not_relabel_prior_decisions_as_revisions(field):
    with pytest.raises(ValueError):range_reading(**{field:comparison()})


@pytest.mark.parametrize("changes",[{"family":"cpi"},{"estimate_stage":"monthly_release"},
    {"reference_period_basis":"reference_month"},{"decision_date":None},{"decision_date":date(2026,7,28)},
    {"reference_period_start":date(2026,7,1),"reference_period_end":date(2026,7,31)},
    {"publication_basis":"feed_entry","vintage":"feed_snapshot"},{"effective_date":date(2026,7,28)},
    {"published_at":datetime(2026,7,29,18)}])
def test_policy_release_requires_its_own_family_stage_publication_and_date_contract(changes):
    data=parse().model_dump();data.update(changes)
    with pytest.raises(ValueError):EconomicRelease.model_validate(data)


def test_target_range_keeps_a_same_value_prior_decision_with_its_own_source():
    value=range_reading(prior_period=comparison())
    assert (value.value,value.upper_value,value.prior_period.value,value.prior_period.upper_value) == (3.5,3.75,3.5,3.75)


def test_prior_policy_source_must_precede_the_selected_decision():
    data=parse().model_dump();data["readings"][0]["prior_period"]=comparison(published_at=datetime(2026,8,1,tzinfo=timezone.utc)).model_dump()
    with pytest.raises(ValueError):EconomicRelease.model_validate(data)


def test_scalar_comparisons_keep_null_new_fields_without_new_source_requirements():
    value=EconomicComparison(value=0.1,period_label="June2026",note="same release")
    assert (value.upper_value,value.source_url,value.published_at)==(None,None,None)
