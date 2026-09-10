"""Reported earnings are indexed source reads independent of estimated-date providers."""
import re

from fastapi import APIRouter, HTTPException, Query

from api.reported_earnings_schemas import ReportedEarningsOut
from api.services.calendar_earnings import DEFAULT_COMPANIES
from api.services.reported_earnings import reported_earnings_view

router = APIRouter(prefix="/api/calendar/earnings", tags=["calendar"])


@router.get("/reported", response_model=ReportedEarningsOut)
def reported_earnings(tickers: str | None = Query(default=None, max_length=259)) -> ReportedEarningsOut:
    symbols = tuple(sorted({item.strip().upper() for item in tickers.split(",")})) if tickers is not None else tuple(sorted(DEFAULT_COMPANIES))
    if not 1 <= len(symbols) <= 20 or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,11}", symbol) for symbol in symbols):
        raise HTTPException(status_code=422, detail="Choose 1 to 20 valid ticker symbols.")
    return reported_earnings_view(symbols)
