"""As-reported disclosure versions keep their printed labels and source context."""
from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator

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
    narrative_metrics: int = 0
    message: str


class DisclosureNarrativeMetric(BaseModel):
    """A printed operating measure keeps its own period and exact source."""

    id: str
    metric_key: Literal["meta_dap", "meta_ad_impressions_yoy", "meta_average_price_per_ad_yoy"]
    label: str
    filing: FilingIdentity
    printed: str
    value: FiniteFloat | None = None
    unit: str | None = None
    period_label: str
    period_basis: Literal["monthly_average", "quarterly_yoy", "annual_yoy", "unknown"]
    status: Literal["available", "unavailable"]
    reason: str | None = None
    source_quote: str
    evidence_id: str
    bundle: GridEvidenceBundle
    notes: list[str]

    @model_validator(mode="after")
    def normalized_contract(self):
        if self.status == "unavailable":
            if self.value is not None or not self.reason:
                raise ValueError("Unavailable narrative values require a reason and no normalized number.")
        elif self.value is None or self.period_basis == "unknown" or not self.period_label:
            raise ValueError("Available narrative values require a printed period and supported basis.")
        elif self.metric_key == "meta_dap":
            if self.unit != "people" or self.period_basis != "monthly_average" or self.value < 0 or not self.value.is_integer():
                raise ValueError("DAP is a nonnegative people estimate with a printed monthly-average basis.")
        elif self.unit != "percent" or self.period_basis not in {"quarterly_yoy", "annual_yoy"} or self.value < -100:
            raise ValueError("Advertising measures are printed quarterly or annual YoY percentages.")
        if self.filing.ticker != "META" or self.filing.cik != 1326801 or self.bundle.ticker != self.filing.ticker:
            raise ValueError("The narrative metric must retain its supported issuer and bundle identity.")
        roots = [citation for citation in self.bundle.citations if citation.n == self.evidence_id]
        if len(roots) != 1 or len({str(citation.n) for citation in self.bundle.citations}) != len(self.bundle.citations):
            raise ValueError("Narrative evidence must contain one unique root and unique source IDs.")
        root = roots[0]
        span = root.evidence_span or {}
        chunks = getattr(root, "chunk_ids", [])
        if (root.ticker != self.filing.ticker or root.cik != self.filing.cik or root.accession != self.filing.accession
                or getattr(root, "document_id", None) != self.filing.document_id or root.derived is True
                or span.get("kind") != "filing_text" or not chunks or len(set(chunks)) != len(chunks)
                or any(type(chunk) is not int or chunk <= 0 for chunk in chunks)
                or span.get("chunk_ids") != chunks):
            raise ValueError("Narrative evidence does not close to the exact filing, document and passage.")
        if (not self.source_quote or self.source_quote not in (root.snippet or "") or self.source_quote not in str(span.get("text", ""))
                or root.value != self.value or root.unit != self.unit or root.period_label != self.period_label
                or span.get("period_label") != self.period_label or span.get("period_basis") != self.period_basis
                or root.source_url != self.filing.source_url):
            raise ValueError("Narrative evidence must preserve its literal quote, value, unit and printed period.")
        return self


class CompanyDisclosuresOut(BaseModel):
    ticker: str
    company: str
    versions: list[DisclosureVersion]
    tables: list[DisclosureTable]
    narrative_metrics: list[DisclosureNarrativeMetric] = Field(default_factory=list)
    coverage: Literal["indexed_passages", "synthetic"]
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    notes: list[str]
