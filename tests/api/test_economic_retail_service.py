"""Retail readings remain source-specific, bounded and offline in demo mode."""
from types import SimpleNamespace
from unittest.mock import Mock
import subprocess

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.routes.economic_releases import router
from api.services import economic_releases as service
from api.services import economic_retail_pdf as pdf, economic_retail_pdf_reader as reader
from tests.api.test_economic_retail_pdf import parsed


@pytest.fixture
def sources(monkeypatch):
    service._retail_live.clear()
    service._cpi_live.clear()
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    reads = SimpleNamespace(read=Mock(return_value=object()), parse=Mock(return_value=parsed()))
    monkeypatch.setattr(reader, "read_retail_pdf", reads.read)
    monkeypatch.setattr(pdf, "parse_retail_pdf", reads.parse)
    for module, method in [(service.sources, "read_bea"), (service.cpi, "read_cpi_feed"),
                           (service.employment, "read_employment_feed"), (service.claims, "read_claims_pdf")]:
        monkeypatch.setattr(module, method, lambda *args, **kwargs: pytest.fail("Retail must not query a different source"))
    yield reads
    service._retail_live.clear()
    service._cpi_live.clear()


def test_retail_fetches_only_its_official_pdf_and_keeps_source_reference_month_and_precision(sources):
    result = service.economic_releases_view("retail_sales")
    assert (result.family, result.availability, result.source_url, result.releases[0].reference_period_label,
            result.releases[0].readings[0].value, sources.read.call_count, sources.parse.call_args.args) == (
        "retail_sales", runtime.Availability.HEALTHY, reader.RETAIL_PDF_URL, "July 2026", 763602000000, 1, (sources.read.return_value,))


@pytest.mark.parametrize("stage", ["read", "parse"])
@pytest.mark.parametrize("error", [reader.RetailSourceUnavailable("Private source detail"), ValueError("Private source detail"),
    RuntimeError("Reader busy"), subprocess.TimeoutExpired("child", 18)])
def test_source_outages_or_conflicts_withhold_values_without_unverified_substitution_or_private_details(sources, stage, error):
    getattr(sources, stage).side_effect = error
    result = service.economic_releases_view("retail_sales")
    assert (result.availability, result.releases, result.source_url, result.is_synthetic,
            "Private source detail" in " ".join(result.notes)) == (
        runtime.Availability.UNAVAILABLE, [], reader.RETAIL_PDF_URL, False, False)


@pytest.mark.parametrize("changes", [{"family": "cpi"}, {"source_url": "https://www.census.gov/retail/sales.html"},
    {"publication_basis": "feed_entry", "vintage": "feed_snapshot"}, {"estimate_stage": "monthly_release"},
    {"reference_period_basis": "calendar_interval"}])
def test_service_requires_retail_pdf_identity_and_supported_reference_basis(sources, changes):
    sources.parse.return_value = parsed().model_copy(update=changes)
    result = service.economic_releases_view("retail_sales")
    assert (result.availability, result.releases) == (runtime.Availability.UNAVAILABLE, [])


def test_repeated_requests_share_one_verified_snapshot(sources):
    first = service.economic_releases_view("retail_sales")
    second = service.economic_releases_view("retail_sales")
    assert (first, sources.read.call_count, sources.parse.call_count) == (second, 1, 1)


def test_source_unavailability_remains_cached_as_unavailable_not_healthy(sources):
    sources.read.side_effect = reader.RetailSourceUnavailable()
    first = service.economic_releases_view("retail_sales")
    second = service.economic_releases_view("retail_sales")
    assert (first, second.availability, sources.read.call_count) == (second, runtime.Availability.UNAVAILABLE, 1)


def test_demo_never_reads_an_agency_or_reuses_a_live_snapshot(sources, monkeypatch):
    service.economic_releases_view("retail_sales")
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    result = service.economic_releases_view("retail_sales")
    assert (result.is_synthetic, result.releases, result.source_url, sources.read.call_count) == (True, [], None, 1)


def test_retail_and_cpi_cache_entries_remain_independent(sources, monkeypatch):
    from api.services import economic_cpi_pdf, economic_cpi_pdf_reader
    from tests.api.test_economic_cpi_service import source_release
    cpi_read = Mock(return_value=object())
    monkeypatch.setattr(economic_cpi_pdf_reader, "read_cpi_pdf", cpi_read)
    monkeypatch.setattr(economic_cpi_pdf, "parse_cpi_pdf", lambda *args, **kwargs: source_release())
    retail = service.economic_releases_view("retail_sales")
    cpi = service.economic_releases_view("cpi")
    again = service.economic_releases_view("retail_sales")
    assert (retail, again.family, cpi.family, sources.read.call_count, cpi_read.call_count) == (again, "retail_sales", "cpi", 1, 1)


def test_api_keeps_dollar_unit_uncertainty_unrevised_null_and_exact_publication(sources):
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        response = client.get("/api/calendar/economic/releases?family=retail_sales")
    release = response.json()["releases"][0]
    assert (response.status_code, release["published_at"], release["reference_period_start"],
            release["readings"][0]["unit"], release["readings"][0]["change_basis"],
            release["readings"][1]["prior_period_unrevised"], "±0.4" in release["readings"][1]["reason"]) == (
        200, "2026-08-14T12:30:00Z", None, "USD", "monthly_total", None, True)
