"""Source retention acceptance with temporary storage and no source transport.

Michigan uses the complete retained HTML fixture. FOMC files are official
statement extracts, not full publications; feed bodies are source-shaped test
fixtures. Existing PDF text fixtures exercise missing-original and failure
behavior. Separate locally generated PDFs establish synthetic byte continuity;
they are explicitly labelled and never claimed to be publisher originals.
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib import import_module
from io import BytesIO
from pathlib import Path
import sqlite3
import subprocess
import unicodedata

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest
import requests

from api.economic_release_schemas import EconomicRelease
from api.runtime import Availability
from api.routes import economic_releases as routes
from api.services import economic_census as census
from api.services import economic_cpi as cpi
from api.services import economic_employment as employment
from api.services import economic_fomc as fomc
from api.services import economic_michigan as michigan
from api.services import economic_ppi as ppi
from api.services import economic_releases as releases
from api.services import economic_release_sources as bea
from api.services import economic_source_retention as retention
from api.services.economic_source_archive import (
    EconomicSourceArchive, EconomicSourceArchiveFull,
    EconomicSourceArchiveUnavailable,
)
from tests.api import test_economic_cpi as cpi_fixture
from tests.api import test_economic_employment as employment_fixture
from tests.api import test_economic_releases_api as bea_fixture

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NOW = datetime(2026, 9, 8, 12, tzinfo=timezone.utc)
RETRIEVED = datetime(2026, 9, 7, 20, tzinfo=timezone.utc)
UPDATED = "Mon, 07 Sep 2026 13:58:02 GMT"
LATEST = fomc.ORIGIN + "/newsevents/pressreleases/monetary20260729a.htm"
PRIOR = fomc.ORIGIN + "/newsevents/pressreleases/monetary20260617a.htm"
PDF_FAMILIES = ("employment", "cpi", "jobless_claims", "retail_sales", "ppi", "housing_starts", "durable_goods")
CACHED_READS = (releases._employment_live, releases._cpi_live, releases._claims_live,
                releases._retail_live, releases._release, michigan.michigan_releases,
                fomc.fomc_releases, ppi.ppi_releases, census.census_releases)


def forbidden_transport(*args, **kwargs):
    pytest.fail("Retention must not contact a publisher, provider or subprocess reader")


@pytest.fixture(autouse=True)
def isolated_archive(tmp_path, monkeypatch):
    archive = EconomicSourceArchive(tmp_path / "originals.sqlite3")
    monkeypatch.setattr(retention, "economic_source_archive", lambda: archive)
    monkeypatch.setattr(routes, "economic_source_archive", lambda: archive)
    monkeypatch.setattr(requests, "get", forbidden_transport)
    monkeypatch.setattr(requests.sessions.Session, "request", forbidden_transport)
    monkeypatch.setattr(subprocess, "run", forbidden_transport)
    for cached in CACHED_READS:
        cached.clear()
    yield archive
    for cached in CACHED_READS:
        cached.clear()


@pytest.fixture
def source_client():
    # In-process ASGI calls only: no listening server or HTTP transport.
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        yield client


def financial_snapshot(release):
    return release.model_dump(mode="json", exclude={"original_sources"})


def michigan_document(body=None, **changes):
    body = body if body is not None else (FIXTURES / "economic_michigan/august_2026_final.html").read_bytes()
    return replace(michigan.MichiganDocument(body.decode("utf-8"), sha256(body).hexdigest(),
        RETRIEVED, UPDATED, body, "text/html; charset=UTF-8"), **changes)


def retain_michigan(document=None):
    document = document or michigan_document()
    release = michigan.parse_michigan_page(document, now=NOW)
    return retention.retain_original_sources(release, document, media_type="html", parser_id="economic-michigan-sentiment-html-v1")


def fomc_documents():
    documents = {}
    for index, (name, url) in enumerate((("calendar", fomc.CALENDAR_URL), ("latest", LATEST), ("prior", PRIOR))):
        body = (FIXTURES / f"fomc_{name}.html").read_bytes()
        # These are retained fixture extracts, not full publisher HTML files.
        documents[url] = fomc.FomcDocument(url, body.decode("utf-8-sig"),
            RETRIEVED - timedelta(minutes=index), sha256(body).hexdigest(),
            f"Fixture extract clock {index}", body, "text/html; charset=UTF-8")
    return documents


def fomc_response(monkeypatch, documents=None):
    documents = documents or fomc_documents()
    monkeypatch.setattr(fomc, "read_fomc", lambda url: documents[url])
    return fomc.fomc_releases()


def feed_document(fixture):
    # BOM and replacement decoding must not be mistaken for identical bytes.
    body = b"\xef\xbb\xbf" + fixture.feed().replace("</feed>", "<!--marker--></feed>").encode().replace(b"marker", b"marker\xff")
    return bea.ReleaseDocument(body.decode("utf-8-sig", errors="replace"), RETRIEVED, UPDATED,
                               body, "application/atom+xml; charset=UTF-8")


def synthetic_pdf_document(document):
    """Create and re-extract a labelled synthetic PDF, never a publisher original."""
    writer = PdfWriter()
    writer.add_metadata({"/Title": "Synthetic retention regression from source-shaped text fixtures"})
    for text in document.pages:
        lines = text.splitlines()
        height = max(792, (len(lines) + 4) * 12)
        page = writer.add_blank_page(width=1000, height=height)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        operations = [f"BT /F1 10 Tf 20 {height - 20} Td\n".encode()]
        for line in lines:
            # The generated test font expands ligatures and spells primes as
            # apostrophes. Financial
            # comparisons below use this generated file's own extracted input.
            font_text = unicodedata.normalize("NFKC", line).replace("′", "'")
            literal = font_text.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
            operations.append(b"(" + literal + b") Tj 0 -12 Td\n")
        stream = DecodedStreamObject()
        stream.set_data(b"".join(operations) + b"ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    body = output.getvalue()
    pages = tuple(page.extract_text() for page in PdfReader(BytesIO(body), strict=True).pages)
    return replace(document, pages=pages, sha256=sha256(body).hexdigest(), source_bytes=body, source_content_type="application/pdf")


def install_pdf_fixture(monkeypatch, family, *, failure_sentinel=False, synthetic=False):
    short = {"jobless_claims": "claims", "retail_sales": "retail", "housing_starts": "housing", "durable_goods": "durable"}.get(family, family)
    fixture = import_module(f"tests.api.test_economic_{short}" + ("" if short == "claims" else "_pdf"))
    document = fixture.document()
    if synthetic:
        document = synthetic_pdf_document(document)
    if failure_sentinel:
        # Only test the failure before archive admission. This sentinel is not
        # a PDF and is never retained; the fixture pages remain parser inputs.
        document = replace(document, source_bytes=b"Failure-only sentinel; never an original PDF.")
    reader = (import_module("api.services.economic_claims") if short == "claims" else ppi if short == "ppi"
              else import_module(f"api.services.economic_{short}_pdf_reader"))
    monkeypatch.setattr(reader, f"read_{short}_pdf", lambda: document)
    parser = import_module("api.services.economic_claims" if short == "claims" else f"api.services.economic_{short}_pdf")
    parsed = getattr(parser, "parse_claims" if short == "claims" else f"parse_{short}_pdf")(document, now=NOW)
    if family in ("housing_starts", "durable_goods"):
        read = lambda: census.census_releases(family)
    elif family == "ppi":
        read = ppi.ppi_releases
    else:
        read = getattr(releases, f"_{short}_live")
    monkeypatch.setattr(cpi, "read_cpi_feed", forbidden_transport)
    monkeypatch.setattr(employment, "read_employment_feed", forbidden_transport)
    return read, parsed


def test_actual_michigan_page_retains_exact_original_and_all_financial_fields(isolated_archive, monkeypatch):
    document = michigan_document()
    parsed = michigan.parse_michigan_page(document, now=NOW)
    monkeypatch.setattr(michigan, "read_michigan_page", lambda: document)
    response = michigan.michigan_releases()
    retained = response.releases[0]
    capture = retained.original_sources.captures[0]
    expected_bindings = tuple(sorted(f"readings.{reading.id}{suffix}" for reading in parsed.readings
                                    for suffix in ("", ".prior_period", ".prior_year")))
    assert (response.availability, financial_snapshot(retained), retained.original_sources.status,
            capture.bindings, capture.release_id, capture.family, capture.source_url,
            capture.body_sha256, capture.retrieved_at, isolated_archive.read(capture.capture_id).source_bytes) == (
        Availability.HEALTHY, financial_snapshot(parsed), "retained", expected_bindings, parsed.id,
        "michigan_sentiment", michigan.MICHIGAN_URL, sha256(document.source_bytes).hexdigest(), RETRIEVED, document.source_bytes)


def test_original_retention_does_not_invent_michigan_publication_or_comparison_clocks():
    retained = retain_michigan()
    assert (retained.published_at, retained.published_date, retained.publication_precision,
            retained.readings[0].prior_period.published_at, retained.readings[0].prior_year.published_at) == (
        None, None, "unknown", None, None)


@pytest.mark.parametrize("family", PDF_FAMILIES)
def test_existing_pdf_text_fixtures_keep_readings_without_claiming_missing_original_bytes(family, isolated_archive, monkeypatch):
    read, parsed = install_pdf_fixture(monkeypatch, family)
    response = read()
    retained = response.releases[0]
    assert (response.availability, financial_snapshot(retained), retained.original_sources.status,
            retained.original_sources.captures, bool(retained.original_sources.reason), isolated_archive.path.exists()) == (
        Availability.HEALTHY, financial_snapshot(parsed), "unavailable", (), True, False)


@pytest.mark.parametrize("family", PDF_FAMILIES)
@pytest.mark.parametrize("error_type", [EconomicSourceArchiveFull, EconomicSourceArchiveUnavailable])
def test_pdf_archive_failure_keeps_verified_readings_and_never_selects_a_feed(family, error_type, monkeypatch):
    read, parsed = install_pdf_fixture(monkeypatch, family, failure_sentinel=True)
    attempts = []
    def unavailable():
        attempts.append(True)
        raise error_type("Isolated failure before original admission")
    monkeypatch.setattr(retention, "economic_source_archive", unavailable)
    response = read()
    assert (response.availability, financial_snapshot(response.releases[0]),
            response.releases[0].original_sources.status, attempts) == (
        Availability.HEALTHY, financial_snapshot(parsed), "unavailable", [True])


# PPI's mandatory literal double-prime footnote cannot round-trip through this
# basic synthetic font. Its original-file acceptance belongs to the independent
# retained-PDF replay; its legacy and archive-failure paths are covered above.
@pytest.mark.parametrize("family", [family for family in PDF_FAMILIES if family != "ppi"])
def test_synthetic_pdf_input_is_retained_exactly_with_its_reextracted_pages_and_optional_hash(family, isolated_archive, monkeypatch):
    read, parsed = install_pdf_fixture(monkeypatch, family, synthetic=True)
    response = read()
    retained = response.releases[0]
    capture = retained.original_sources.captures[0]
    stored = isolated_archive.read(capture.capture_id)
    reconstructed = PdfReader(BytesIO(stored.source_bytes), strict=True)
    assert (response.availability, financial_snapshot(retained), retained.original_sources.status,
            capture.body_sha256, capture.parsed_source_sha256, capture.media_type,
            stored.view.kind, stored.view.pages, reconstructed.metadata.title) == (
        Availability.HEALTHY, financial_snapshot(parsed), "retained", sha256(stored.source_bytes).hexdigest(),
        parsed.source_sha256, "pdf", "pdf_pages", tuple(page.extract_text() for page in reconstructed.pages),
        "Synthetic retention regression from source-shaped text fixtures")


def test_real_archive_quota_failure_keeps_michigan_readings(monkeypatch, tmp_path):
    document = michigan_document()
    monkeypatch.setattr(retention, "economic_source_archive", lambda: EconomicSourceArchive(tmp_path / "full.sqlite3", max_captures=0))
    monkeypatch.setattr(michigan, "read_michigan_page", lambda: document)
    result = michigan.michigan_releases()
    assert (result.availability, financial_snapshot(result.releases[0]), result.releases[0].original_sources.status) == (
        Availability.HEALTHY, financial_snapshot(michigan.parse_michigan_page(document, now=NOW)), "unavailable")


@pytest.mark.parametrize("family,fixture", [("cpi", cpi_fixture), ("employment", employment_fixture)])
def test_bom_feed_retains_only_exact_feed_bytes_without_claiming_its_linked_full_release(family, fixture, isolated_archive, monkeypatch):
    module = cpi if family == "cpi" else employment
    document = feed_document(fixture)
    monkeypatch.setattr(module, f"read_{family}_feed", lambda: document)
    parsed = getattr(module, f"parse_{family}_feed")(document, now=NOW)
    response = getattr(releases, f"_{family}_feed_fallback")()
    retained = response.releases[0]
    capture = retained.original_sources.captures[0]
    stored = isolated_archive.read(capture.capture_id)
    assert (response.availability, financial_snapshot(retained), retained.original_sources.status,
            capture.media_type, capture.body_sha256, capture.parsed_source_sha256, stored.source_bytes,
            stored.view.pages, [requirement.source_url for requirement in retained.original_sources.required],
            capture.source_url != retained.release_url) == (
        Availability.DEGRADED, financial_snapshot(parsed), "retained", "feed", sha256(document.source_bytes).hexdigest(),
        parsed.source_sha256, document.source_bytes, (document.content,), [retained.source_url], True)
    assert capture.body_sha256 != sha256(document.content.encode()).hexdigest()


@pytest.mark.parametrize("family,fixture", [("cpi", cpi_fixture), ("employment", employment_fixture)])
def test_feed_archive_quota_does_not_discard_narrower_verified_feed_readings(family, fixture, monkeypatch, tmp_path):
    module = cpi if family == "cpi" else employment
    document = feed_document(fixture)
    monkeypatch.setattr(module, f"read_{family}_feed", lambda: document)
    monkeypatch.setattr(retention, "economic_source_archive", lambda: EconomicSourceArchive(tmp_path / "full.sqlite3", max_payload_bytes=0))
    response = getattr(releases, f"_{family}_feed_fallback")()
    assert (response.availability, financial_snapshot(response.releases[0]), response.releases[0].original_sources.status) == (
        Availability.DEGRADED, financial_snapshot(getattr(module, f"parse_{family}_feed")(document, now=NOW)), "unavailable")


@pytest.mark.parametrize("family", ["gdp", "personal_income"])
def test_bea_release_service_retains_complete_supplied_html_without_changing_periods_or_estimates(family, isolated_archive, monkeypatch):
    fixture = bea_fixture.gdp() if family == "gdp" else bea_fixture.personal()
    body = b"\xef\xbb\xbf" + fixture.content.encode()
    document = replace(fixture, source_bytes=body, source_content_type="text/html")
    url = bea_fixture.GDP_URL if family == "gdp" else bea_fixture.PCE_URL
    parsed = bea.parse_release(document, url, family, latest=False, now=NOW)
    monkeypatch.setattr(bea, "read_bea", lambda selected: document if selected == url else forbidden_transport())
    retained, error = releases._release(url, family, parsed.title)
    capture = retained.original_sources.captures[0]
    assert (error, financial_snapshot(retained), retained.original_sources.status, isolated_archive.read(capture.capture_id).source_bytes) == (
        None, financial_snapshot(parsed), "retained", body)


def test_fomc_comparison_capture_belongs_to_current_release_but_keeps_prior_input_identity(isolated_archive, monkeypatch):
    documents = fomc_documents()
    response = fomc_response(monkeypatch, documents)
    latest, prior = response.releases
    primary, comparison = latest.original_sources.captures
    own_prior = prior.original_sources.captures[0]
    assert (response.availability, latest.original_sources.status, prior.original_sources.status,
            primary.role, comparison.role, comparison.release_id, comparison.family,
            comparison.source_url, comparison.retrieved_at, comparison.source_updated_at,
            comparison.parsed_source_sha256, comparison.bindings,
            isolated_archive.read(primary.capture_id).source_bytes,
            isolated_archive.read(comparison.capture_id).source_bytes,
            own_prior.release_id, own_prior.body_sha256 == comparison.body_sha256,
            own_prior.capture_id != comparison.capture_id) == (
        Availability.HEALTHY, "retained", "retained", "primary", "comparison", latest.id, "fomc", PRIOR,
        documents[PRIOR].retrieved_at, documents[PRIOR].source_updated_at, prior.source_sha256,
        ("readings.federal_funds_target_range.prior_period",), documents[LATEST].source_bytes,
        documents[PRIOR].source_bytes, prior.id, True, True)
    with sqlite3.connect(isolated_archive.path) as connection:
        assert tuple(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                     for table in ("bodies", "captures")) == (2, 3)


def test_fomc_missing_prior_bytes_keeps_comparison_reading_but_discloses_partial_originals(monkeypatch):
    documents = fomc_documents()
    documents[PRIOR] = replace(documents[PRIOR], source_bytes=None)
    result = fomc_response(monkeypatch, documents)
    latest, prior = result.releases
    assert (result.availability, latest.readings[0].prior_period.value,
            latest.original_sources.status, len(latest.original_sources.required),
            [capture.role for capture in latest.original_sources.captures], prior.original_sources.status) == (
        Availability.HEALTHY, 3.5, "partial", 2, ["primary"], "unavailable")


def test_fomc_unverified_prior_does_not_fabricate_a_required_comparison(monkeypatch):
    documents = fomc_documents()
    del documents[PRIOR]
    result = fomc_response(monkeypatch, documents)
    latest = result.releases[0]
    assert (result.availability, latest.readings[0].prior_period, latest.original_sources.status,
            [(value.role, value.source_url) for value in latest.original_sources.required]) == (
        Availability.DEGRADED, None, "retained", [("primary", LATEST)])


def test_fomc_archive_failure_preserves_both_decisions_and_separately_sourced_comparison(monkeypatch, tmp_path):
    documents = fomc_documents()
    expected = fomc_response(monkeypatch, documents)
    fomc.fomc_releases.clear()
    monkeypatch.setattr(retention, "economic_source_archive", lambda: EconomicSourceArchive(tmp_path / "full.sqlite3", max_captures=0))
    result = fomc_response(monkeypatch, documents)
    assert (result.availability, [financial_snapshot(value) for value in result.releases],
            [value.original_sources.status for value in result.releases]) == (
        Availability.HEALTHY, [financial_snapshot(value) for value in expected.releases], ["unavailable", "unavailable"])


@pytest.mark.parametrize("change", ["text", "bytes", "clock", "updated", "fingerprint"])
def test_mismatched_original_input_is_unavailable_and_cannot_change_verified_readings(change, isolated_archive):
    document = michigan_document()
    parsed = michigan.parse_michigan_page(document, now=NOW)
    alterations = {"text": {"text": document.text + "Unparsed text"},
        "bytes": {"source_bytes": document.source_bytes + b"changed"},
        "clock": {"retrieved_at": document.retrieved_at + timedelta(seconds=1)},
        "updated": {"source_updated_at": "different source update"}, "fingerprint": {"sha256": "0" * 64}}
    retained = retention.retain_original_sources(parsed, replace(document, **alterations[change]), media_type="html", parser_id="mismatch-probe-v1")
    assert (financial_snapshot(retained), retained.original_sources.status, retained.original_sources.captures,
            isolated_archive.path.exists()) == (financial_snapshot(parsed), "unavailable", (), False)


@pytest.mark.parametrize("media_type", ["feed", "html"])
def test_text_without_a_reader_hash_must_still_match_the_retained_bytes(media_type, isolated_archive):
    if media_type == "feed":
        document = feed_document(cpi_fixture)
        parsed = cpi.parse_cpi_feed(document, now=NOW)
    else:
        fixture = bea_fixture.gdp()
        document = replace(fixture, source_bytes=fixture.content.encode(), source_content_type="text/html")
        parsed = bea.parse_release(document, bea_fixture.GDP_URL, "gdp", latest=False, now=NOW)
    retained = retention.retain_original_sources(parsed, replace(document, content=document.content + "Changed text"),
        media_type=media_type, parser_id="mismatched-decoding-probe-v1")
    assert (financial_snapshot(retained), retained.original_sources.status, isolated_archive.path.exists()) == (
        financial_snapshot(parsed), "unavailable", False)


@pytest.mark.parametrize("change", ["release_id", "family", "retrieved_at", "source_updated_at", "parsed_source_sha256"])
def test_valid_manifest_cannot_be_reassigned_to_another_release_or_primary_provenance(change, isolated_archive):
    document = michigan_document()
    retained = retain_michigan(document)
    capture = retained.original_sources.captures[0]
    arguments = capture.model_dump(exclude={"schema_version", "capture_id", "body_sha256", "byte_length", "view_sha256"})
    arguments.update(source_bytes=document.source_bytes, view=isolated_archive.read(capture.capture_id).view)
    arguments[change] = {"release_id": "another-release", "family": "ppi", "retrieved_at": RETRIEVED + timedelta(seconds=1),
        "source_updated_at": "Different source clock", "parsed_source_sha256": "0" * 64}[change]
    wrong = isolated_archive.capture(**arguments)
    payload = retained.model_dump()
    payload["original_sources"]["captures"] = [wrong.model_dump()]
    with pytest.raises(ValidationError, match="release ownership|parsed release's provenance"):
        EconomicRelease.model_validate(payload)


def test_current_primary_cannot_hide_a_required_prior_statement_dependency(monkeypatch):
    latest = fomc_response(monkeypatch).releases[0]
    payload = latest.model_dump()
    payload["original_sources"]["required"] = payload["original_sources"]["required"][:1]
    payload["original_sources"]["captures"] = payload["original_sources"]["captures"][:1]
    with pytest.raises(ValidationError, match="omit comparisons"):
        EconomicRelease.model_validate(payload)


def test_same_mutable_url_keeps_two_exact_body_vintages_after_archive_reopen(isolated_archive):
    original = michigan_document()
    first = retain_michigan(original).original_sources.captures[0]
    # A synthetic later comment changes the bytes while leaving printed values
    # alone. It models URL mutation, not another historical Michigan release.
    later = michigan_document(original.source_bytes + b"\n<!-- synthetic later transport vintage -->", retrieved_at=RETRIEVED + timedelta(minutes=1))
    second = retain_michigan(later).original_sources.captures[0]
    reopened = EconomicSourceArchive(isolated_archive.path)
    assert (first.source_url == second.source_url, first.capture_id != second.capture_id,
            reopened.read(first.capture_id).source_bytes, reopened.read(second.capture_id).source_bytes) == (
        True, True, original.source_bytes, later.source_bytes)


def test_source_endpoint_returns_bound_metadata_and_inert_view_while_download_preserves_exact_markup(source_client):
    # Synthetic unsafe markup tests rendering boundaries; the original fixture
    # stays untouched. BEA accepts ordinary page scripts; Michigan deliberately
    # rejects any such markup before retention, so it is not used for this probe.
    fixture = bea_fixture.gdp()
    body = fixture.content.encode() + b'<script>RUN_UNTRUSTED()</script><style>HIDDEN_STYLE</style><template>HIDDEN_TEMPLATE</template>'
    document = replace(fixture, content=body.decode(), source_bytes=body, source_content_type="text/html")
    parsed = bea.parse_release(document, bea_fixture.GDP_URL, "gdp", latest=False, now=NOW)
    retained = retention.retain_original_sources(parsed, document, media_type="html", parser_id="synthetic-html-view-probe-v1")
    capture = retained.original_sources.captures[0]
    response = source_client.get(f"/api/calendar/economic/sources/{capture.capture_id}")
    view = response.json()["view"]
    original = source_client.get(f"/api/calendar/economic/sources/{capture.capture_id}/original")
    assert (response.status_code, response.json()["capture"], view["kind"],
            any(marker in "\n".join(view["pages"]) for marker in ("RUN_UNTRUSTED", "HIDDEN_STYLE", "HIDDEN_TEMPLATE")),
            "1.5" in "\n".join(view["pages"]), original.status_code, original.content,
            original.headers["content-type"], original.headers["content-disposition"],
            original.headers["content-security-policy"], original.headers["x-content-type-options"],
            original.headers["x-content-sha256"], original.headers["etag"], original.headers["cache-control"]) == (
        200, capture.model_dump(mode="json"), "text", False, True, 200, document.source_bytes,
        "application/octet-stream", f'attachment; filename="economic-source-{capture.capture_id}.html"',
        "default-src 'none'; sandbox", "nosniff", capture.body_sha256, f'"{capture.body_sha256}"', "private, no-store")


@pytest.mark.parametrize("suffix", ["", "/original"])
def test_missing_exact_identity_returns_not_found_without_creating_archive_or_fetching(source_client, isolated_archive, suffix):
    response = source_client.get(f"/api/calendar/economic/sources/{'0' * 64}{suffix}")
    assert (response.status_code, isolated_archive.path.exists()) == (404, False)


@pytest.mark.parametrize("identifier", ["not-a-capture", "A" * 64, "0" * 63])
def test_source_routes_accept_only_exact_lowercase_capture_ids(source_client, isolated_archive, identifier):
    response = source_client.get(f"/api/calendar/economic/sources/{identifier}")
    assert (response.status_code, isolated_archive.path.exists()) == (422, False)


@pytest.mark.parametrize("suffix", ["", "/original"])
def test_corrupted_original_returns_conflict_instead_of_metadata_or_replacement_bytes(source_client, isolated_archive, suffix):
    capture = retain_michigan().original_sources.captures[0]
    with sqlite3.connect(isolated_archive.path) as connection:
        connection.execute("UPDATE bodies SET content = ?, byte_length = ? WHERE sha256 = ?", (b"corrupt", 7, capture.body_sha256))
    response = source_client.get(f"/api/calendar/economic/sources/{capture.capture_id}{suffix}")
    assert (response.status_code, response.json()["detail"]) == (409, "This original source's integrity could not be confirmed.")


def test_archive_unavailability_returns_retryable_service_status_without_refetch(source_client, monkeypatch):
    def unavailable():
        raise EconomicSourceArchiveUnavailable("Isolated archive outage")
    monkeypatch.setattr(routes, "economic_source_archive", unavailable)
    response = source_client.get(f"/api/calendar/economic/sources/{'0' * 64}")
    assert (response.status_code, "Retry this exact source" in response.json()["detail"]) == (503, True)
