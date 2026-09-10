"""Bounded existing-source disclosure history; no ingestion or model calls."""
from fastapi import APIRouter, Path

from api.disclosures_schemas import CompanyDisclosuresOut
from api.schemas import TICKER_PATTERN
from api.services.company_disclosures import disclosures_view

router = APIRouter(prefix="/api/companies", tags=["company disclosures"])


@router.get("/{ticker}/disclosures", response_model=CompanyDisclosuresOut)
def company_disclosures(ticker: str = Path(pattern=TICKER_PATTERN, max_length=12)) -> CompanyDisclosuresOut:
    return disclosures_view(ticker.upper())
