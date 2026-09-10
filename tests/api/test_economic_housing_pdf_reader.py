"""The Housing Starts wrapper preserves fixed-source worker/error semantics."""
from datetime import datetime, timezone
import pytest

from api.services import economic_pdf_reader as shared, economic_housing_pdf_reader as housing


def test_wrapper_selects_only_the_fixed_housing_source_and_passes_original_bytes(monkeypatch):
    calls = []
    document = housing.HousingDocument(("housing",), "a" * 64, datetime.now(timezone.utc))
    def read(source, content):
        calls.append((source, content))
        return document
    monkeypatch.setattr(shared, "read_official_pdf", read)
    assert (housing.read_housing_pdf(b"%PDF-fixture"), calls, housing.HOUSING_PDF_URL) == (
        document, [("housing_starts", b"%PDF-fixture")], "https://www.census.gov/construction/nrc/pdf/newresconst.pdf")


def test_only_transport_failure_becomes_housing_source_unavailable(monkeypatch):
    def unavailable(*args):
        raise shared.OfficialSourceUnavailable("offline")
    monkeypatch.setattr(shared, "read_official_pdf", unavailable)
    with pytest.raises(housing.HousingSourceUnavailable):
        housing.read_housing_pdf()


@pytest.mark.parametrize("failure", [ValueError("malformed source"), RuntimeError("busy"), TimeoutError("worker timeout")])
def test_fetched_source_or_worker_failures_cannot_become_transport_fallback(monkeypatch, failure):
    def failed(*args):
        raise failure
    monkeypatch.setattr(shared, "read_official_pdf", failed)
    with pytest.raises(type(failure), match=str(failure)):
        housing.read_housing_pdf()


def test_housing_worker_contract_reuses_the_existing_bounded_limits():
    assert (housing.MAX_PDF_BYTES, housing.MAX_PAGES, housing.MAX_TEXT_CHARS, housing.WORKER_TIMEOUT) == (
        2000000, 45, 400000, 18)
