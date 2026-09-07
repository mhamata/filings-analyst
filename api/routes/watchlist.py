"""An explicit empty watchlist never requests the whole directory or corpus."""
from fastapi import APIRouter, HTTPException, Query

from api.services import watchlist
from api.watchlist_schemas import WatchlistFeedOut, WatchlistOut

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


def _symbols(tickers: str) -> list[str]:
    try:
        return watchlist.selected_symbols(tickers)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("", response_model=WatchlistOut)
def overview(tickers: str = Query(default="", max_length=259)) -> WatchlistOut:
    return watchlist.watchlist_view(_symbols(tickers))


@router.get("/feed", response_model=WatchlistFeedOut)
def feed(tickers: str = Query(default="", max_length=259)) -> WatchlistFeedOut:
    return watchlist.watchlist_feed(_symbols(tickers))
