"""Employment PDF transport fallback cannot disguise fetched-source failures."""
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
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import requests

from api.services import economic_pdf_reader as shared
from api.services import economic_claims as claims
from api.services import economic_employment_pdf_reader as reader


class Response:
    status_code = 200
    headers = {"Content-Type": "application/pdf", "Last-Modified": "Fri, 04 Sep 2026 12:30:00 GMT"}
    body = [b"%PDF-example"]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, size):
        yield from self.body


def test_fixed_pdf_download_rejects_redirects_and_uses_bounded_streaming(monkeypatch):
    calls = []
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: calls.append((args, kwargs)) or Response())
    content, updated, content_type = shared._download_pdf("employment")
    assert (calls[0][0], calls[0][1]["allow_redirects"], calls[0][1]["timeout"], calls[0][1]["stream"], content, updated, content_type) == (
        (reader.EMPLOYMENT_PDF_URL,), False, (3, 6), True, b"%PDF-example", "Fri, 04 Sep 2026 12:30:00 GMT", "application/pdf")


@pytest.mark.parametrize("status", [302, 403, 404, 500])
def test_only_non_success_http_responses_allow_source_unavailable_fallback(monkeypatch, status):
    response = Response()
    response.status_code = status
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)
    with pytest.raises(shared.OfficialSourceUnavailable):
        shared._download_pdf("employment")


@pytest.mark.parametrize("error", [requests.ConnectionError("connection"), requests.Timeout("timeout")])
def test_transport_failures_are_distinct_from_document_validation_failures(monkeypatch, error):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: (_ for _ in ()).throw(error))
    with pytest.raises(shared.OfficialSourceUnavailable):
        shared._download_pdf("employment")


@pytest.mark.parametrize("changes", [
    {"headers": {"Content-Type": "text/html"}},
    {"headers": {"Content-Type": "application/pdf", "Content-Length": "not-a-length"}},
    {"headers": {"Content-Type": "application/pdf", "Content-Length": str(reader.MAX_PDF_BYTES + 1)}},
    {"body": [b"a" * (reader.MAX_PDF_BYTES + 1)]},
])
def test_fetched_source_type_and_size_failures_never_allow_feed_fallback(monkeypatch, changes):
    response = Response()
    for key, value in changes.items():
        setattr(response, key, value)
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)
    with pytest.raises(ValueError):
        shared._download_pdf("employment")


def test_streaming_wall_limit_is_a_validation_limit_not_transport_fallback(monkeypatch):
    clock = iter([0, 11])
    monkeypatch.setattr(shared.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError, match="limits"):
        shared._download_pdf("employment")


def test_employment_and_claims_share_one_global_pdf_admission(monkeypatch):
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs: pytest.fail("Admission must stop a new process"))
    claims._PDF_SLOTS.acquire()
    try:
        with pytest.raises(RuntimeError, match="busy"):
            reader.read_employment_pdf(b"%PDF-")
    finally:
        claims._PDF_SLOTS.release()


def test_timeout_preserves_the_kill_deadline_and_releases_shared_admission(monkeypatch):
    def timeout(*args, **kwargs):
        assert (args[0][1], kwargs["timeout"], kwargs["check"], kwargs["stderr"]) == ("-I", 18, True, subprocess.DEVNULL)
        raise subprocess.TimeoutExpired(args[0], 18)
    monkeypatch.setattr(shared.subprocess, "run", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        reader.read_employment_pdf(b"%PDF-")
    acquired = claims._PDF_SLOTS.acquire(blocking=False)
    if acquired:
        claims._PDF_SLOTS.release()
    assert acquired


def test_oversized_local_bytes_never_start_a_child(monkeypatch):
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs: pytest.fail("Too-large input reached child"))
    with pytest.raises(ValueError, match="input limit"):
        reader.read_employment_pdf(b"a" * (reader.MAX_PDF_BYTES + 1))


def output(**changes):
    # Keep malformed-field tests meaningful under the byte-preserving wire schema.
    original = b"%PDF-example"
    return json.dumps({"source": "employment", "pages": ["source"], "sha256": sha256(original).hexdigest(),
                       "source_bytes_base64": base64.b64encode(original).decode("ascii"), "source_content_type": "application/pdf",
                       "retrieved_at": "2026-09-04T12:31:00+00:00",
                       "source_updated_at": None, **changes}).encode()


