"""Typed calendar data with provenance separate from filing-database health."""
from __future__ import annotations

from datetime import date as CalendarDate, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from api.runtime import Availability
from api.workspace_schemas import FilingIdentity

EarningsTime = Literal["Before open", "After close", "Reported", "Time unannounced"]
EarningsStatus = Literal["confirmed", "expected", "reported"]


class CalendarFactSource(BaseModel):
    id: str
    concept: str | None
    value: FiniteFloat | None
    unit: str
    period_start: str
    period_end: str
    filed_date: str
    form: str | None
    accession: str
    source_url: str


class CalendarDerivation(BaseModel):
    id: str
    concept: str | None
    value: FiniteFloat
    unit: str
    period_start: str
    period_end: str
    derived: Literal[True] = True
    derived_from: str | None
    op: Literal["subtract"]
    formula: str
    inputs: list[str] = Field(max_length=8)


class CalendarMetricEvidence(BaseModel):
    metric: Literal["revenue", "eps", "revenue_yoy", "growth_streak"]
    period: str
    period_end: str
    unit: str
    formula: str | None
    derived: bool
    sources: list[CalendarFactSource] = Field(max_length=64)
    derivations: list[CalendarDerivation] = Field(default_factory=list, max_length=32)
    root_inputs: list[str] = Field(default_factory=list, max_length=32)


class EarningsDateEstimate(BaseModel):
    date: CalendarDate
    date_end: CalendarDate | None = None
    source_url: str | None
    source_name: str | None
    retrieved_at: datetime | None


class EarningsAnnouncement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_kind: Literal["indexed_sec"] = "indexed_sec"
    source: FilingIdentity
    chunk_id: int = Field(gt=0)
    source_excerpt: str = Field(max_length=1400)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$", description="SHA-256 of the exact inspected indexed passage.")
    release_date: CalendarDate
    release_session: Literal["Before open", "After close", "Time unannounced"]
    fiscal_period: str | None
    checked_at: datetime
    date_note: str


class CompanyAnnouncementSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str
    company: str
    article_url: str
    index_url: str
    press_release_id: str
    headline: str
    published_date: CalendarDate
    raw_publication_time: str
    publication_timezone_note: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$", description="SHA-256 of the inspected decoded article HTML.")
    index_sha256: str = Field(pattern=r"^[a-f0-9]{64}$", description="SHA-256 of the inspected decoded index JSON.")
    source_excerpt: str = Field(max_length=2500)


class CompanyEarningsAnnouncement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_kind: Literal["company_ir"] = "company_ir"
    source: CompanyAnnouncementSource
    release_date: CalendarDate
    release_session: Literal["Before open", "After close", "Time unannounced"]
    fiscal_period: str | None
    checked_at: datetime
    date_note: str


class EarningsEvent(BaseModel):
    id: str
    ticker: str
    company: str
    date: CalendarDate
    time: EarningsTime
    fiscal_period: str
    context_period: str | None = Field(description="Quarter described by revenue and EPS context; may differ from the scheduled fiscal period.")
    status: EarningsStatus
    revenue_b: float | None = Field(description="Latest quarter revenue in US$ billions; not a forecast.")
    revenue_yoy: float | None = Field(description="Latest quarter revenue growth as a fraction; 0.1 means 10%.")
    eps: float | None
    growth_streak: int | None = Field(ge=0, description="Consecutive quarters with positive revenue growth y/y.")
    new_risks: int | None = Field(ge=0, description="Null until risk-change data is available.")
    expected_filings: str | None
    source_url: str | None
    source_name: str | None = None
    retrieved_at: datetime | None = None
    data_note: str | None = None
    date_end: CalendarDate | None = Field(default=None, description="Last possible date when the provider publishes an earnings-date range.")
    context_source_url: str | None = None
    context_source_name: str | None = None
    context_evidence: list[CalendarMetricEvidence] = Field(default_factory=list, max_length=4)
    growth_streak_basis: Literal["exact", "at_least", "unavailable"] = "unavailable"
    growth_streak_note: str | None = None
    announcement: EarningsAnnouncement | CompanyEarningsAnnouncement | None = Field(default=None, discriminator="source_kind")
    provider_estimate: EarningsDateEstimate | None = None


class EconomicEvent(BaseModel):
    id: str
    date: CalendarDate
    time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    title: str
    agency: str
    importance: Literal["high", "medium", "low"]
    previous: str | None
    description: str
    topic: str
    exposed_tickers: list[str]
    source_url: str | None
    source_name: str | None = None
    retrieved_at: datetime | None = None
    data_note: str | None = None
    importance_basis: Literal["editorial"] = "editorial"
    previous_reason: str | None = None
    actual: str | None = None
    actual_reason: str | None = None


class CalendarFeedStatus(BaseModel):
    id: str
    name: str
    source_url: str
    availability: Availability
    event_count: int = Field(ge=0)
    checked_at: datetime
    message: str
    source_updated_at: str | None = None
    confirmation_conflicts: list[str] = Field(default_factory=list, max_length=20,
        description="Selected companies with a sourced changed or conflicting upcoming announcement, distinct from missing data or source outages.")


class CalendarOut(BaseModel):
    earnings: list[EarningsEvent]
    economic: list[EconomicEvent]
    source: str
    availability: Availability
    is_synthetic: bool
    message: str
    as_of: CalendarDate = Field(description="The demo reference date, or live response date; not a feed verification timestamp.")
    timezone: Literal["America/New_York"] = "America/New_York"
    feeds: list[CalendarFeedStatus] = Field(default_factory=list)
    coverage_start: CalendarDate | None = None
    coverage_end: CalendarDate | None = None
