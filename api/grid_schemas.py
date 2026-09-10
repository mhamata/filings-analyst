"""A fixed watchlist grid whose available cells carry their complete sources."""
from typing import Literal

from pydantic import BaseModel, FiniteFloat

from api.runtime import Availability
from api.schemas import Citation
from api.workspace_schemas import FilingIdentity

GridKey = Literal["revenue", "gross_margin", "net_cash_debt", "added_risk"]


class GridEvidenceBundle(BaseModel):
    id: str
    title: str
    ticker: str
    is_synthetic: bool
    citations: list[Citation]


class GridColumn(BaseModel):
    key: GridKey
    label: str


class GridCell(BaseModel):
    key: GridKey
    label: str
    status: Literal["available", "unavailable"]
    kind: Literal["filed", "derived", "passage", "missing"]
    value: FiniteFloat | None = None
    text: str | None = None
    unit: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    period_label: str | None = None
    reason: str | None = None
    note: str | None = None
    evidence_id: str | None = None
    bundle: GridEvidenceBundle | None = None
    prior_filing: FilingIdentity | None = None


class GridRow(BaseModel):
    ticker: str
    company: str
    cells: list[GridCell]


class GridOut(BaseModel):
    tickers: list[str]
    columns: list[GridColumn]
    rows: list[GridRow]
    source: str
    is_synthetic: bool
    availability: Availability
    message: str

