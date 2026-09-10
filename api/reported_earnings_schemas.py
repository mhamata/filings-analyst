"""A reported earnings event keeps announcement and SEC filing dates separate."""
from datetime import date as CalendarDate, datetime
from typing import Literal

from pydantic import BaseModel, Field

from api.runtime import Availability
from api.workspace_schemas import FilingIdentity


class ReportedEarningsEvent(BaseModel):
    id: str
    ticker: str
    company: str
    title: str
    date: CalendarDate = Field(description="Release date when verified; otherwise the explicitly labelled SEC filing date.")
    date_basis: Literal["release_date", "filing_date"]
    release_date: CalendarDate | None
    filing_date: CalendarDate
    fiscal_period: str | None
    release_time: str | None = None
    source: FilingIdentity
    chunk_id: int
    source_excerpt: str
    date_note: str
    can_read: bool = True


class ReportedEarningsOut(BaseModel):
    tickers: list[str]
    events: list[ReportedEarningsEvent] = Field(default_factory=list)
    source: str
    is_synthetic: bool
    availability: Availability
    checked_at: datetime
    coverage_note: str
    message: str
    missing_tickers: list[str] = Field(default_factory=list)
    more_available: bool = False
