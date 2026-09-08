"""Independent byte continuity acceptance; every source transport is local.

Generated PDFs establish worker fidelity only. Existing source-shaped fixtures
establish unchanged financial fields; text fixtures are never called originals.
"""
import base64
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import requests

from api.services import calendar_sources as schedules
from api.services import economic_claims as claims
from api.services import economic_cpi as cpi
from api.services import economic_employment as employment
from api.services import economic_fomc as fomc
from api.services import economic_michigan as michigan
from api.services import economic_pdf_reader as official
from api.services import economic_release_sources as bea
from tests.api import test_economic_cpi as cpi_fixture
from tests.api import test_economic_employment as jobs_fixture
from tests.api import test_economic_releases_api as bea_fixture

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SOURCES = ["employment", "cpi", "ppi", "retail_sales", "durable_goods", "housing_starts"]


@pytest.fixture(autouse=True)
def no_external_transport(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: pytest.fail("Unexpected source HTTP request"))
    schedules.fetch_schedule.clear()
    yield
    schedules.fetch_schedule.clear()


def generated_pdf(vintage):
    writer = PdfWriter()
    page = writer.add_blank_page(width=500, height=300)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 260 Td (Synthetic source: 3.0 percent. Prior value revised; inspect footnote.) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_metadata({"/Title": "Independent synthetic byte continuity", "/Subject": vintage})
    output = BytesIO(); writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize("source", [*SOURCES, "jobless_claims"])
def test_same_extracted_reading_does_not_collapse_distinct_complete_original_pdf_bytes(source):
    first, second = generated_pdf("Original hidden metadata"), generated_pdf("Later hidden metadata")
    reader = claims.read_claims_pdf if source == "jobless_claims" else lambda body: official.read_official_pdf(source, body)
    original, later = reader(first), reader(second)
    assert (original.source_bytes, later.source_bytes, original.sha256, later.sha256,
            original.pages == later.pages, "3.0 percent" in original.pages[0], original.source_content_type, later.source_content_type) == (
        first, second, sha256(first).hexdigest(), sha256(second).hexdigest(), True, True, None, None)
    assert original.sha256 != later.sha256


class Transport:
    status_code = 200
    def __init__(self, body, content_type="text/html; charset=UTF-8"):
        self.body = body
        self.headers = {"Content-Type": content_type, "Last-Modified": "Mon, 07 Sep 2026 11:00:00 GMT"}
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def iter_content(self, size):
        yield self.body[:2]
        yield b""
        yield self.body[2:17]
        yield self.body[17:]


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
def test_decoded_transport_body_remains_the_original_and_ignores_compressed_wire_length(monkeypatch, source):
    original = generated_pdf("Transport-decoded original")
    response = Transport(original, "Application/PDF; charset=binary")
    response.headers.update({"Content-Encoding": "gzip", "Content-Length": "50"})
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)
    result = claims._download_pdf() if source == "jobless_claims" else official._download_pdf(source)
    assert result == (original, response.headers["Last-Modified"], "Application/PDF; charset=binary")


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
def test_small_compressed_length_does_not_admit_an_oversized_decoded_pdf(monkeypatch, source):
    module = claims if source == "jobless_claims" else official
    monkeypatch.setattr(module, "MAX_PDF_BYTES", 64)
    response = Transport(b"%PDF-" + b"x" * 60, "application/pdf")
    response.headers.update({"Content-Encoding": "gzip", "Content-Length": "12"})
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)
    with pytest.raises(ValueError):
        module._download_pdf() if source == "jobless_claims" else module._download_pdf(source)


@pytest.mark.parametrize("module,fixture,parse", [(cpi, cpi_fixture, cpi.parse_cpi_feed), (employment, jobs_fixture, employment.parse_employment_feed)])
def test_retained_feed_body_and_existing_decoded_fingerprint_are_distinct_without_changing_financial_fields(monkeypatch, module, fixture, parse):
    # The source body includes a BOM and an invalid byte in an XML comment.
    # Existing replacement decoding remains the parser's input and fingerprint.
    text = fixture.feed().replace("</feed>", "<!--qualification marker--></feed>")
    original = b"\xef\xbb\xbf" + text.encode().replace(b"qualification marker", b"qualification\xffmarker")
    response = Transport(original, "application/atom+xml; charset=utf-8")
    calls = []
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: calls.append(args[0]) or response)
    document = module.read_cpi_feed() if module is cpi else module.read_employment_feed()
    old = bea.ReleaseDocument(document.content, document.retrieved_at, document.source_updated_at)
    now = datetime.now(timezone.utc)
    current, legacy = parse(document, now=now), parse(old, now=now)
    assert current.model_dump(mode="json") == legacy.model_dump(mode="json")
    assert (document.source_bytes, document.source_content_type, calls, current.source_url != current.release_url) == (
        original, "application/atom+xml; charset=utf-8", [module.CPI_FEED_URL if module is cpi else module.EMPLOYMENT_FEED_URL], True)
    text_hash, byte_hash = sha256(document.content.encode()).hexdigest(), sha256(original).hexdigest()
    assert text_hash != byte_hash
    if module is employment:
        assert f"Retrieved feed SHA-256: {text_hash}." in current.notes
        assert all(byte_hash not in note for note in current.notes)
    assert old.source_bytes is None


