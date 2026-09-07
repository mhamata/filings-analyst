"""Durable Goods wrapper contract without HTTP or worker invocation."""
from datetime import datetime, timezone

import pytest

from api.services import economic_durable_pdf_reader as reader


def test_routes_only_the_allowlisted_durable_source_to_the_bounded_reader(monkeypatch):
    seen = []
    expected = reader.DurableDocument(("source",), "a" * 64, datetime.now(timezone.utc))
    monkeypatch.setattr(reader.shared, "read_official_pdf", lambda source, content: (seen.append((source, content)), expected)[1])
    assert (reader.read_durable_pdf(b"saved-pdf") is expected, seen, reader.DURABLE_PDF_URL) == (
        True, [("durable_goods", b"saved-pdf")], "https://www.census.gov/manufacturing/m3/adv/pdf/durgd.pdf")


def test_preserves_network_unavailability_as_a_source_specific_error(monkeypatch):
    def unavailable(*args):
        raise reader.shared.OfficialSourceUnavailable("offline")
    monkeypatch.setattr(reader.shared, "read_official_pdf", unavailable)
    with pytest.raises(reader.DurableSourceUnavailable):
        reader.read_durable_pdf()


@pytest.mark.parametrize("error", [ValueError("invalid PDF"), RuntimeError("busy"), TimeoutError("worker deadline")])
def test_does_not_relabel_validation_admission_or_extraction_errors_as_transport(monkeypatch, error):
    def fail(*args):
        raise error
    monkeypatch.setattr(reader.shared, "read_official_pdf", fail)
    with pytest.raises(type(error)) as caught:
        reader.read_durable_pdf()
    assert caught.value is error
