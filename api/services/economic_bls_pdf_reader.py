"""BLS compatibility interface; the bounded worker now serves fixed agencies.

Implementation moved to economic_pdf_reader rather than duplicating the worker
for Census. This interface still permits only the original two BLS sources.
"""
from __future__ import annotations
from types import MappingProxyType
from typing import Literal
from api.services import economic_pdf_reader as shared
from api.services.economic_pdf_reader import (
    MAX_PAGES, MAX_PDF_BYTES, MAX_TEXT_CHARS, WORKER_TIMEOUT,
    OfficialDocument as BlsDocument, OfficialSourceUnavailable as BlsSourceUnavailable,
)

Source = Literal["employment", "cpi"]
SOURCE_URLS = MappingProxyType({source: shared.SOURCE_URLS[source] for source in ("employment", "cpi")})


def read_bls_pdf(source: Source, content: bytes | None = None) -> BlsDocument:
    """Retain the original two-source read interface without widening callers."""
    if not isinstance(source, str) or source not in SOURCE_URLS:
        raise ValueError("Unsupported official BLS PDF source.")
    return shared.read_official_pdf(source, content)
