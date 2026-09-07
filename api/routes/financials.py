"""Read structured financials without starting a model or an ingestion."""
from fastapi import APIRouter, Path

from api.financial_schemas import FinancialsOut
from api.schemas import TICKER_PATTERN
from api.services.financials import financials_view

router = APIRouter(prefix="/api/companies", tags=["financials"])


@router.get("/{ticker}/financials", response_model=FinancialsOut)
def financials(ticker: str = Path(min_length=1, max_length=12, pattern=TICKER_PATTERN)) -> FinancialsOut:
    return financials_view(ticker.upper())
