"""Housing and new orders retain their distinct monthly units and sources."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from api import runtime
from api.economic_release_schemas import EconomicReading, EconomicRelease
from api.routes.economic_releases import router
from api.services import economic_census as census, economic_releases as service
from api.services import economic_durable_pdf, economic_durable_pdf_reader
from api.services import economic_housing_pdf, economic_housing_pdf_reader

FAMILIES = {
    "housing_starts": (economic_housing_pdf_reader, "read_housing_pdf", economic_housing_pdf, "parse_housing_pdf",
                       "https://www.census.gov/construction/nrc/pdf/newresconst.pdf", "monthly_release"),
    "durable_goods": (economic_durable_pdf_reader, "read_durable_pdf", economic_durable_pdf, "parse_durable_pdf",
                      "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf", "advance"),
}
VERIFIED_AT = datetime(2026, 9, 7, 20, tzinfo=timezone.utc)


class VerificationClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return VERIFIED_AT.astimezone(tz) if tz is not None else VERIFIED_AT.replace(tzinfo=None)


def reading(**changes):
    return EconomicReading.model_validate({"id": "housing_starts_saar", "label": "Housing starts", "value": 1239000,
        "unit": "housing_units", "change_basis": "annualized_monthly_level", "seasonal_adjustment": "seasonally_adjusted",
        "source_excerpt": "Housing starts annual rate: 1,239,000.", **changes})


def release(family="housing_starts", **changes):
    # Isolated transport contracts use coherent examples; the parser suites
    # separately verify the actual Census documents and table geometry.
    readings = [reading(), reading(id="housing_starts_mom", value=-12.4, unit="percent", change_basis="mom"),
                reading(id="housing_starts_yoy", value=-13.5, unit="percent", change_basis="yoy")]
    if family == "durable_goods":
        readings = [reading(id=identifier, value=value, unit=unit, change_basis=basis) for identifier, value, unit, basis in [
            ("durable_new_orders_total", 339250000000, "USD", "monthly_total"),
            ("durable_new_orders_mom", 1.1, "percent", "mom"),
            ("durable_ex_transport_new_orders_total", 223066000000, "USD", "monthly_total"),
            ("durable_ex_transport_new_orders_mom", 0.4, "percent", "mom")]]
    return EconomicRelease.model_validate({"id": family, "family": family, "title": f"{family} — July 2026",
        "published_at": datetime(2026, 8, 26, 12, 30, tzinfo=timezone.utc), "reference_period_label": "July 2026",
        "reference_period_basis": "reference_month", "estimate_stage": FAMILIES[family][5],
        "vintage_note": "Dated release snapshot.", "is_latest_release": True, "readings": readings,
        "source_url": FAMILIES[family][4], "retrieved_at": datetime(2026, 9, 7, tzinfo=timezone.utc), **changes})


@pytest.mark.parametrize("changes", [
    {"unit": "percent"}, {"change_basis": "monthly_level"}, {"change_basis": "mom"},
    {"seasonal_adjustment": "unspecified"}, {"seasonal_adjustment": "not_seasonally_adjusted"},
    {"value": -1}, {"value": 1.5}, {"change_from_prior_period": 100},
    {"prior_period": {"value": -1, "period_label": "June 2026", "note": "Invalid prior"}},
])
def test_housing_rates_cannot_be_monthly_counts_percentages_or_unadjusted_levels(changes):
    with pytest.raises(ValidationError):
        reading(**changes)


def test_zero_housing_rate_preserves_its_unit_and_annualized_basis():
    value = reading(value=0)
    assert (value.value, value.unit, value.change_basis) == (0, "housing_units", "annualized_monthly_level")


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("changes", [
    {"reference_period_basis": "calendar_interval", "reference_period_start": "2026-07-01", "reference_period_end": "2026-07-31"},
    {"reference_period_start": "2026-07-01", "reference_period_end": "2026-07-31"},
    {"publication_basis": "feed_entry", "vintage": "feed_snapshot"}, {"estimate_stage": "second"},
])
def test_new_census_families_cannot_acquire_invented_survey_boundaries_or_another_publication_basis(family, changes):
    with pytest.raises(ValidationError):
        release(family, **changes)


def test_a_housing_rate_cannot_be_relabelled_as_an_employment_reading():
    with pytest.raises(ValidationError):
        EconomicRelease.model_validate({**release().model_dump(), "family": "employment"})


@pytest.fixture
def sources(monkeypatch):
    census.census_releases.clear()
    monkeypatch.setattr(census, "datetime", VerificationClock)
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    mocks = {}
    for family, (reader, read_name, parser, parse_name, _, _) in FAMILIES.items():
        pair = SimpleNamespace(read=Mock(return_value=object()), parse=Mock(return_value=release(family)))
        monkeypatch.setattr(reader, read_name, pair.read)
        monkeypatch.setattr(parser, parse_name, pair.parse)
        mocks[family] = pair
    monkeypatch.setattr(service, "_live", lambda *args: pytest.fail("Census must not query BEA"))
    yield mocks
    census.census_releases.clear()


@pytest.mark.parametrize("family", FAMILIES)
def test_each_census_family_reads_only_its_fixed_pdf_and_reuses_the_verified_snapshot(sources, family):
    result = service.economic_releases_view(family)
    again = service.economic_releases_view(family)
    other = next(key for key in FAMILIES if key != family)
    assert (result, result.availability, result.source_url, sources[family].read.call_count,
            sources[other].read.call_count) == (again, runtime.Availability.HEALTHY, FAMILIES[family][4], 1, 0)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("stage", ["read", "parse"])
def test_census_source_failure_withholds_values_without_source_substitution_or_private_details(sources, family, stage):
    getattr(sources[family], stage).side_effect = ValueError("Private decoder details")
    result = service.economic_releases_view(family)
    assert (result.availability, result.releases, result.source_url, "Private" in " ".join(result.notes)) == (
        runtime.Availability.UNAVAILABLE, [], FAMILIES[family][4], False)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("defect", ["source", "family", "unit", "missing", "duplicate", "unadjusted"])
def test_census_parser_output_must_preserve_unique_complete_series_and_source_identity(sources, family, defect):
    parsed = release(family)
    if defect == "source": parsed = parsed.model_copy(update={"source_url": "https://example.com/source.pdf"})
    if defect == "family": parsed = parsed.model_copy(update={"family": "gdp"})
    if defect == "unit": parsed = parsed.model_copy(update={"readings": [parsed.readings[0].model_copy(update={"unit": "percent"}), *parsed.readings[1:]]})
    if defect == "missing": parsed = parsed.model_copy(update={"readings": parsed.readings[1:]})
    if defect == "duplicate": parsed = parsed.model_copy(update={"readings": [*parsed.readings, parsed.readings[0]]})
    if defect == "unadjusted": parsed = parsed.model_copy(update={"readings": [parsed.readings[0].model_copy(update={"seasonal_adjustment": "unspecified"}), *parsed.readings[1:]]})
    sources[family].parse.return_value = parsed
    result = service.economic_releases_view(family)
    assert (result.availability, result.releases) == (runtime.Availability.UNAVAILABLE, [])


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("defect", ["negative_level", "fractional_level", "invalid_unit", "nan_change", "negative_prior", "survey_boundaries"])
def test_copied_invalid_models_are_revalidated_inside_the_unavailable_boundary(sources, family, defect):
    parsed = release(family)
    if defect == "survey_boundaries":
        parsed = parsed.model_copy(update={"reference_period_start": date(2026, 7, 1), "reference_period_end": date(2026, 7, 31)})
    else:
        rows = list(parsed.readings)
        if defect in {"negative_level", "fractional_level"}:
            rows[0] = rows[0].model_copy(update={"value": -1 if defect == "negative_level" else 1.5})
        elif defect == "invalid_unit":
            rows[0] = rows[0].model_copy(update={"unit": "claims"})
        elif defect == "nan_change":
            rows[1] = rows[1].model_copy(update={"value": float("nan")})
        else:
            from api.economic_release_schemas import EconomicComparison
            rows[0] = rows[0].model_copy(update={"prior_period": EconomicComparison(value=-1, period_label="June 2026", note="Invalid copied level")})
        parsed = parsed.model_copy(update={"readings": rows})
    sources[family].parse.return_value = parsed
    result = service.economic_releases_view(family)
    assert (result.availability, result.releases) == (runtime.Availability.UNAVAILABLE, [])


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("changes", [
    {"published_at": datetime(2026, 8, 26, 12, 30)},
    {"retrieved_at": datetime(2026, 9, 7)},
    {"published_at": VERIFIED_AT + timedelta(seconds=1)},
    {"retrieved_at": VERIFIED_AT + timedelta(seconds=1)},
    {"published_at": VERIFIED_AT, "retrieved_at": VERIFIED_AT - timedelta(seconds=1)},
])
def test_publication_and_retrieval_require_aware_ordered_clocks_no_later_than_parse_time(sources, family, changes):
    sources[family].parse.return_value = release(family).model_copy(update=changes)
    result = service.economic_releases_view(family)
    assert (result.availability, result.releases) == (runtime.Availability.UNAVAILABLE, [])


@pytest.mark.parametrize("family", FAMILIES)
def test_equal_publication_and_retrieval_at_the_verified_clock_are_available(sources, family):
    sources[family].parse.return_value = release(family, published_at=VERIFIED_AT, retrieved_at=VERIFIED_AT)
    result = service.economic_releases_view(family)
    assert (result.availability, sources[family].parse.call_args.kwargs["now"]) == (runtime.Availability.HEALTHY, VERIFIED_AT)


@pytest.mark.parametrize("family", FAMILIES)
def test_malformed_parser_survey_bounds_return_http_unavailable_instead_of_a_server_error(sources, family):
    sources[family].parse.return_value = release(family).model_copy(update={
        "reference_period_start": date(2026, 7, 1), "reference_period_end": date(2026, 7, 31)})
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        response = client.get(f"/api/calendar/economic/releases?family={family}")
    assert (response.status_code, response.json()["availability"], response.json()["releases"]) == (200, "unavailable", [])


def test_housing_and_durable_caches_keep_their_own_series(sources):
    housing = service.economic_releases_view("housing_starts")
    durable = service.economic_releases_view("durable_goods")
    assert (housing.releases[0].readings[0].value, durable.releases[0].readings[0].value,
            service.economic_releases_view("housing_starts")) == (1239000, 339250000000, housing)


@pytest.mark.parametrize("family", FAMILIES)
def test_demo_does_not_reuse_real_census_data_or_call_a_publisher(sources, monkeypatch, family):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    result = service.economic_releases_view(family)
    assert (result.is_synthetic, result.releases, sum(source.read.call_count for source in sources.values())) == (True, [], 0)


@pytest.mark.parametrize("family", FAMILIES)
def test_census_api_retains_full_units_and_reference_month_without_daily_boundaries(sources, family):
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        response = client.get(f"/api/calendar/economic/releases?family={family}")
    result = response.json()["releases"][0]
    assert (response.status_code, result["family"], result["reference_period_start"], result["reference_period_end"],
            result["readings"][0]["value"]) == (200, family, None, None, release(family).readings[0].value)
