"""Exact source identities for the initial 10-K risk-heading comparison."""
from typing import Literal

from pydantic import BaseModel

from api.runtime import Availability
from api.workspace_schemas import FilingIdentity


class ChangeHeading(BaseModel):
    text: str
    accession: str
    document_id: int
    chunk_id: int
    item: str = "1A"
    source_url: str | None


class ChangeRow(BaseModel):
    id: str
    status: Literal["added", "removed", "reworded", "unchanged"]
    latest: ChangeHeading | None
    prior: ChangeHeading | None
    similarity: float | None = None


class ChangeCounts(BaseModel):
    added: int
    removed: int
    reworded: int
    unchanged: int
    latest_headings: int
    prior_headings: int


class ChangesOut(BaseModel):
    ticker: str
    form: Literal["10-K"] = "10-K"
    item: Literal["1A"] = "1A"
    latest: FilingIdentity | None
    prior: FilingIdentity | None
    comparison_available: bool
    reason: Literal["ready", "insufficient_filings", "missing_section", "no_headings", "limit_exceeded"]
    counts: ChangeCounts | None
    rows: list[ChangeRow]
    source: str
    is_synthetic: bool
    availability: Availability
    coverage: Literal["indexed_headings", "synthetic"]
    message: str
    method: str

