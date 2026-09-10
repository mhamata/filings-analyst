"""Agency worker source isolation and unchanged BLS compatibility behavior."""
from datetime import datetime, timezone
import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter
import requests

from api.services import economic_pdf_reader as shared
from api.services import economic_bls_pdf_reader as bls
from api.services import economic_retail_pdf_reader as retail
from api.services import economic_claims as claims
from api.services import economic_cpi_pdf_reader as cpi
from api.services import economic_ppi_pdf_reader as ppi
from api.services import economic_employment_pdf_reader as employment
from api.services import economic_housing_pdf_reader as housing
from api.services import economic_durable_pdf_reader as durable

READERS = [
    ("employment", employment.read_employment_pdf, employment.EmploymentSourceUnavailable),
    ("cpi", cpi.read_cpi_pdf, cpi.CpiSourceUnavailable),
    ("ppi", ppi.read_ppi_pdf, ppi.PpiSourceUnavailable),
    ("retail_sales", retail.read_retail_pdf, retail.RetailSourceUnavailable),
    ("housing_starts", housing.read_housing_pdf, housing.HousingSourceUnavailable),
    ("durable_goods", durable.read_durable_pdf, durable.DurableSourceUnavailable),
]


def result(source, content=None, **changes):
    # The internal worker now returns its original input, not only text/hash.
    original = content if content is not None else b"%PDF-source"
    return json.dumps({"source": source, "pages": [source],
        "sha256": sha256(original).hexdigest(), "source_bytes_base64": base64.b64encode(original).decode("ascii"),
        "source_content_type": "application/pdf" if content is None else None,
        "retrieved_at": "2026-09-04T12:31:00+00:00", "source_updated_at": None, **changes}).encode()


@pytest.mark.parametrize("source,url", [
    ("employment", "https://www.bls.gov/news.release/pdf/empsit.pdf"),
    ("cpi", "https://www.bls.gov/news.release/pdf/cpi.pdf"),
    ("ppi", "https://www.bls.gov/news.release/pdf/ppi.pdf"),
    ("retail_sales", "https://www.census.gov/retail/marts/www/marts_current.pdf"),
    ("housing_starts", "https://www.census.gov/construction/nrc/pdf/newresconst.pdf"),
    ("durable_goods", "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf"),
])
def test_each_source_downloads_only_its_fixed_official_url_without_redirects(monkeypatch, source, url):
    calls = []

    class Response:
        status_code = 200
        headers = {"Content-Type": "application/pdf"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, size):
            yield b"%PDF-source"

    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: calls.append((args, kwargs)) or Response())
    shared._download_pdf(source)
    assert (calls[0][0], calls[0][1]["allow_redirects"], calls[0][1]["timeout"]) == ((url,), False, (3, 6))


@pytest.mark.parametrize("source", ["https://www.example.com/private.pdf", "claims", "CPI", "cpi/../employment", "", None, []])
def test_unknown_source_selection_never_reaches_network_or_child(monkeypatch, source):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: pytest.fail("Unknown source reached network"))
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs: pytest.fail("Unknown source reached child"))
    with pytest.raises(ValueError, match="Unsupported"):
        shared.read_official_pdf(source)
    with pytest.raises(ValueError, match="Unsupported"):
        shared._download_pdf(source)


@pytest.mark.parametrize("source,read,unavailable", READERS)
@pytest.mark.parametrize("content", [None, b"%PDF-source"])
def test_public_wrappers_bind_the_worker_to_their_source_and_operation(monkeypatch, source, read, unavailable, content):
    calls = []
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs:
        calls.append((args, kwargs)) or SimpleNamespace(stdout=result(source, content)))
    document = read(content)
    assert (calls[0][0][0][-2:], calls[0][1]["input"], document.pages) == (
        [source, "--extract" if content is not None else "--download"], content, (source,))


@pytest.mark.parametrize("source,read,unavailable", READERS)
def test_only_the_matching_controlled_transport_error_uses_the_source_specific_exception(monkeypatch, source, read, unavailable):
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs:
        SimpleNamespace(stdout=json.dumps({"source": source, "error": "source_unavailable"}).encode()))
    with pytest.raises(unavailable):
        read()


@pytest.mark.parametrize("source,read,unavailable", READERS)
@pytest.mark.parametrize("transport", [False, True])
def test_a_different_sources_worker_result_is_never_accepted_or_used_for_fallback(monkeypatch, source, read, unavailable, transport):
    other = "employment" if source == "cpi" else "cpi"
    output = json.dumps({"source": other, "error": "source_unavailable"}).encode() if transport else result(other)
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=output))
    with pytest.raises(ValueError, match="mismatched source"):
        read()


@pytest.mark.parametrize("source,read,unavailable", READERS)
def test_fetched_content_validation_failure_is_not_reclassified_by_public_wrappers(monkeypatch, source, read, unavailable):
    def failed(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "bounded worker")
    monkeypatch.setattr(shared.subprocess, "run", failed)
    with pytest.raises(subprocess.CalledProcessError):
        read()


@pytest.mark.parametrize("source,read,unavailable", READERS)
def test_all_official_sources_share_claims_admission_without_starting_another_child(monkeypatch, source, read, unavailable):
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs: pytest.fail("Shared admission was bypassed"))
    assert claims._PDF_SLOTS.acquire(blocking=False)
    try:
        with pytest.raises(RuntimeError, match="busy"):
            read()
    finally:
        claims._PDF_SLOTS.release()


def test_cpi_retains_the_same_document_constructor_and_immutable_fields():
    timestamp = datetime.now(timezone.utc)
    document = cpi.CpiDocument(("source",), "a" * 64, timestamp)
    assert (document.pages, document.sha256, document.retrieved_at, document.source_updated_at) == (
        ("source",), "a" * 64, timestamp, None)


def pdf_bytes(pages):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    target = BytesIO()
    writer.write(target)
    return target.getvalue()


def test_real_cpi_child_accepts_thirty_eight_pages_and_preserves_the_exact_hash():
    content = pdf_bytes(38)
    document = cpi.read_cpi_pdf(content)
    assert (len(document.pages), document.sha256) == (38, sha256(content).hexdigest())


def test_real_cpi_child_enforces_the_same_forty_five_page_limit():
    with pytest.raises(subprocess.CalledProcessError):
        cpi.read_cpi_pdf(pdf_bytes(46))


@pytest.mark.parametrize("arguments", [["https://example.com/source.pdf", "--download"], ["cpi", "--invalid"], ["cpi", "--extract", "extra"]])
def test_real_worker_rejects_unknown_source_or_operation_before_any_read(arguments):
    project = str(Path(__file__).resolve().parents[2])
    script = "import runpy,sys;sys.path.insert(0," + repr(project) + ");runpy.run_module('api.services.economic_pdf_reader',run_name='__main__')"
    outcome = subprocess.run([sys.executable, "-I", "-c", script, *arguments], capture_output=True, timeout=18)
    assert outcome.returncode != 0 and b"Unsupported official agency PDF" in outcome.stderr


@pytest.mark.parametrize("source", ["ppi", "retail_sales", "housing_starts", "durable_goods", "https://www.census.gov/retail/marts/www/marts_current.pdf"])
def test_legacy_bls_interface_does_not_expand_to_new_sources_or_caller_urls(monkeypatch, source):
    monkeypatch.setattr(shared, "read_official_pdf", lambda *args: pytest.fail("BLS wrapper widened its source set"))
    with pytest.raises(ValueError, match="Unsupported"):
        bls.read_bls_pdf(source)
