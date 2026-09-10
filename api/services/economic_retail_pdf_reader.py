"""Retail Sales interface for the shared bounded official PDF reader."""
from __future__ import annotations
from api.services import economic_pdf_reader as shared
from api.services.economic_pdf_reader import (
    MAX_PAGES, MAX_PDF_BYTES, MAX_TEXT_CHARS, WORKER_TIMEOUT,
    OfficialDocument as RetailDocument,
)

RETAIL_PDF_URL = shared.SOURCE_URLS["retail_sales"]


class RetailSourceUnavailable(Exception):
    """Transport or HTTP availability only, never a fetched-source defect."""


def read_retail_pdf(content: bytes | None = None) -> RetailDocument:
    """Read only the fixed Census release; preserve validation errors."""
    try:
        return shared.read_official_pdf("retail_sales", content)
    except shared.OfficialSourceUnavailable as error:
        raise RetailSourceUnavailable("The official Retail Sales PDF is unavailable.") from error
