"""Ownership disclosure qualifiers and capital-return evidence stay attached."""
from datetime import date, datetime

from pydantic import BaseModel, Field, FiniteFloat

from api.runtime import Availability
from api.schemas import Citation


class OwnershipMetric(BaseModel):
    id: str
    label: str
    value: FiniteFloat | None = None
    display_value: str | None = None
    unit: str
    period_label: str | None = None
    period_end: date | None = None
    evidence_id: str | None = None
    reason: str | None = None


class OwnershipDisclosure(BaseModel):
    id: str
    title: str
    form: str
    accession: str
    filed: date
    source_url: str | None
    source_fetched_at: datetime
    as_of_text: str
    currency: str | None = None
    rows: list[list[str]]
    colspans: list[list[int]] = Field(default_factory=list)
    rowspans: list[list[int]] = Field(default_factory=list)
    header_cells: list[list[bool]] = Field(default_factory=list)
    context: str
    footnotes: str
    can_read: bool
    limited: bool = False


class DisclosedHolder(BaseModel):
    id: str
    disclosure_id: str
    row_index: int = Field(ge=0)
    holder_name_as_printed: str
    share_class_as_printed: str | None = None
    interest_label_as_printed: str
    shares_as_printed: str | None = None
    ownership_as_printed: str | None = None
    footnote_markers: list[str] = Field(default_factory=list)
    observation_text: str | None = None


class OwnershipOut(BaseModel):
    ticker: str
    company: str
    cik: int | None
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    checked_at: datetime
    metrics: list[OwnershipMetric]
    disclosures: list[OwnershipDisclosure] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    holders: list[DisclosedHolder] = Field(default_factory=list, max_length=25)
    holder_notes: list[str] = Field(default_factory=list)
