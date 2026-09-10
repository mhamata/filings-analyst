"""Original response bodies survive readers; text-only fixtures stay distinct.

Every HTTP call is replaced locally. Real PDF tests use generated tiny files
in the bounded child process; they never download a source or create an archive.
"""
import base64
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter

from api.services import calendar_sources as schedules
from api.services import economic_claims as claims
from api.services import economic_cpi as cpi
from api.services import economic_employment as employment
from api.services import economic_fomc as fomc
from api.services import economic_michigan as michigan
from api.services import economic_pdf_reader as official
from api.services import economic_release_sources as bea

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)
BODY = b"\xef\xbb\xbf<html>Original \xe2\x80\x94 source\r\n</html>"


@pytest.fixture(autouse=True)
def no_http(monkeypatch):
    import requests
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: pytest.fail("Unexpected HTTP call"))
    schedules.fetch_schedule.clear()
    yield
    schedules.fetch_schedule.clear()


class Response:
    status_code = 200
    def __init__(self, content=BODY, content_type="text/html; charset=UTF-8"):
        self.content = content
        self.headers = {"Content-Type": content_type, "Last-Modified": "Mon, 07 Sep 2026 11:00:00 GMT"}
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def iter_content(self, size):
        # Boundaries deliberately split the BOM and a multibyte UTF-8 character.
        yield self.content[:1]
        yield self.content[1:21]
        yield self.content[21:]


@pytest.mark.parametrize("reader,text_field,codec", [
    (lambda: bea.read_bea(bea.CURRENT_URL), "content", "utf-8"),
    (michigan.read_michigan_page, "text", "utf-8"),
    (lambda: fomc.read_fomc(fomc.CALENDAR_URL), "content", "utf-8-sig"),
    (lambda: schedules.fetch_schedule(schedules.BEA_URL), "text", "utf-8-sig"),
])
def test_html_readers_keep_original_bom_bytes_and_existing_decoded_text(monkeypatch, reader, text_field, codec):
    import requests
    calls = []
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: calls.append((args, kwargs)) or Response())
    document = reader()
    assert (document.source_bytes, document.source_content_type, getattr(document, text_field), len(calls)) == (
        BODY, "text/html; charset=UTF-8", BODY.decode(codec), 1)
    if hasattr(document, "sha256"):
        assert document.sha256 == sha256(BODY).hexdigest()


@pytest.mark.parametrize("read,url", [(cpi.read_cpi_feed, cpi.CPI_FEED_URL), (employment.read_employment_feed, employment.EMPLOYMENT_FEED_URL)])
def test_feed_adapters_preserve_original_bom_bytes_and_source_content_type(monkeypatch, read, url):
    import requests
    original = b"\xef\xbb\xbf<?xml version='1.0'?><feed>\r\nOriginal</feed>"
    calls = []
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: calls.append(args) or Response(original, "application/atom+xml; charset=utf-8"))
    result = read()
    assert (result.source_bytes, result.content, result.source_content_type, calls) == (
        original, original.decode("utf-8-sig"), "application/atom+xml; charset=utf-8", [(url,)])


def test_schedule_replacement_decoding_does_not_replace_the_captured_original_bytes(monkeypatch):
    import requests
    original = b"\xef\xbb\xbfsource\xff"
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: Response(original))
    result = schedules.fetch_schedule(schedules.BLS_URL)
    assert (result.source_bytes, result.text, result.source_bytes != result.text.encode("utf-8")) == (original, "source\ufffd", True)


@pytest.mark.parametrize("document", [
    official.OfficialDocument(("source",), "a" * 64, NOW), claims.ClaimsDocument(("source",), "a" * 64, NOW),
    bea.ReleaseDocument("source", NOW, None), michigan.MichiganDocument("source", "a" * 64, NOW),
    fomc.FomcDocument(fomc.CALENDAR_URL, "source", NOW, "a" * 64), schedules.ScheduleDocument("source", NOW, None, None),
])
def test_legacy_text_only_documents_have_no_invented_original_bytes(document):
    assert (document.source_bytes, document.source_content_type) == (None, None)


@pytest.mark.parametrize("module,read", [(cpi, cpi.read_cpi_feed), (employment, employment.read_employment_feed)])
@pytest.mark.parametrize("legacy", [schedules.ScheduleDocument("legacy source", NOW, None, None),
    SimpleNamespace(text="legacy source", checked_at=NOW, updated_at=None, error=None)])
def test_legacy_feed_adapter_does_not_reencode_text_as_original_source(monkeypatch, module, read, legacy):
    monkeypatch.setattr(module, "fetch_schedule", lambda url: legacy)
    assert read().source_bytes is None


def tiny_pdf():
    writer = PdfWriter(); writer.add_blank_page(width=100, height=100)
    output = BytesIO(); writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize("read", [claims.read_claims_pdf, lambda content: official.read_official_pdf("ppi", content)])
