"""CPI interface for the shared bounded, fixed-source BLS PDF reader."""
from __future__ import annotations

from api.services import economic_bls_pdf_reader as shared
from api.services.economic_bls_pdf_reader import (
    MAX_PAGES, MAX_PDF_BYTES, MAX_TEXT_CHARS, WORKER_TIMEOUT,
    BlsDocument as CpiDocument,
)

CPI_PDF_URL = shared.SOURCE_URLS["cpi"]


class CpiSourceUnavailable(Exception):
    """Transport or HTTP availability only, never a fetched-source defect."""


def read_cpi_pdf(content: bytes | None = None) -> CpiDocument:
    """Read only the fixed official CPI PDF, preserving validation failures."""
    try:
        return shared.read_bls_pdf("cpi", content)
    except shared.BlsSourceUnavailable as error:
        raise CpiSourceUnavailable("The official CPI PDF is unavailable.") from error
