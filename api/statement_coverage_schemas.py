"""An additive observed-period disclosure, independent of query availability."""
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from fa.statement_coverage import build_statement_coverage, exact_date

class IndexedStatementOriginal(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    accession: str = Field(pattern=r'^\d{10}-\d{2}-\d{6}$', min_length=20, max_length=20)
    form: Literal['10-K', '10-Q']
    report_date: str | None
    filed: str | None

class StatementCoveragePeriod(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    scope: Literal['income', 'balance', 'cash_flow', 'headline']
    latest_period_end: str | None
    newer_indexed_accessions: list[str] = Field(max_length=2)

class StatementCoverage(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    schema_version: Literal[1] = 1
    ticker: str = Field(min_length=1, max_length=12)
    cik: int = Field(gt=0, strict=True)
    checked_at: datetime
    indexed_originals: list[IndexedStatementOriginal] = Field(max_length=2)
    periods: list[StatementCoveragePeriod] = Field(min_length=1, max_length=4)
    status: Literal['indexed_ahead', 'no_observed_gap', 'unassessed']
    note: str

    @model_validator(mode='after')
    def coherent_comparison(self):
        if len({row.scope for row in self.periods}) != len(self.periods):
            raise ValueError('Coverage scopes must be distinct.')
        for value in [row.latest_period_end for row in self.periods] + [value for row in self.indexed_originals for value in (row.report_date, row.filed)]:
            if value is not None and exact_date(value) is None:
                raise ValueError('Coverage dates must be exact known calendar dates or null.')
        expected = build_statement_coverage(self.ticker, self.cik,
            {row.scope: row.latest_period_end for row in self.periods},
            [row.model_dump() for row in self.indexed_originals], checked_at=self.checked_at)
        if self.status != expected['status'] or self.note != expected['note'] or [row.model_dump() for row in self.periods] != expected['periods']:
            raise ValueError('Coverage status and filing references must match their observed dates.')
        return self


def validate_coverage_owner(coverage: StatementCoverage | None, ticker: str, cik: int | None,
                            *, scopes: set[str], period_ends: dict | None = None) -> None:
    """Bind a coverage observation to the response that actually owns it."""
    if coverage is None:
        return
    if coverage.ticker != ticker or coverage.cik != cik or any(row.scope not in scopes for row in coverage.periods):
        raise ValueError('Financial coverage must retain the response issuer and scope.')
    if period_ends is not None and {row.scope: row.latest_period_end for row in coverage.periods} != period_ends:
        raise ValueError('Financial coverage must retain each observed statement period.')
