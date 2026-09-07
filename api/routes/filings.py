"""The what's-new feed from the filing database, scoped to a symbol when given."""
from __future__ import annotations

from fastapi import APIRouter, Query

from api.services import console
from api.schemas import FilingsOut

router = APIRouter(prefix="/api/filings", tags=["filings"])


@router.get("/recent", response_model=FilingsOut)
def recent(ticker: str | None = Query(default=None, max_length=12)) -> FilingsOut:
    result = console.recent_filings(ticker.upper() if ticker else None)
    return FilingsOut(filings=result.filings, source=result.source,
                      availability=result.availability.value,
                      is_synthetic=result.is_synthetic, message=result.message)
