"""Housing Starts interface for the bounded, fixed-source Census PDF reader."""
from api.services import economic_pdf_reader as shared
from api.services.economic_pdf_reader import (
    MAX_PAGES, MAX_PDF_BYTES, MAX_TEXT_CHARS, WORKER_TIMEOUT,
    OfficialDocument as HousingDocument,
)

HOUSING_PDF_URL = shared.SOURCE_URLS["housing_starts"]


class HousingSourceUnavailable(Exception):
    """Transport or HTTP availability only, never a fetched-source defect."""


def read_housing_pdf(content: bytes | None = None) -> HousingDocument:
    """Read the one official NRC PDF, preserving all validation failures."""
    try:
        return shared.read_official_pdf("housing_starts", content)
    except shared.OfficialSourceUnavailable as error:
        raise HousingSourceUnavailable("The official Housing Starts PDF is unavailable.") from error
