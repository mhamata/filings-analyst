"""Read bounded topic mentions from already indexed filing passages."""
import re

from fastapi import APIRouter, HTTPException, Query

from api.economic_mentions_schemas import EconomicMentionsOut, EconomicTopic
from api.services.economic_mentions import economic_mentions_view

router = APIRouter(prefix="/api/calendar/economic", tags=["calendar"])


@router.get("/mentions", response_model=EconomicMentionsOut)
def economic_mentions(topic: EconomicTopic, tickers: str = Query(max_length=259)) -> EconomicMentionsOut:
    symbols = tuple(sorted({item.strip().upper() for item in tickers.split(",")}))
    if not 1 <= len(symbols) <= 20 or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,11}", symbol) for symbol in symbols):
        raise HTTPException(status_code=422, detail="Choose 1 to 20 valid ticker symbols.")
    return economic_mentions_view(topic, symbols)
