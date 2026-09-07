"""PPI interface for the shared, fixed-source official PDF worker."""
from __future__ import annotations

from api.services import economic_pdf_reader as shared
from api.services.economic_pdf_reader import (
    MAX_PAGES, MAX_PDF_BYTES, MAX_TEXT_CHARS, WORKER_TIMEOUT,
    OfficialDocument as PpiDocument,
)

PPI_PDF_URL = shared.SOURCE_URLS["ppi"]


class PpiSourceUnavailable(Exception):
    """Only transport/HTTP availability, never an invalid fetched document."""


def read_ppi_pdf(content: bytes | None = None) -> PpiDocument:
    """Read the fixed BLS source, or isolate saved bytes without network access."""
    try:
        return shared.read_official_pdf("ppi", content)
    except shared.OfficialSourceUnavailable as error:
        raise PpiSourceUnavailable("The official PPI PDF is unavailable.") from error
