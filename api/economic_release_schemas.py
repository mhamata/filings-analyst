"""Published economic readings are dated release snapshots, separate from schedules."""
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from api.runtime import Availability

ReleaseFamily = Literal["gdp", "personal_income", "cpi", "jobless_claims", "employment", "retail_sales", "fomc", "housing_starts", "durable_goods"]
EstimateStage = Literal["advance", "second", "third", "monthly_release", "weekly_release", "policy_decision", "other"]
ChangeBasis = Literal["annualized_qoq", "mom", "yoy", "weekly_level", "four_week_average", "monthly_level", "monthly_total", "target_range", "annualized_monthly_level"]


class EconomicComparison(BaseModel):
    value: FiniteFloat
    upper_value: FiniteFloat | None = None
    source_url: str | None = None
    published_at: datetime | None = None
    period_label: str
    estimate_stage: str | None = None
    note: str

    @model_validator(mode="after")
    def preserve_comparison_range_and_source(self):
        if self.upper_value is not None and self.upper_value < self.value:
            raise ValueError("A comparison range cannot reverse its endpoints.")
        if (self.source_url is None) != (self.published_at is None):
            raise ValueError("A comparison's source link and publication clock must remain paired.")
        if self.published_at is not None and self.published_at.utcoffset() is None:
            raise ValueError("A comparison source requires a timezone-aware publication clock.")
        return self


class EconomicReading(BaseModel):
    id: str
    label: str
    value: FiniteFloat | None = None
    upper_value: FiniteFloat | None = None
    unit: Literal["percent", "claims", "jobs", "USD", "housing_units"] = "percent"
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
        comparisons = [value for value in (self.prior_period, self.prior_estimate, self.prior_period_unrevised) if value]
        if self.change_basis == "target_range":
            if (self.unit != "percent" or self.value is None or self.upper_value is None or self.upper_value < self.value
                    or any(value.upper_value is None for value in comparisons)
                    or self.prior_estimate is not None or self.prior_period_unrevised is not None
                    or self.change_from_prior_period is not None or self.seasonal_adjustment != "unspecified"):
                raise ValueError("A policy target range requires paired percent endpoints and a distinct prior decision.")
            if self.prior_period and (not self.prior_period.source_url or self.prior_period.published_at is None):
                raise ValueError("A prior policy range needs its own published statement identity.")
        elif self.upper_value is not None or any(value.upper_value is not None for value in comparisons):
            raise ValueError("Only target-range readings may contain upper endpoints.")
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
        # Retail sales and new orders are nominal dollars for one month. Keep them
        # distinct from both monthly percentage changes and annualized totals.
        if (self.change_basis == "monthly_total") != (self.unit == "USD"):
            raise ValueError("Monthly dollar totals require USD, separate from percentage changes.")
        if self.unit == "USD":
            totals = [self.value] + [comparison.value for comparison in (
                self.prior_period, self.prior_estimate, self.prior_period_unrevised) if comparison]
            if any(value is not None and (value < 0 or not float(value).is_integer()) for value in totals):
                raise ValueError("Monthly dollar totals require nonnegative whole dollars.")
        # A published housing rate estimates a full year's pace; it is not
        # the number of homes actually started in the reference month.
        if (self.change_basis == "annualized_monthly_level") != (self.unit == "housing_units"):
            raise ValueError("Annualized housing levels require their own housing-unit basis.")
        if self.unit == "housing_units":
            values = [self.value] + [comparison.value for comparison in comparisons]
            if (self.seasonal_adjustment != "seasonally_adjusted" or self.change_from_prior_period is not None
                    or any(value is not None and (value < 0 or not float(value).is_integer()) for value in values)):
                raise ValueError("Annualized housing rates require adjusted nonnegative whole units, separate from monthly changes.")
        return self


class EconomicRelease(BaseModel):
    id: str
    family: ReleaseFamily
    title: str
    published_at: datetime
    publication_basis: Literal["official_release", "feed_entry"] = "official_release"
    reference_period_label: str
    reference_period_basis: Literal["calendar_interval", "week_ending", "reference_month", "policy_decision"] = "calendar_interval"
    # A publisher's feed can state a month without its year. Preserve the
    # literal label and leave exact boundaries absent instead of deriving them.
    reference_period_start: date | None = None
    reference_period_end: date | None = None
    decision_date: date | None = None
    effective_date: date | None = None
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
        policy = self.reference_period_basis == "policy_decision"
        if policy or self.family == "fomc" or self.estimate_stage == "policy_decision":
            if (not policy or self.family != "fomc" or self.estimate_stage != "policy_decision"
                    or self.publication_basis != "official_release" or self.vintage != "release_snapshot"
                    or self.decision_date is None or self.reference_period_start is not None or self.reference_period_end is not None
                    or self.published_at.utcoffset() is None
                    or self.decision_date != self.published_at.astimezone(ZoneInfo("America/New_York")).date()
                    or self.effective_date is not None and self.effective_date < self.decision_date
                    or len(self.readings) != 1 or self.readings[0].change_basis != "target_range"):
                raise ValueError("FOMC ranges require an official dated policy decision, separate from measurement intervals.")
            prior = self.readings[0].prior_period
            if prior and prior.published_at >= self.published_at:
                raise ValueError("The prior policy statement must precede this decision.")
        elif self.decision_date is not None or self.effective_date is not None or any(value.change_basis == "target_range" for value in self.readings):
            raise ValueError("Policy dates and target ranges cannot relabel other economic series.")
        weekly = self.reference_period_basis == "week_ending"
        monthly_reference = self.reference_period_basis == "reference_month"
        # New Census series are dated monthly snapshots. Their publication
        # does not create survey boundaries or permit a feed substitution.
        if self.family in ("housing_starts", "durable_goods") and (
                not monthly_reference or self.publication_basis != "official_release"
                or self.estimate_stage != ("monthly_release" if self.family == "housing_starts" else "advance")):
            raise ValueError("Census housing and orders require their official monthly snapshot identity.")
        if self.family != "housing_starts" and any(value.unit == "housing_units" for value in self.readings):
            raise ValueError("Housing rates cannot relabel another release family.")
        supported_monthly_reference = ((self.family in ("employment", "cpi", "housing_starts") and self.estimate_stage == "monthly_release")
                                       or (self.family in ("retail_sales", "durable_goods") and self.estimate_stage == "advance"))
        if monthly_reference and (not supported_monthly_reference
                                  or self.reference_period_start is not None or self.reference_period_end is not None):
            raise ValueError("Survey reference months do not establish exact observation boundaries.")
        if weekly and (self.reference_period_start is not None or self.reference_period_end is None
                       or self.family != "jobless_claims" or self.estimate_stage != "weekly_release"
                       or self.publication_basis != "official_release"):
            raise ValueError("Weekly claims require an exact week-ending date and official weekly release.")
        if not weekly and not monthly_reference and not policy and self.publication_basis == "official_release" and (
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
