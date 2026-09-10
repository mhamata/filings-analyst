"""Durable Goods interface for the shared bounded official PDF reader."""
from __future__ import annotations

from api.services import economic_pdf_reader as shared
from api.services.economic_pdf_reader import (
    MAX_PAGES, MAX_PDF_BYTES, MAX_TEXT_CHARS, WORKER_TIMEOUT,
    OfficialDocument as DurableDocument,
)

DURABLE_PDF_URL = shared.SOURCE_URLS["durable_goods"]


class DurableSourceUnavailable(Exception):
    """Transport or HTTP availability only, never a fetched-source defect."""


def read_durable_pdf(content: bytes | None = None) -> DurableDocument:
    """Read one fixed Census source; a parser defect never permits fallback."""
    try:
        return shared.read_official_pdf("durable_goods", content)
    except shared.OfficialSourceUnavailable as error:
        raise DurableSourceUnavailable("The official Durable Goods PDF is unavailable.") from error
