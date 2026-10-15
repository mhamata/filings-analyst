"""Per-company source coverage (GET /api/companies/{ticker}/coverage).

The cells, classes and rules are those of the published coverage matrix
(fa/coverage.py, scripts/coverage_matrix.py); this is one company's row in a
compact shape. Every value is computed on the server; clients only display it.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CoverageClass = Literal["supported", "unsupported", "unavailable", "stale", "conflicting", "unassessed"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class CoverageCounts(_Model):
    supported: int
    unsupported: int
    unavailable: int
    stale: int
    conflicting: int
    unassessed: int


class CoverageCell(_Model):
    source: str
    label: str
    cls: CoverageClass = Field(alias="class")
    rule: str
    reason: str


class CoverageGap(_Model):
    source: str
    label: str
    cls: CoverageClass = Field(alias="class")
    rule: str
    reason: str
    period_key: str | None
    period_label: str | None
    end: str | None
    as_of: str | None


class CoverageReport(_Model):
    accession: str
    form: str
    filing_date: str | None
    acceptance: str | None


class CoveragePeriod(_Model):
    key: str
    kind: Literal["quarter", "annual"]
    end: str
    label: str
    observed: bool
    post_cutoff: bool
    report: CoverageReport | None
    cells: list[CoverageCell]


class CoverageWithheld(_Model):
    period_key: str
    period_label: str | None
    end: str | None
    what: str
    rule: str
    reason: str


class CoverageFiling(_Model):
    accession: str
    form: str
    filing_date: str | None
    report_date: str | None
    period_key: str | None
    state: Literal["indexed", "not_indexed"]
    reason: str


class CoverageCalendar(_Model):
    status: Literal["cached", "unavailable"]
    fetched_at: str | None
    reason: str | None


class CoverageAsOf(_Model):
    today: str
    corpus_cutoff_acceptance: str | None
    corpus_max_filing_date: str | None
    periodic_facts_max_filed: str | None
    submissions_fetched_at: str | None


class CompanyCoverageOut(_Model):
    schema_version: Literal[1] = 1
    ticker: str
    availability: Literal["assessed", "unavailable"]
    message: str
    is_synthetic: bool
    cik: int | None = None
    name: str | None = None
    fiscal_year_end: str | None = None
    calendar: CoverageCalendar | None = None
    as_of: CoverageAsOf | None = None
    counts: CoverageCounts | None = None
    post_cutoff_counts: CoverageCounts | None = None
    gap_total: int = 0
    gaps: list[CoverageGap] = []
    withheld: list[CoverageWithheld] = []
    periods: list[CoveragePeriod] = []
    company_sources: list[CoverageCell] = []
    filings: list[CoverageFiling] = []
    corpus_forms: list[str] = []
    rules: dict[str, str] = {}
    analysis_error: str | None = None
