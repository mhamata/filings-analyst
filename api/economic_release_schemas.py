"""Published economic readings are dated release snapshots, separate from schedules."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from api.runtime import Availability

ReleaseFamily = Literal["gdp", "personal_income", "cpi", "jobless_claims", "employment", "retail_sales"]
EstimateStage = Literal["advance", "second", "third", "monthly_release", "weekly_release", "other"]
ChangeBasis = Literal["annualized_qoq", "mom", "yoy", "weekly_level", "four_week_average", "monthly_level", "monthly_total"]


class EconomicComparison(BaseModel):
    value: FiniteFloat
    period_label: str
    estimate_stage: str | None = None
    note: str


class EconomicReading(BaseModel):
    id: str
    label: str
    value: FiniteFloat | None = None
    unit: Literal["percent", "claims", "jobs", "USD"] = "percent"
    change_basis: ChangeBasis
    seasonal_adjustment: Literal["seasonally_adjusted", "not_seasonally_adjusted", "unspecified"] = "unspecified"
    prior_period: EconomicComparison | None = None
    prior_estimate: EconomicComparison | None = None
    prior_period_unrevised: EconomicComparison | None = None
    change_from_prior_period: FiniteFloat | None = None
    source_excerpt: str
    reason: str | None = None

    @model_validator(mode="after")
    def preserve_monthly_measure_units(self):
        # Payroll changes count jobs. An unemployment rate is a level,
        # not the percentage change in that count or a change in the rate.
        if self.unit == "jobs":
            values = [self.value, self.change_from_prior_period]
            values += [comparison.value for comparison in (
                self.prior_period, self.prior_estimate, self.prior_period_unrevised) if comparison]
            if self.change_basis != "mom" or any(value is not None and not float(value).is_integer() for value in values):
                raise ValueError("Monthly payroll changes require whole job counts.")
        if self.change_basis == "monthly_level" and self.unit != "percent":
            raise ValueError("A monthly unemployment rate level must use percent.")
        # Retail sales totals are nominal dollars for one month. Keep them
        # distinct from both monthly percentage changes and annualized totals.
        if (self.change_basis == "monthly_total") != (self.unit == "USD"):
            raise ValueError("Monthly sales totals require USD, separate from percentage changes.")
        if self.unit == "USD":
            totals = [self.value] + [comparison.value for comparison in (
                self.prior_period, self.prior_estimate, self.prior_period_unrevised) if comparison]
            if any(value is not None and (value < 0 or not float(value).is_integer()) for value in totals):
                raise ValueError("Monthly sales totals require nonnegative whole dollars.")
        return self


class EconomicRelease(BaseModel):
    id: str
    family: ReleaseFamily
    title: str
    published_at: datetime
    publication_basis: Literal["official_release", "feed_entry"] = "official_release"
    reference_period_label: str
    reference_period_basis: Literal["calendar_interval", "week_ending", "reference_month"] = "calendar_interval"
    # A publisher's feed can state a month without its year. Preserve the
    # literal label and leave exact boundaries absent instead of deriving them.
    reference_period_start: date | None = None
    reference_period_end: date | None = None
    estimate_stage: EstimateStage
    vintage: Literal["release_snapshot", "feed_snapshot"] = "release_snapshot"
    vintage_note: str
    is_latest_release: bool
    readings: list[EconomicReading]
    source_url: str
    release_url: str | None = None
    retrieved_at: datetime
    source_updated_at: str | None = None
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def preserve_publication_and_period_basis(self):
        # Feed summaries may omit the measured year. This exception must not
        # weaken the existing exact-period contract for dated release pages.
        weekly = self.reference_period_basis == "week_ending"
        monthly_reference = self.reference_period_basis == "reference_month"
        supported_monthly_reference = ((self.family in ("employment", "cpi") and self.estimate_stage == "monthly_release")
                                       or (self.family == "retail_sales" and self.estimate_stage == "advance"))
        if monthly_reference and (not supported_monthly_reference
                                  or self.reference_period_start is not None or self.reference_period_end is not None):
            raise ValueError("Survey reference months do not establish exact observation boundaries.")
        if weekly and (self.reference_period_start is not None or self.reference_period_end is None
                       or self.family != "jobless_claims" or self.estimate_stage != "weekly_release"
                       or self.publication_basis != "official_release"):
            raise ValueError("Weekly claims require an exact week-ending date and official weekly release.")
        if not weekly and not monthly_reference and self.publication_basis == "official_release" and (
            self.reference_period_start is None or self.reference_period_end is None
        ):
            raise ValueError("Dated release pages require both exact period boundaries.")
        if not weekly and (self.reference_period_start is None) != (self.reference_period_end is None):
            raise ValueError("A measured period must have both boundaries or neither.")
        if self.reference_period_start and self.reference_period_end < self.reference_period_start:
            raise ValueError("Measured period boundaries are reversed.")
        if (self.publication_basis == "feed_entry") != (self.vintage == "feed_snapshot"):
            raise ValueError("Feed publication and snapshot provenance must agree.")
        return self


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
