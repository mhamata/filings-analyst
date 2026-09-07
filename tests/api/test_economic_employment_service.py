"""Employment source routing never substitutes a feed for conflicting PDF evidence."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.economic_release_schemas import EconomicReading, EconomicRelease
from api.routes.economic_releases import router
from api.services import economic_releases as service

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
PDF_URL = "https://www.bls.gov/news.release/pdf/empsit.pdf"
FEED_URL = "https://www.bls.gov/feed/empsit.rss"


def source_release(*, feed=False):
    return EconomicRelease(id="employment-feed" if feed else "employment-pdf", family="employment",
        title="Employment Situation", published_at=datetime(2026, 9, 4, 12, 30, tzinfo=timezone.utc),
        publication_basis="feed_entry" if feed else "official_release",
        reference_period_label="August (year not stated)" if feed else "August 2026",
        reference_period_basis="reference_month", reference_period_start=None, reference_period_end=None,
        estimate_stage="monthly_release", vintage="feed_snapshot" if feed else "release_snapshot",
        vintage_note="A source snapshot, not a revised time series.", is_latest_release=True,
        source_url=FEED_URL if feed else PDF_URL,
        release_url="https://www.bls.gov/news.release/archives/empsit_09042026.htm" if feed else None,
        retrieved_at=NOW, source_updated_at=None, notes=[], readings=[
            EconomicReading(id="nonfarm_payroll_change", label="Monthly payroll change", value=162000,
                unit="jobs", change_basis="mom", seasonal_adjustment="unspecified" if feed else "seasonally_adjusted",
                source_excerpt="Total nonfarm payroll employment increased by 162,000 in August."),
            EconomicReading(id="unemployment_rate", label="Unemployment rate", value=4.1,
                unit="percent", change_basis="monthly_level", seasonal_adjustment="unspecified" if feed else "seasonally_adjusted",
                source_excerpt="The unemployment rate was 4.1 percent."),
        ])


@pytest.fixture
def sources(monkeypatch):
    from api.services import economic_employment_pdf as pdf, economic_employment_pdf_reader as reader

    service._employment_live.clear()
    service._cpi_live.clear()
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.LIVE))
    pdf_document, feed_document = object(), object()
    reads = SimpleNamespace(reader=reader, pdf_read=Mock(return_value=pdf_document),
        pdf_parse=Mock(return_value=source_release()), feed_read=Mock(return_value=feed_document),
        feed_parse=Mock(return_value=source_release(feed=True)), pdf_document=pdf_document, feed_document=feed_document)
    monkeypatch.setattr(reader, "read_employment_pdf", reads.pdf_read)
    monkeypatch.setattr(pdf, "parse_employment_pdf", reads.pdf_parse)
    monkeypatch.setattr(service.employment, "read_employment_feed", reads.feed_read)
    monkeypatch.setattr(service.employment, "parse_employment_feed", reads.feed_parse)
    monkeypatch.setattr(service.sources, "read_bea", lambda *_args, **_kwargs: pytest.fail("Employment must not read BEA."))
    monkeypatch.setattr(service.cpi, "read_cpi_feed", lambda: pytest.fail("Employment must not read CPI."))
    monkeypatch.setattr(service.claims, "read_claims_pdf", lambda: pytest.fail("Employment must not read DOL claims."))
    yield reads
    service._employment_live.clear()
    service._cpi_live.clear()


def test_valid_official_pdf_is_primary_and_never_reads_the_feed(sources):
    result = service.economic_releases_view("employment")
    assert (result.availability, result.source_url, result.releases[0].publication_basis,
            result.releases[0].vintage, sources.feed_read.call_count, sources.pdf_parse.call_args.args) == (
        runtime.Availability.HEALTHY, PDF_URL, "official_release", "release_snapshot", 0, (sources.pdf_document,))


def test_only_explicit_pdf_retrieval_unavailability_permits_the_narrower_feed(sources):
    sources.pdf_read.side_effect = sources.reader.EmploymentSourceUnavailable("HTTP unavailable")
    result = service.economic_releases_view("employment")
    assert (result.availability, result.source_url, result.releases[0].publication_basis,
            result.releases[0].vintage, sources.pdf_parse.call_count, sources.feed_parse.call_args.args) == (
        runtime.Availability.DEGRADED, FEED_URL, "feed_entry", "feed_snapshot", 0, (sources.feed_document,))


def test_feed_fallback_discloses_its_transport_failure_and_narrower_precision(sources):
    sources.pdf_read.side_effect = sources.reader.EmploymentSourceUnavailable("HTTP unavailable")
    result = service.economic_releases_view("employment")
    assert ("could not be retrieved" in result.message, "not a verified release time" in result.message,
            "Missing measured years" in result.coverage_note, "seasonal-adjustment" in result.coverage_note,
            result.releases[0].reference_period_label, result.releases[0].reference_period_start) == (
        True, True, True, True, "August (year not stated)", None)


@pytest.mark.parametrize("error", [ValueError("Fetched content is malformed"), RuntimeError("Decoder exceeded its source limits")])
def test_nontransport_reader_failures_are_unavailable_without_feed_substitution(sources, error):
    sources.pdf_read.side_effect = error
    result = service.economic_releases_view("employment")
    assert (result.availability, result.source_url, result.releases, sources.feed_read.call_count) == (
        runtime.Availability.UNAVAILABLE, PDF_URL, [], 0)


@pytest.mark.parametrize("error", [ValueError("Conflicting payroll totals"), TypeError("Malformed source shape")])
def test_fetched_pdf_parse_failures_never_fall_back_to_another_version(sources, error):
    sources.pdf_parse.side_effect = error
    result = service.economic_releases_view("employment")
    assert (result.availability, result.releases, sources.feed_read.call_count,
            "malformed or conflicting PDF" in " ".join(result.notes)) == (runtime.Availability.UNAVAILABLE, [], 0, True)


def test_even_a_transport_named_exception_from_the_parser_cannot_enable_fallback(sources):
    sources.pdf_parse.side_effect = sources.reader.EmploymentSourceUnavailable("A parser is not a transport")
    result = service.economic_releases_view("employment")
    assert (result.availability, sources.feed_read.call_count) == (runtime.Availability.UNAVAILABLE, 0)


@pytest.mark.parametrize("changes", [
    {"family": "cpi"}, {"source_url": FEED_URL}, {"publication_basis": "feed_entry", "vintage": "feed_snapshot"},
])
def test_a_pdf_parser_result_must_retain_its_employment_source_identity(sources, changes):
    sources.pdf_parse.return_value = source_release().model_copy(update=changes)
    result = service.economic_releases_view("employment")
    assert (result.availability, result.releases, sources.feed_read.call_count) == (runtime.Availability.UNAVAILABLE, [], 0)


@pytest.mark.parametrize("failed_stage", ["feed_read", "feed_parse"])
def test_failed_feed_fallback_is_unavailable_without_synthetic_or_old_values(sources, failed_stage):
    sources.pdf_read.side_effect = sources.reader.EmploymentSourceUnavailable("HTTP unavailable")
    getattr(sources, failed_stage).side_effect = ValueError("Private source detail")
    result = service.economic_releases_view("employment")
    assert (result.availability, result.is_synthetic, result.releases,
            "Private source detail" in " ".join(result.notes)) == (runtime.Availability.UNAVAILABLE, False, [], False)


def test_fallback_cannot_relabel_an_official_pdf_as_a_feed_snapshot(sources):
    sources.pdf_read.side_effect = sources.reader.EmploymentSourceUnavailable("HTTP unavailable")
    sources.feed_parse.return_value = source_release()
    result = service.economic_releases_view("employment")
    assert (result.availability, result.releases) == (runtime.Availability.UNAVAILABLE, [])


def test_repeated_employment_requests_share_one_bounded_source_result(sources):
    first = service.economic_releases_view("employment")
    second = service.economic_releases_view("employment")
    assert (first, sources.pdf_read.call_count, sources.pdf_parse.call_count) == (second, 1, 1)


def test_employment_cache_does_not_reuse_or_replace_the_cpi_family(sources, monkeypatch):
    from api.services import economic_cpi_pdf_reader as cpi_reader
    from tests.api.test_economic_cpi import parse
    def unavailable():
        raise cpi_reader.CpiSourceUnavailable("Offline family-isolation test")
    monkeypatch.setattr(cpi_reader, "read_cpi_pdf", unavailable)
    cpi_release = parse()
    monkeypatch.setattr(service.cpi, "read_cpi_feed", lambda: object())
    monkeypatch.setattr(service.cpi, "parse_cpi_feed", lambda *_args, **_kwargs: cpi_release)
    employment = service.economic_releases_view("employment")
    cpi = service.economic_releases_view("cpi")
    again = service.economic_releases_view("employment")
    assert (employment.family, cpi.family, again.releases[0].id, sources.pdf_read.call_count) == (
        "employment", "cpi", "employment-pdf", 1)


def test_effective_demo_never_reads_employment_pdf_or_feed(sources, monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: SimpleNamespace(effective_mode=runtime.AppMode.DEMO))
    result = service.economic_releases_view("employment")
    assert (result.is_synthetic, result.releases, sources.pdf_read.call_count, sources.feed_read.call_count) == (True, [], 0, 0)


def test_employment_api_serializes_jobs_rates_reference_month_and_primary_source(sources):
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        response = client.get("/api/calendar/economic/releases?family=employment")
    body = response.json(); release = body["releases"][0]
    assert (response.status_code, body["family"], body["availability"], release["reference_period_basis"],
            release["reference_period_start"], [(reading["unit"], reading["change_basis"]) for reading in release["readings"]]) == (
        200, "employment", "healthy", "reference_month", None, [("jobs", "mom"), ("percent", "monthly_level")])
