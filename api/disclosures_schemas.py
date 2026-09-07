"""As-reported disclosure versions keep their printed labels and source context."""
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat

from api.grid_schemas import GridEvidenceBundle
from api.runtime import Availability
from api.workspace_schemas import FilingIdentity


class DisclosurePeriod(BaseModel):
    header: str
    end: str | None = None
    months: int | None = None
    kind: Literal["duration", "instant", "unknown"] = "unknown"
    reason: str | None = None


class DisclosureCalculation(BaseModel):
    value: FiniteFloat | None = None
    unit: Literal["percent", "pp"] = "percent"
    evidence_id: str | None = None
    reason: str | None = None


class DisclosureCell(BaseModel):
    printed: str | None
    value: FiniteFloat | None = None
    unit: str | None = None
    evidence_id: str
    period_kind: Literal["duration", "instant", "unknown"] = "unknown"
    reason: str | None = None
    share: DisclosureCalculation = Field(default_factory=DisclosureCalculation)
    growth: DisclosureCalculation = Field(default_factory=DisclosureCalculation)


class DisclosureRow(BaseModel):
    label: str
    definition: str | None = None
    definition_evidence_id: str | None = None
    cells: list[DisclosureCell]


class DisclosureTable(BaseModel):
    id: str
    title: str
    category: Literal["segments", "operating_metrics"]
    filing: FilingIdentity
    periods: list[DisclosurePeriod]
    unit_text: str | None
    context: str
    layout_verified: bool
    raw_text: str
    rows: list[DisclosureRow]
    evidence_id: str
    bundle: GridEvidenceBundle
    notes: list[str]


class DisclosureVersion(BaseModel):
    accession: str
    form: str
    filing_date: str
    report_date: str | None
    tables: int
    message: str


class CompanyDisclosuresOut(BaseModel):
    ticker: str
    company: str
    versions: list[DisclosureVersion]
    tables: list[DisclosureTable]
    coverage: Literal["indexed_passages", "synthetic"]
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    notes: list[str]
