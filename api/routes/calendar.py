"""Earnings and economic calendar with explicit source availability."""
import re

from fastapi import APIRouter, HTTPException, Query

from api.calendar_schemas import CalendarOut
from api.services import calendar as calendar_service

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


@router.get("", response_model=CalendarOut)
def calendar(tickers: str | None = Query(default=None, max_length=259,
                                        pattern=r"^[A-Za-z0-9.\-, ]+$")) -> CalendarOut:
    symbols = None
    if tickers is not None:
        symbols = tuple(sorted({ticker.strip().upper() for ticker in tickers.split(",")}))
        if not 1 <= len(symbols) <= 20 or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,11}", ticker) for ticker in symbols):
            raise HTTPException(status_code=422, detail="Calendar requires 1 to 20 valid ticker symbols.")
    return calendar_service.calendar_view(symbols)
