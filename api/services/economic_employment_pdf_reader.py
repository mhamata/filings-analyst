"""Employment compatibility interface for the shared bounded BLS PDF reader.

The worker, fixed URL selection and validation moved to economic_bls_pdf_reader
so Employment and CPI keep identical resource and transport-fallback rules.
"""
from __future__ import annotations

from api.services import economic_bls_pdf_reader as shared
from api.services.economic_bls_pdf_reader import (
    MAX_PAGES, MAX_PDF_BYTES, MAX_TEXT_CHARS, WORKER_TIMEOUT,
    BlsDocument as EmploymentDocument,
)

EMPLOYMENT_PDF_URL = shared.SOURCE_URLS["employment"]


class EmploymentSourceUnavailable(Exception):
    """Transport or HTTP availability only, never a fetched-source defect."""


def read_employment_pdf(content: bytes | None = None) -> EmploymentDocument:
    """Read the fixed Employment source with its existing fallback contract."""
    try:
        return shared.read_bls_pdf("employment", content)
    except shared.BlsSourceUnavailable as error:
        raise EmploymentSourceUnavailable("The official Employment PDF is unavailable.") from error
