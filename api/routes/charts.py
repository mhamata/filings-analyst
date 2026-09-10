"""Typed price bars for the full chart workspace."""
from fastapi import APIRouter, HTTPException, Path

from api.chart_schemas import ChartAdjustment, ChartInterval, ChartOut, ChartRange
from api.services import charts

router = APIRouter(prefix="/api/market", tags=["charts"])


@router.get("/{ticker}/bars", response_model=ChartOut)
def bars(ticker: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,11}$"),
         range: ChartRange = "6M", interval: ChartInterval | None = None,
         adjustment: ChartAdjustment = "splits") -> ChartOut:
    try:
        return charts.chart_view(ticker, range, interval, adjustment)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
