"""Response models: the API contract the TypeScript types are generated from."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorBody(BaseModel):
    code: str
    message: str
    service: str | None = None


class ErrorOut(BaseModel):
    error: ErrorBody


class LiveOut(BaseModel):
    status: str = "ok"


class ReadinessOut(BaseModel):
    ready: bool
    code: str
    message: str
    warnings: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class RuntimeOut(BaseModel):
    mode: str
    requested_mode: str
    availability: str
    label: str
    detail: str
    is_synthetic: bool
    live_ready: bool
    require_user_key: bool
    question_limit: int
    can_ingest: bool
    web_enrich_default: bool
    watcher_enabled: bool


class CoverageOut(BaseModel):
    filings: int
    oldest: str
    newest: str
    years: float


class CompanyOut(BaseModel):
    ticker: str
    name: str
    cik: int | None
    ingested: bool
    indexed: bool
    coverage: CoverageOut | None
    examples: list[str]
    placeholder: str
    example_note: str | None
    can_ingest: bool
    is_synthetic: bool
    error: str | None = None


class OverviewOut(BaseModel):
    """The headline XBRL dashboard; extra keys carry metric provenance."""
    model_config = ConfigDict(extra="allow")

    ticker: str
    name: str
    source: str
    is_synthetic: bool
    period: str = ""
    filed_date: str | None = None
    revenue_b: float = 0.0
    revenue_yoy: float = 0.0
    net_income_b: float = 0.0
    net_income_yoy: float = 0.0
    eps: float = 0.0
    eps_yoy: float = 0.0
    gross_margin: float | None = None
    gross_margin_pp: float = 0.0


class MetricPoint(BaseModel):
    period: str
    value: float


class MetricSeriesOut(BaseModel):
    ticker: str
    metric: str
    points: list[MetricPoint]
    source: str
    is_synthetic: bool


class FilingsOut(BaseModel):
    filings: list[dict[str, Any]]
    source: str
    availability: str
    is_synthetic: bool
    message: str = ""


class QuoteOut(BaseModel):
    ticker: str
    price: float
    previous_close: float
    change: float
    change_pct: float
    currency: str
    live: bool
    is_synthetic: bool


class HistoryOut(BaseModel):
    ticker: str
    range: str
    points: list[dict[str, Any]]
    is_synthetic: bool


class StatsOut(BaseModel):
    ticker: str
    rows: list[dict[str, Any]] = Field(default_factory=list)
    after_hours: dict[str, Any] | None = None
    as_of: str | None = None
    exchange: str | None = None
    profile: dict[str, Any] = Field(default_factory=dict)
    is_synthetic: bool
