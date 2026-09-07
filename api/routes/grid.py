"""Read up to five watchlist companies; omission never expands to all companies."""
from fastapi import APIRouter, HTTPException, Query

from api.grid_schemas import GridOut
from api.services import documents, grid

router = APIRouter(prefix="/api", tags=["workspace"])


@router.get("/grid", response_model=GridOut)
def verified_grid(tickers: str = Query(default="", max_length=64)) -> GridOut:
    symbols = list(dict.fromkeys(value.strip().upper() for value in tickers.split(","))) if tickers.strip() else []
    if len(symbols) > 5 or any(not documents.valid_ticker(symbol) for symbol in symbols):
        raise HTTPException(status_code=422, detail="Choose at most five valid company symbols.")
    return grid.grid_view(symbols)

