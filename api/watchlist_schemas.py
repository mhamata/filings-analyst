"""Selected-symbol market context and registered filing identities."""
from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, FiniteFloat

from api.runtime import Availability


class WatchlistQuote(BaseModel):
    availability: Literal["available", "unavailable"] = "unavailable"
    price: FiniteFloat | None = None
    previous_close: FiniteFloat | None = None
    change: FiniteFloat | None = None
    change_pct: FiniteFloat | None = None
    currency: str | None = None
    observed_at: AwareDatetime | None = None
    retrieved_at: AwareDatetime | None = None
    source_url: str | None = None
    message: str


class WatchlistRow(BaseModel):
    ticker: str
    company: str | None = None
    cik: int | None = None
    quote: WatchlistQuote


class WatchlistOut(BaseModel):
    tickers: list[str]
    rows: list[WatchlistRow]
    source: str
    is_synthetic: bool
    availability: Availability
    checked_at: AwareDatetime
    message: str


class WatchlistFiling(BaseModel):
    ticker: str
    tickers: list[str]
    company: str
    cik: int
    accession: str
    form: str
    title: str
    filing_date: date
    report_date: date | None = None
    status: str
    indexed: bool
    acceptance_datetime: AwareDatetime | None = None
    ingested_at: AwareDatetime | None = None
    freshness_state: Literal["unmeasured", "within_target", "breached"] = "unmeasured"
    freshness: str = "Freshness unmeasured"
    source_url: str | None = None


class WatchlistFeedOut(BaseModel):
    tickers: list[str]
    filings: list[WatchlistFiling] = Field(default_factory=list)
    unknown_symbols: list[str] = Field(default_factory=list)
    source: str
    is_synthetic: bool
    availability: Availability
    checked_at: AwareDatetime
    more_available: bool = False
    message: str
    coverage_note: str
