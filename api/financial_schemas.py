"""Financial statement cells retain the core engine's period and provenance."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from api.runtime import Availability
from api.schemas import Citation
from api.statement_coverage_schemas import StatementCoverage, validate_coverage_owner
from fa.statement_coverage import exact_date
from api.earnings_schemas import EarningsContext, EarningsScope, EarningsScopeBasis

StatementKind = Literal["income", "balance", "cash_flow"]


class FinancialPeriod(BaseModel):
    key: str
    kind: Literal["quarter", "annual", "ttm"]
    end: str
    start: str | None = None
    label: str


class FinancialSource(BaseModel):
    earnings_scope: EarningsScope | None = None
    earnings_scope_basis: EarningsScopeBasis | None = None
    concept: str | None = None
    value: FiniteFloat
    start: str = ""
    end: str
    form: str | None = None
    filed: str | None = None
    accession: str | None = None
    primary_doc: str | None = None


class FinancialCell(FinancialSource):
    unit: str
    frame: str | None = None
    evidence_id: str
    derived: bool = False
    derived_from: str | None = None
    derivation_sources: list[FinancialSource] = Field(default_factory=list)
    formula: str | None = None
    inputs: list[str] = Field(default_factory=list)
    source_url: str | None = None


class FinancialLine(BaseModel):
    key: str
    label: str
    unit: str
    kind: Literal["duration", "instant"]
    flow: str
    tagged: bool
    cells: dict[str, FinancialCell | None]
    missing_reasons: dict[str, str] = Field(default_factory=dict)


class FinancialStatement(BaseModel):
    statement: StatementKind
    label: str
    cik: int | None
    year_end_month: int = Field(ge=1, le=12)
    periods: list[FinancialPeriod]
    lines: list[FinancialLine]
    flags: dict[str, list[Any]]


class FinancialCalculation(BaseModel):
    earnings_scope: EarningsScope | None = None
    earnings_scope_basis: EarningsScopeBasis | None = None
    earnings_context: EarningsContext | None = None
    evidence_id: str
    key: str
    label: str
    kind: str
    value: FiniteFloat
    unit: str
    formula: str
    op: str
    inputs: list[str]
    period_key: str
    end: str
    start: str | None = None
    period_label: str
    line: str | None = None
    note: str | None = None
    display: str
    params: dict[str, Any] = Field(default_factory=dict)


class DisclosedRow(BaseModel):
    label: str
    cells: list[str | None]


class DisclosedTable(BaseModel):
    key: str
    scale: str
    columns: list[str]
    column_periods: list[str | None]
    rows: list[DisclosedRow]
    evidence_id: str
    accession: str
    form: str
    filed: str
    period_end: str


class FinancialsOut(BaseModel):
    statement_coverage: StatementCoverage | None = None
    ticker: str
    company: str
    cik: int | None
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    statements: list[FinancialStatement]
    calculations: list[FinancialCalculation]
    ttm_statements: list[FinancialStatement] = Field(default_factory=list)
    ttm_calculations: list[FinancialCalculation] = Field(default_factory=list)
    citations: list[Citation]
    disclosed_tables: list[DisclosedTable] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def coverage_matches_observed_tables(self):
        validate_coverage_owner(self.statement_coverage, self.ticker, self.cik,
            scopes={'income', 'balance', 'cash_flow'}, period_ends={
                table.statement: max((period.end for period in table.periods if exact_date(period.end)), default=None)
                for table in self.statements})
        return self
