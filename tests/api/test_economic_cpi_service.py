"""CPI published readings use a verified PDF or a clearly degraded feed fallback."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
import subprocess

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.economic_release_schemas import EconomicComparison, EconomicReading, EconomicRelease
from api.routes.economic_releases import router
from api.services import economic_releases as service
from api.services import economic_cpi_pdf as pdf, economic_cpi_pdf_reader as reader
from api.services import economic_employment_pdf as employment_pdf, economic_employment_pdf_reader as employment_reader

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
PDF_URL = "https://www.bls.gov/news.release/pdf/cpi.pdf"
FEED_URL = "https://www.bls.gov/feed/cpi.rss"


def source_release(*, feed=False):
    readings = []
    for series, monthly, annual, prior_monthly, prior_annual in [
        ("all_items", 0.1, 3.4, 0.2, 3.5), ("core", 0.2, 2.5, 0.1, 2.4),
    ]:
        for basis, value, prior in [("mom", monthly, prior_monthly), ("yoy", annual, prior_annual)]:
            readings.append(EconomicReading(id=f"cpi_{series}_{basis}", label=f"CPI-U {series}", value=value,
                change_basis=basis, seasonal_adjustment="seasonally_adjusted" if basis == "mom" else "not_seasonally_adjusted",
                prior_period=None if feed else EconomicComparison(value=prior,
                    period_label="June 2026" if basis == "mom" else "12 months ending June 2026",
                    note="Prior reading printed in this same release."), source_excerpt="Source fixture reading."))
    return EconomicRelease(id="cpi-feed" if feed else "cpi-pdf", family="cpi", title="Consumer Price Index",
        published_at=datetime(2026, 8, 12, 11, 51, tzinfo=timezone.utc) if feed else datetime(2026, 8, 12, 12, 30, tzinfo=timezone.utc),
        publication_basis="feed_entry" if feed else "official_release",
        reference_period_label="July (year not stated)" if feed else "July 2026",
        reference_period_basis="reference_month", estimate_stage="monthly_release",
        vintage="feed_snapshot" if feed else "release_snapshot", vintage_note="One retrieved source snapshot.",
        is_latest_release=True, source_url=FEED_URL if feed else PDF_URL,
        release_url="https://www.bls.gov/news.release/archives/cpi_08122026.htm" if feed else None,
        retrieved_at=NOW, readings=readings)


@pytest.fixture
def sources(monkeypatch):
    service._cpi_live.clear()
    service._employment_live.clear()
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    pdf_document, feed_document = object(), object()
    reads = SimpleNamespace(pdf_read=Mock(return_value=pdf_document), pdf_parse=Mock(return_value=source_release()),
        feed_read=Mock(return_value=feed_document), feed_parse=Mock(return_value=source_release(feed=True)),
        pdf_document=pdf_document, feed_document=feed_document)
    monkeypatch.setattr(reader, "read_cpi_pdf", reads.pdf_read)
    monkeypatch.setattr(pdf, "parse_cpi_pdf", reads.pdf_parse)
    monkeypatch.setattr(service.cpi, "read_cpi_feed", reads.feed_read)
    monkeypatch.setattr(service.cpi, "parse_cpi_feed", reads.feed_parse)
    monkeypatch.setattr(service.sources, "read_bea", lambda *_args, **_kwargs: pytest.fail("CPI must not read BEA."))
    monkeypatch.setattr(service.claims, "read_claims_pdf", lambda: pytest.fail("CPI must not read DOL claims."))
    monkeypatch.setattr(service.employment, "read_employment_feed", lambda: pytest.fail("CPI must not read Employment feed."))
    monkeypatch.setattr(employment_reader, "read_employment_pdf", lambda: pytest.fail("CPI must not read Employment PDF."))
    yield reads
    service._cpi_live.clear()
    service._employment_live.clear()


def test_the_verified_official_cpi_pdf_is_primary_without_reading_other_families_or_feed(sources):
    result = service.economic_releases_view("cpi")
    assert (result.availability, result.source_url, result.releases[0].publication_basis,
            result.releases[0].vintage, sources.feed_read.call_count, sources.pdf_parse.call_args.args) == (
        runtime.Availability.HEALTHY, PDF_URL, "official_release", "release_snapshot", 0, (sources.pdf_document,))


def test_pdf_publication_reference_month_and_same_release_priors_survive_the_service(sources):
    release = service.economic_releases_view("cpi").releases[0]
    assert (release.published_at.isoformat(), release.reference_period_label, release.reference_period_basis,
            release.reference_period_start, release.reference_period_end,
            [(reading.value, reading.prior_period.value) for reading in release.readings]) == (
        "2026-08-12T12:30:00+00:00", "July 2026", "reference_month", None, None,
        [(0.1, 0.2), (3.4, 3.5), (0.2, 0.1), (2.5, 2.4)])


def test_only_reader_transport_unavailability_permits_the_degraded_feed(sources):
    sources.pdf_read.side_effect = reader.CpiSourceUnavailable("HTTP unavailable")
    result = service.economic_releases_view("cpi")
    assert (result.availability, result.source_url, result.releases[0].publication_basis,
            result.releases[0].vintage, sources.pdf_parse.call_count, sources.feed_parse.call_args.args) == (
        runtime.Availability.DEGRADED, FEED_URL, "feed_entry", "feed_snapshot", 0, (sources.feed_document,))


def test_feed_fallback_keeps_unknown_year_feed_clock_and_absent_priors_explicit(sources):
    sources.pdf_read.side_effect = reader.CpiSourceUnavailable("HTTP unavailable")
    result = service.economic_releases_view("cpi")
    assert ("could not be retrieved" in result.message, "not a verified release time" in result.message,
            "missing measured year remains unknown" in result.message, "Transport-outage fallback only" in result.coverage_note,
            result.releases[0].reference_period_label, [reading.prior_period for reading in result.releases[0].readings]) == (
        True, True, True, True, "July (year not stated)", [None] * 4)


@pytest.mark.parametrize("error", [ValueError("Fetched PDF invalid"), RuntimeError("Reader busy"),
    subprocess.TimeoutExpired("worker", 18), subprocess.CalledProcessError(1, "worker")])
def test_nontransport_pdf_reader_failures_never_trigger_feed_substitution(sources, error):
    sources.pdf_read.side_effect = error
    result = service.economic_releases_view("cpi")
    assert (result.availability, result.source_url, result.releases, sources.feed_read.call_count,
            sources.pdf_parse.call_count) == (runtime.Availability.UNAVAILABLE, PDF_URL, [], 0, 0)


@pytest.mark.parametrize("error", [ValueError("Conflicting index values"), TypeError("Malformed source"),
    reader.CpiSourceUnavailable("A parser exception is not a source transport failure")])
def test_any_fetched_pdf_parser_failure_withholds_readings_without_a_feed_fallback(sources, error):
    sources.pdf_parse.side_effect = error
    result = service.economic_releases_view("cpi")
    assert (result.availability, result.source_url, result.releases, sources.feed_read.call_count,
            "malformed or conflicting PDF" in " ".join(result.notes)) == (
        runtime.Availability.UNAVAILABLE, PDF_URL, [], 0, True)


@pytest.mark.parametrize("changes", [{"family": "employment"}, {"source_url": FEED_URL},
    {"source_url": "https://www.bls.gov/news.release/pdf/empsit.pdf"},
    {"publication_basis": "feed_entry", "vintage": "feed_snapshot"}])
def test_pdf_parser_output_must_retain_the_exact_cpi_source_and_snapshot_basis(sources, changes):
    sources.pdf_parse.return_value = source_release().model_copy(update=changes)
    result = service.economic_releases_view("cpi")
    assert (result.availability, result.releases, sources.feed_read.call_count) == (runtime.Availability.UNAVAILABLE, [], 0)


@pytest.mark.parametrize("failed_stage", ["feed_read", "feed_parse"])
def test_failed_fallback_is_unavailable_without_old_synthetic_or_private_values(sources, failed_stage):
    sources.pdf_read.side_effect = reader.CpiSourceUnavailable("PDF unavailable")
    getattr(sources, failed_stage).side_effect = ValueError("Private source detail")
    result = service.economic_releases_view("cpi")
    assert (result.availability, result.source_url, result.is_synthetic, result.releases,
            "Private source detail" in " ".join(result.notes)) == (
        runtime.Availability.UNAVAILABLE, FEED_URL, False, [], False)


@pytest.mark.parametrize("changes", [{"family": "employment"}, {"source_url": PDF_URL},
    {"publication_basis": "official_release", "vintage": "release_snapshot"}])
def test_fallback_must_retain_cpi_feed_identity_instead_of_a_different_source(sources, changes):
    sources.pdf_read.side_effect = reader.CpiSourceUnavailable("PDF unavailable")
    sources.feed_parse.return_value = source_release(feed=True).model_copy(update=changes)
    result = service.economic_releases_view("cpi")
    assert (result.availability, result.releases) == (runtime.Availability.UNAVAILABLE, [])


def test_repeated_cpi_requests_share_the_same_verified_source_result(sources):
    first = service.economic_releases_view("cpi")
    second = service.economic_releases_view("cpi")
    assert (first, sources.pdf_read.call_count, sources.pdf_parse.call_count, sources.feed_read.call_count) == (second, 1, 1, 0)


def test_pdf_outage_fallback_is_cached_without_reclassifying_it_as_healthy(sources):
    sources.pdf_read.side_effect = reader.CpiSourceUnavailable("PDF unavailable")
    first = service.economic_releases_view("cpi")
    second = service.economic_releases_view("cpi")
    assert (first, second.availability, sources.pdf_read.call_count, sources.feed_read.call_count) == (
        second, runtime.Availability.DEGRADED, 1, 1)


def test_cpi_and_employment_cache_results_cannot_replace_one_another(sources, monkeypatch):
    from tests.api.test_economic_employment_service import source_release as employment_release
    read_employment = Mock(return_value=object())
    monkeypatch.setattr(employment_reader, "read_employment_pdf", read_employment)
    monkeypatch.setattr(employment_pdf, "parse_employment_pdf", lambda *_args, **_kwargs: employment_release())
    cpi = service.economic_releases_view("cpi")
    employment = service.economic_releases_view("employment")
    again = service.economic_releases_view("cpi")
    assert (cpi.family, employment.family, again.releases[0].id, sources.pdf_read.call_count,
            read_employment.call_count) == ("cpi", "employment", "cpi-pdf", 1, 1)


def test_switching_to_demo_does_not_reuse_a_live_cached_release_or_fetch_any_source(sources, monkeypatch):
    service.economic_releases_view("cpi")
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    result = service.economic_releases_view("cpi")
    assert (result.is_synthetic, result.releases, result.availability, sources.pdf_read.call_count,
            sources.feed_read.call_count) == (True, [], runtime.Availability.UNAVAILABLE, 1, 0)


def test_cpi_api_serializes_primary_source_adjustment_bases_and_prior_comparisons(sources):
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        response = client.get("/api/calendar/economic/releases?family=cpi")
    body = response.json()
    release = body["releases"][0]
    assert (response.status_code, body["family"], body["availability"], body["source_url"],
            release["reference_period_basis"], release["reference_period_start"],
            [(reading["change_basis"], reading["seasonal_adjustment"], reading["prior_period"]["value"])
             for reading in release["readings"]]) == (
        200, "cpi", "healthy", PDF_URL, "reference_month", None,
        [("mom", "seasonally_adjusted", 0.2), ("yoy", "not_seasonally_adjusted", 3.5),
         ("mom", "seasonally_adjusted", 0.1), ("yoy", "not_seasonally_adjusted", 2.4)])