@pytest.mark.parametrize("family", ["gdp", "personal_income"])
def test_new_bea_body_metadata_leaves_all_existing_financial_output_and_stages_unchanged(monkeypatch, family):
    fixture = bea_fixture.gdp() if family == "gdp" else bea_fixture.personal()
    original = b"\xef\xbb\xbf" + fixture.content.encode()
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: Transport(original))
    url = bea_fixture.GDP_URL if family == "gdp" else bea_fixture.PCE_URL
    document = bea.read_bea(url)
    legacy = bea.ReleaseDocument(document.content, document.retrieved_at, document.source_updated_at)
    now = datetime.now(timezone.utc)
    assert bea.parse_release(document, url, family, latest=True, now=now).model_dump(mode="json") == bea.parse_release(legacy, url, family, latest=True, now=now).model_dump(mode="json")
    assert (document.source_bytes, legacy.source_bytes) == (original, None)


def test_michigan_original_body_does_not_supply_missing_publication_clocks(monkeypatch):
    original = (FIXTURES / "economic_michigan/august_2026_final.html").read_bytes()
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: Transport(original))
    document = michigan.read_michigan_page()
    legacy = replace(document, source_bytes=None, source_content_type=None)
    now = datetime.now(timezone.utc)
    current = michigan.parse_michigan_page(document, now=now)
    assert current.model_dump(mode="json") == michigan.parse_michigan_page(legacy, now=now).model_dump(mode="json")
    assert (document.source_bytes, current.published_at, current.published_date, current.publication_precision) == (original, None, None, "unknown")


def test_fomc_current_and_comparison_statements_keep_separate_original_bodies_and_unknown_effective_dates(monkeypatch):
    bodies = {"https://www.federalreserve.gov/newsevents/pressreleases/monetary20260729a.htm": b"\xef\xbb\xbf" + (FIXTURES / "fomc_latest.html").read_bytes(),
              "https://www.federalreserve.gov/newsevents/pressreleases/monetary20260617a.htm": b"\xef\xbb\xbf" + (FIXTURES / "fomc_prior.html").read_bytes()}
    calls = []
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: calls.append(url) or Transport(bodies[url]))
    retained = []
    for index, url in enumerate(bodies):
        document = fomc.read_fomc(url)
        legacy = replace(document, source_bytes=None, source_content_type=None)
        link = fomc.StatementLink(url, fomc._statement_url(url)[1])
        now = datetime.now(timezone.utc)
        current = fomc.parse_statement(document, link, now=now, latest=index == 0)
        assert current.model_dump(mode="json") == fomc.parse_statement(legacy, link, now=now, latest=index == 0).model_dump(mode="json")
        assert (document.source_bytes, document.sha256, current.effective_date) == (bodies[url], sha256(bodies[url]).hexdigest(), None)
        assert document.sha256 != sha256(document.content.encode()).hexdigest()
        retained.append(document)
    assert calls == list(bodies) and retained[0].source_bytes != retained[1].source_bytes


@pytest.mark.parametrize("reader,url", [(michigan.read_michigan_page, michigan.MICHIGAN_URL),
    (lambda: bea.read_bea(bea.CURRENT_URL), bea.CURRENT_URL), (lambda: fomc.read_fomc(fomc.CALENDAR_URL), fomc.CALENDAR_URL)])
def test_strict_publication_html_readers_do_not_accept_replacement_decoding_as_a_new_financial_original(monkeypatch, reader, url):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: Transport(b"<p>Published amount 3.\xff percent</p>"))
    with pytest.raises(UnicodeDecodeError): reader()


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
def test_network_worker_result_cannot_erase_the_pdf_response_type_required_by_its_downloader(monkeypatch, source):
    original = generated_pdf("Network wire validation")
    output = {"source": source, "pages": ["Synthetic source text"], "sha256": sha256(original).hexdigest(),
        "source_bytes_base64": base64.b64encode(original).decode(), "source_content_type": None,
        "retrieved_at": "2026-09-07T12:00:00+00:00", "source_updated_at": None}
    monkeypatch.setattr(official.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps(output).encode()))
    with pytest.raises(ValueError):
        claims.read_claims_pdf() if source == "jobless_claims" else official.read_official_pdf(source)
