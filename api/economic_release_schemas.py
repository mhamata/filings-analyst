"""Published economic readings are dated release snapshots, separate from schedules."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat

from api.runtime import Availability

ReleaseFamily = Literal["gdp", "personal_income"]
EstimateStage = Literal["advance", "second", "third", "monthly_release", "other"]
ChangeBasis = Literal["annualized_qoq", "mom", "yoy"]


class EconomicComparison(BaseModel):
    value: FiniteFloat
    period_label: str
    estimate_stage: str | None = None
    note: str


class EconomicReading(BaseModel):
    id: str
    label: str
    value: FiniteFloat | None = None
    unit: Literal["percent"] = "percent"
    change_basis: ChangeBasis
    seasonal_adjustment: Literal["seasonally_adjusted", "unspecified"] = "unspecified"
    prior_period: EconomicComparison | None = None
    prior_estimate: EconomicComparison | None = None
    source_excerpt: str
    reason: str | None = None


class EconomicRelease(BaseModel):
    id: str
    family: ReleaseFamily
    title: str
    published_at: datetime
    reference_period_label: str
    reference_period_start: date
    reference_period_end: date
    estimate_stage: EstimateStage
    vintage: Literal["release_snapshot"] = "release_snapshot"
    vintage_note: str
    is_latest_release: bool
    readings: list[EconomicReading]
    source_url: str
    retrieved_at: datetime
    source_updated_at: str | None = None
    notes: list[str] = Field(default_factory=list)


class EconomicReleasesOut(BaseModel):
    family: ReleaseFamily
    releases: list[EconomicRelease]
    source: str
    source_url: str | None
    is_synthetic: bool
    availability: Availability
    checked_at: datetime
    message: str
    coverage_note: str
    more_available: bool = False
    notes: list[str] = Field(default_factory=list)
