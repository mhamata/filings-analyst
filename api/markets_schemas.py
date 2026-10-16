"""Public market-data windows: every payload carries one Provenance block.

Numbers here are display context from free public publishers, never filing
evidence. ``stale`` marks a last-good read served while its publisher fails;
the window labels it and never presents it as current.
"""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from api.runtime import Availability


class SourceRef(BaseModel):
    id: str
    publisher: str
    name: str
    page_url: str
    terms_url: str
    # Verbatim notices the publisher's terms require next to its data.
    notices: list[str] = Field(default_factory=list)


class Provenance(BaseModel):
    sources: list[SourceRef]
    as_of: date | None
    retrieved_at: datetime | None
    units: str
    availability: Availability
    stale: bool = False
    # The newest observation date the payload holds when a read failed.
    last_good: date | None = None
    message: str
    is_synthetic: bool


class SeriesPoint(BaseModel):
    date: date
    value: float


MarketRange = Literal["1M", "3M", "1Y", "5Y", "MAX"]


class SeriesOut(BaseModel):
    """One dated series for a window's full chart."""
    id: str
    label: str
    units: str
    range: MarketRange
    # How the points were sampled when not one per observation.
    sampling: str | None = None
    points: list[SeriesPoint]
    provenance: Provenance


# GC · Treasury curve


class CurvePoint(BaseModel):
    tenor: str
    years: float
    yield_pct: float | None


class CurveSnapshot(BaseModel):
    label: Literal["Today", "1W", "1M", "1Y"]
    date: date
    points: list[CurvePoint]


class TenorRow(BaseModel):
    tenor: str
    years: float
    yield_pct: float | None
    change_1d_bp: float | None
    change_1w_bp: float | None
    change_1m_bp: float | None


class SpreadRow(BaseModel):
    id: Literal["2s10s", "3m10y"]
    label: str
    definition: str
    value_bp: float | None
    change_1d_bp: float | None
    change_1w_bp: float | None
    change_1m_bp: float | None


class CurveOut(BaseModel):
    curves: list[CurveSnapshot]
    tenors: list[TenorRow]
    spreads: list[SpreadRow]
    provenance: Provenance


class AuctionRow(BaseModel):
    auction_date: date
    issue_date: date | None
    security_type: str
    security_term: str
    cusip: str
    # Notes and bonds: high yield; bills: investment rate; TIPS: real yield;
    # FRNs: high discount margin (percent).
    rate_pct: float | None
    rate_kind: Literal["high yield", "investment rate", "real yield", "discount margin"]
    bid_to_cover: float | None
    offering_usd: float | None
    reopening: bool


class AuctionsOut(BaseModel):
    auctions: list[AuctionRow]
    provenance: Provenance


# ECST · rates and macro tiles


class RateTile(BaseModel):
    id: str
    label: str
    definition: str
    publisher: str
    series: str
    value: float | None
    # Only the target-range tile has a lower bound.
    value_low: float | None = None
    units: Literal["%", "K"]
    change: float | None
    change_units: Literal["bp", "pp", "K"]
    change_basis: str
    period: str
    as_of: date | None
    preliminary: bool = False
    spark: list[float]
    source_url: str
    availability: Availability
    stale: bool = False
    message: str


class RatesOut(BaseModel):
    tiles: list[RateTile]
    provenance: Provenance


# FXC · FX cross rates


class FxCell(BaseModel):
    base: str
    quote: str
    rate: float | None
    change_1d_pct: float | None
    change_1m_pct: float | None


class FxOut(BaseModel):
    currencies: list[str]
    date: date | None
    prior_date: date | None
    month_date: date | None
    cells: list[FxCell]
    provenance: Provenance


# COT · futures positioning


class CotGroup(BaseModel):
    id: str
    label: str
    category: Literal["non-commercial", "managed money"]


class CotRow(BaseModel):
    code: str
    label: str
    market: str
    group: str
    # Legacy report: non-commercial traders; Disaggregated: managed money.
    category: Literal["non-commercial", "managed money"]
    report_date: date | None
    # Contracts: reported long minus reported short, spreads excluded.
    net: int | None
    change_1w: int | None
    net_pct_oi: float | None
    # Share of the weekly readings in the 3 years to report_date (included)
    # at or below the latest net; withheld when the history is short.
    percentile_3y: int | None
    low_3y: int | None
    high_3y: int | None
    weeks_3y: int
    long: int | None
    short: int | None
    open_interest: int | None


class CotOut(BaseModel):
    group: str
    groups: list[CotGroup]
    report_date: date | None
    rows: list[CotRow]
    provenance: Provenance


# NRG · energy (EIA)


class EnergyRow(BaseModel):
    id: str
    label: str
    definition: str
    series: str
    kind: Literal["stocks", "production"]
    units: Literal["M bbl", "K b/d"]
    week_ending: date | None
    value: float | None
    change_1w: float | None
    # Same week in each of the five prior years (current year excluded).
    avg_5y: float | None
    low_5y: float | None
    high_5y: float | None
    vs_avg_pct: float | None
    range_years: str | None


class EnergyOut(BaseModel):
    week_ending: date | None
    # The EIA release that published week_ending, when it could be read.
    release_date: date | None
    rows: list[EnergyRow]
    provenance: Provenance


class BandPoint(BaseModel):
    date: date
    value: float
    low: float | None
    high: float | None
    avg: float | None


class BandSeriesOut(BaseModel):
    """A weekly series with its 5-year range at each week."""
    id: str
    label: str
    units: str
    range: MarketRange
    points: list[BandPoint]
    provenance: Provenance
