"""External headlines and filed company activity remain separate from answer evidence."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from api.runtime import Availability

ActivityKind = Literal["news", "events", "insiders"]


class NewsItem(BaseModel):
    id: str
    ticker: str
    title: str
    publisher: str
    published_at: datetime
    url: str | None
    source_tier: Literal["official", "press", "community"]
    category: Literal["company", "regulatory", "community"]
    classification_note: str
    related_tickers: list[str]


class FilingItem(BaseModel):
    code: str
    label: str


class ActivityEvent(BaseModel):
    id: str
    accession: str
    filing_date: date
    form: str
    title: str
    items: list[FilingItem]
    source_url: str | None
    can_read: bool


class InsiderOwner(BaseModel):
    name: str
    cik: str | None
    roles: list[str]
    officer_title: str | None


class InsiderTransaction(BaseModel):
    id: str
    accession: str
    form: str
    filing_date: date
    transaction_date: date | None
    owners: list[InsiderOwner]
    security_type: Literal["non_derivative", "derivative"]
    security_title: str | None
    code: str | None
    transaction_type: str
    shares: float | None = Field(ge=0)
    price: float | None = Field(ge=0)
    value: float | None = Field(ge=0)
    price_currency: str | None
    acquired_disposed: Literal["A", "D"] | None
    ownership: Literal["D", "I"] | None
    shares_after: float | None = Field(ge=0)
    exercise_price: float | None = Field(ge=0)
    underlying_security: str | None
    underlying_shares: float | None = Field(ge=0)
    footnotes: list[str]
    source_url: str | None
    source_fetched_at: datetime | None
    data_note: str


class ActivityOut(BaseModel):
    ticker: str
    kind: ActivityKind
    news: list[NewsItem] = Field(default_factory=list)
    events: list[ActivityEvent] = Field(default_factory=list)
    transactions: list[InsiderTransaction] = Field(default_factory=list)
    source: str
    source_url: str | None
    availability: Availability
    is_synthetic: bool
    message: str
    checked_at: datetime
    coverage_note: str
    more_available: bool = False
    filings_read: int = 0