def test_real_offline_pdf_worker_returns_the_exact_original_input(read):
    original = tiny_pdf()
    result = read(original)
    assert (result.source_bytes, result.sha256, result.pages, result.source_content_type, result.retrieved_at.utcoffset() is not None) == (
        original, sha256(original).hexdigest(), ("",), None, True)


def payload(source_name="ppi", original=None, **changes):
    original = tiny_pdf() if original is None else original
    value = {"source": source_name, "pages": ["Source text"], "sha256": sha256(original).hexdigest(),
        "source_bytes_base64": base64.b64encode(original).decode("ascii"), "source_content_type": "application/pdf; charset=binary",
        "retrieved_at": NOW.isoformat(), "source_updated_at": "Mon, 07 Sep 2026 11:00:00 GMT"}
    value.update(changes)
    return json.dumps(value).encode()


def parent(source, output, original=None):
    return claims._document(output, original) if source == "jobless_claims" else official._document(output, original, source)


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
@pytest.mark.parametrize("change", [
    {"source_bytes_base64": "bad%%%"}, {"source_bytes_base64": "non-ascii-\u00ff"}, {"source_bytes_base64": None},
    {"source_bytes_base64": ""}, {"source_bytes_base64": "AAAA"}, {"sha256": "a" * 64}, {"sha256": "A" * 64},
    {"source": "another_source"}, {"source_content_type": "text/html"}, {"source_content_type": "application/pdf\r\nX-Header: value"},
    {"source_content_type": "application/pdf;" + "x" * 201}, {"source_content_type": 4}, {"source_updated_at": 4},
    {"retrieved_at": "2026-09-07T12:00:00"}, {"retrieved_at": "2200-01-01T00:00:00Z"}, {"retrieved_at": None},
])
def test_parent_rejects_invalid_byte_hash_identity_content_type_and_clock_fields(source, change):
    with pytest.raises(ValueError):
        parent(source, payload(source, **change))


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
def test_parent_rejects_noncanonical_base64_even_when_it_decodes_to_the_same_bytes(source):
    original = b"%PDF-source"  # Two remainder bytes admit unused base64 pad bits.
    encoded = base64.b64encode(original).decode("ascii")
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    malformed = encoded[:-2] + alphabet[alphabet.index(encoded[-2]) + 1] + encoded[-1]
    assert base64.b64decode(malformed, validate=True) == original
    with pytest.raises(ValueError, match="noncanonical"):
        parent(source, payload(source, original, source_bytes_base64=malformed))


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
def test_parent_rejects_a_valid_but_different_offline_original(source):
    with pytest.raises(ValueError, match="original input"):
        parent(source, payload(source), b"%PDF-other")


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
@pytest.mark.parametrize("boundary", ["encoded", "decoded", "wire"])
def test_parent_keeps_encoding_decoded_bytes_and_whole_worker_output_bounded(source, boundary):
    if boundary == "encoded": output = payload(source, source_bytes_base64="A" * (4 * ((claims.MAX_PDF_BYTES + 2) // 3) + 1))
    elif boundary == "decoded": output = payload(source, b"%PDF-" + b"x" * (claims.MAX_PDF_BYTES - 4))
    else:
        maximum = claims.MAX_TEXT_CHARS if source == "jobless_claims" else official.MAX_TEXT_CHARS
        output = b" " * (maximum * 6 + 4 * ((claims.MAX_PDF_BYTES + 2) // 3) + 5001)
    with pytest.raises(ValueError): parent(source, output)


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
def test_parent_rejects_missing_original_bytes_or_duplicate_source_fields(source):
    value = json.loads(payload(source)); value.pop("source_bytes_base64")
    with pytest.raises(ValueError): parent(source, json.dumps(value).encode())
    output = payload(source).replace(b'{', b'{"source":"another_source",', 1)
    with pytest.raises(ValueError, match="repeated"): parent(source, output)


@pytest.mark.parametrize("source", ["ppi", "jobless_claims"])
def test_real_download_worker_transfers_original_bytes_and_header_without_refetching(source):
    original = tiny_pdf()
    project = str(Path(__file__).resolve().parents[2])
    module = "economic_claims" if source == "jobless_claims" else "economic_pdf_reader"
    # Stub only the transport inside the real isolated worker; input bytes and
    # the parent wire validator follow the production path without HTTP.
    script = f"import sys;sys.path.insert(0,{project!r});from api.services import {module} as reader;" \
        "reader._download_pdf=lambda *args:(sys.stdin.buffer.read(),None,'application/pdf; charset=binary');" \
        f"sys.argv={['worker','--download'] if source == 'jobless_claims' else ['worker',source,'--download']!r};reader._worker()"
    result = subprocess.run([sys.executable, "-I", "-c", script], input=original, capture_output=True, timeout=18, check=True)
    document = parent(source, result.stdout)
    assert (document.source_bytes, document.source_content_type) == (original, "application/pdf; charset=binary")