@pytest.mark.parametrize("value", [
    output(pages=[]), output(pages=["x"] * 46), output(pages=[True]),
    output(pages=["x" * (reader.MAX_TEXT_CHARS + 1)]), output(sha256="a" * 63),
    output(retrieved_at="2026-09-04T12:31:00"), output(retrieved_at="2200-01-01T00:00:00Z"),
    output(retrieved_at=None),
    output(source_updated_at="x" * 201), output(source_updated_at=4),
    b'{"error":"invalid_pdf"}', b'{"error":"source_unavailable","pages":["source"]}',
    b"invalid JSON", b" " * (reader.MAX_TEXT_CHARS * 6 + 5001),
])
def test_malformed_worker_results_are_never_reclassified_as_transport_failures(value):
    with pytest.raises(ValueError):
        shared._document(value, None, "employment")


def test_only_the_exact_controlled_transport_result_allows_live_fallback(monkeypatch):
    monkeypatch.setattr(shared.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=b'{"source":"employment","error":"source_unavailable"}'))
    with pytest.raises(reader.EmploymentSourceUnavailable):
        reader.read_employment_pdf()


def test_offline_extraction_cannot_return_a_transport_fallback():
    with pytest.raises(ValueError):
        shared._document(b'{"source":"employment","error":"source_unavailable"}', b"%PDF-", "employment")


def test_an_offline_source_fingerprint_must_match_the_exact_supplied_bytes():
    with pytest.raises(ValueError, match="fingerprint"):
        shared._document(output(), b"%PDF-", "employment")


def pdf_bytes(*, page_count=1, text=None, inflated=False, encrypted=False):
    writer = PdfWriter()
    for index in range(page_count):
        page = writer.add_blank_page(width=200, height=200)
        if index == 0 and (text is not None or inflated):
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):
                DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
            stream = DecodedStreamObject()
            stream.set_data(b" " * (claims.MAX_PAGE_STREAM_BYTES + 1) if inflated else
                            b"BT /F1 12 Tf 0 0 Td (" + text.encode() + b") Tj ET")
            page[NameObject("/Contents")] = writer._add_object(stream.flate_encode())
    if encrypted:
        writer.encrypt("not-supported")
    target = BytesIO()
    writer.write(target)
    return target.getvalue()


def test_real_child_extracts_more_than_twelve_employment_pages_and_preserves_source_hash():
    content = pdf_bytes(page_count=39, text="Employment source")
    result = reader.read_employment_pdf(content)
    assert (len(result.pages), result.pages[0].strip(), result.sha256, result.retrieved_at.tzinfo is not None) == (
        39, "Employment source", sha256(content).hexdigest(), True)


@pytest.mark.parametrize("content", [pdf_bytes(page_count=46), pdf_bytes(encrypted=True),
                                     pdf_bytes(inflated=True), b"%PDF-malformed"])
def test_real_child_rejects_page_encryption_stream_and_structure_limits_without_fallback(content):
    with pytest.raises(subprocess.CalledProcessError):
        reader.read_employment_pdf(content)


def test_real_child_enforces_the_employment_extracted_text_cap():
    with pytest.raises(subprocess.CalledProcessError):
        reader.read_employment_pdf(pdf_bytes(text="A" * (reader.MAX_TEXT_CHARS + 1)))


def test_claims_default_page_limit_is_unchanged_by_employment_extraction_options():
    with pytest.raises(ValueError, match="page count"):
        claims._extract_pdf(pdf_bytes(page_count=13))


def test_real_worker_reports_transport_as_controlled_json_without_request_details():
    project = str(Path(__file__).resolve().parents[2])
    script = "import sys;sys.path.insert(0," + repr(project) + ");" + """
from api.services import economic_pdf_reader as shared
def fail(source):
    raise shared.OfficialSourceUnavailable('private request details')
shared._download_pdf=fail
sys.argv=['worker','employment','--download']
shared._worker()
"""
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, timeout=18, check=True)
    assert json.loads(result.stdout) == {"source": "employment", "error": "source_unavailable"}


def test_real_worker_audit_hook_blocks_nested_decoder_processes():
    project = str(Path(__file__).resolve().parents[2])
    script = "import sys;sys.path.insert(0," + repr(project) + ");" + """
from api.services import economic_pdf_reader as shared
def nested(source):
    shared.subprocess.run([sys.executable,'-c','print(123)'],check=True)
shared._download_pdf=nested
sys.argv=['worker','employment','--download']
shared._worker()
"""
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, timeout=18)
    assert result.returncode != 0 and b"External decoder processes are not supported" in result.stderr
