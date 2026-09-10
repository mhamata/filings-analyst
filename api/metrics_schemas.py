"""Filed metric series and market context retain separate source provenance."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from api.grid_schemas import GridEvidenceBundle
from api.runtime import Availability
from api.statement_coverage_schemas import StatementCoverage, validate_coverage_owner
from api.earnings_schemas import EarningsContext, EarningsScope, EarningsScopeBasis

MetricMode = Literal["quarterly", "ttm"]
MetricDisplay = Literal["amount", "percent", "multiple", "per_share", "shares"]


class MetricPoint(BaseModel):
    earnings_scope: EarningsScope | None = None
    earnings_scope_basis: EarningsScopeBasis | None = None
    earnings_context: EarningsContext | None = None
    value: FiniteFloat | None = None
    unit: str
    period_label: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    evidence_id: str | None = None
    kind: Literal["filed", "derived", "missing"] = "missing"
    reason: str | None = None


class MetricChange(BaseModel):
    value: FiniteFloat | None = None
    unit: Literal["ratio", "pp", "multiple"]
    evidence_id: str | None = None
    reason: str | None = None


class MetricPeer(BaseModel):
    ticker: str
    cik: int = Field(gt=0)
    snapshot_at: datetime
    value: FiniteFloat
    period_end: str
    evidence_id: str
    bundle: GridEvidenceBundle
    earnings_context: EarningsContext | None = None


class MetricPeerExclusion(BaseModel):
    ticker: str
    reason: str
    observation: MetricPeer | None = None


class MetricPeerStatus(BaseModel):
    ticker: str
    cik: int | None = Field(default=None, gt=0)
    status: Literal["available", "unavailable", "duplicate", "unassessed"]
    reason: str | None = None
    snapshot_at: datetime | None = None


class MetricMedian(BaseModel):
    value: FiniteFloat | None = None
    count: int
    convention: str
    members: list[MetricPeer]
    excluded: list[MetricPeerExclusion] = Field(default_factory=list)
    earnings_context: EarningsContext | None = None
    reason: str | None = None


class CompanyMetricRow(BaseModel):
    key: str
    label: str
    group: str
    definition: str
    display: MetricDisplay
    latest: MetricPoint
    prior: MetricPoint | None = None
    yoy: MetricChange
    history: list[MetricPoint]
    median: MetricMedian | None = None


class CompanyMetricsOut(BaseModel):
    statement_coverage: StatementCoverage | None = None
    ticker: str
    company: str
    cik: int = Field(gt=0)
    snapshot_at: datetime
    peer_reference_period_end: str | None
    mode: MetricMode
    rows: list[CompanyMetricRow]
    bundle: GridEvidenceBundle
    peer_tickers: list[str]
    peer_statuses: list[MetricPeerStatus]
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def coverage_retains_statement_owner(self):
        # Flattened metrics do not expose every statement's columns. The
        # validated Financials snapshot owns those dates, not one latest metric.
        validate_coverage_owner(self.statement_coverage, self.ticker, self.cik,
                                scopes={'income', 'balance', 'cash_flow'})
        return self


class MarketObservation(BaseModel):
    price: FiniteFloat | None = None
    market_cap: FiniteFloat | None = None
    currency: str | None = None
    observed_at: datetime | None = None
    retrieved_at: datetime | None = None
    source: str
    source_url: str | None = None
    message: str


class ValuationInput(BaseModel):
    label: str
    value: FiniteFloat | None = None
    unit: str
    source_kind: Literal["market", "filed", "derived"]
    evidence_id: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    observed_at: datetime | None = None
    source_url: str | None = None


class ValuationFigure(BaseModel):
    key: str
    label: str
    value: FiniteFloat | None = None
    display: Literal["multiple", "percent"]
    formula: str
    inputs: list[ValuationInput]
    reason: str | None = None


class PerformanceRow(BaseModel):
    label: str
    company_return: FiniteFloat | None = None
    benchmark_return: FiniteFloat | None = None
    relative_pp: FiniteFloat | None = None
    start_date: str | None = None
    end_date: str | None = None
    company_start: FiniteFloat | None = None
    company_end: FiniteFloat | None = None
    benchmark_start: FiniteFloat | None = None
    benchmark_end: FiniteFloat | None = None
    reason: str | None = None


class ValuationPerformanceOut(BaseModel):
    ticker: str
    market: MarketObservation
    valuations: list[ValuationFigure]
    performance: list[PerformanceRow]
    benchmark: str
    performance_source: str
    performance_source_url: str | None = None
    benchmark_source_url: str | None = None
    performance_as_of: datetime | None = None
    performance_retrieved_at: datetime | None = None
    benchmark_retrieved_at: datetime | None = None
    performance_note: str
    filing_bundle: GridEvidenceBundle
    is_synthetic: bool
    availability: Availability
    message: str
