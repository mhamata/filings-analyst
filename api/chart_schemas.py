"""OHLCV display data keeps provider prices separate from filing evidence."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from api.runtime import Availability

ChartRange = Literal["1D", "5D", "1M", "3M", "6M", "YTD", "1Y", "5Y", "MAX"]
ChartInterval = Literal["5m", "30m", "1d", "1wk", "1mo"]
ChartAdjustment = Literal["splits", "splits_and_dividends"]


class PriceBar(BaseModel):
    timestamp: datetime
    session_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float | None = Field(ge=0)


class ChartMarker(BaseModel):
    id: str
    accession: str
    filing_date: date
    form: str
    label: Literal["K", "Q", "E", "4"]
    title: str
    source_url: str | None
    can_read: bool


class ChartOut(BaseModel):
    ticker: str
    range: ChartRange
    interval: ChartInterval
    adjustment: ChartAdjustment
    adjustment_note: str
    bars: list[PriceBar]
    currency: str | None
    exchange_timezone: str | None
    source: str
    source_url: str | None
    as_of: datetime | None
    # The final daily observation survives weekly/monthly aggregation.
    price_window_end: date | None = None
    retrieved_at: datetime
    availability: Availability
    is_synthetic: bool
    message: str
    discarded_rows: int = 0
    markers: list[ChartMarker] = Field(default_factory=list)
    marker_message: str
