"""Read structured financials without starting a model or an ingestion."""
from fastapi import APIRouter, Path, Request, Response

from api.financial_schemas import FinancialsOut
from api.schemas import TICKER_PATTERN
from api.services.financials import financials_response

router = APIRouter(prefix="/api/companies", tags=["financials"])


@router.get("/{ticker}/financials", response_model=FinancialsOut)
def financials(request: Request, ticker: str = Path(min_length=1, max_length=12, pattern=TICKER_PATTERN)) -> Response:
    # The response model documents the body; the bytes come pre-serialized
    # from the service cache so a 3.6 MB table is not rebuilt per request.
    return financials_response(ticker.upper(), if_none_match=request.headers.get("if-none-match"))
