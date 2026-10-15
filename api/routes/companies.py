"""Company console reads: summary, XBRL overview, metric history, EDGAR filings."""
from __future__ import annotations

from fastapi import APIRouter

from api.coverage_schemas import CompanyCoverageOut
from api.services import console, coverage
from api.schemas import CompanyOut, FilingsOut, MetricSeriesOut, OverviewOut

router = APIRouter(prefix="/api/companies", tags=["companies"])


@router.get("/ingested", response_model=list[str])
def ingested() -> list[str]:
    return sorted(console.ingested_tickers())


@router.get("/{ticker}", response_model=CompanyOut)
def company(ticker: str) -> CompanyOut:
    return CompanyOut(**console.company_summary(ticker))


@router.get("/{ticker}/overview", response_model=OverviewOut)
def overview(ticker: str) -> OverviewOut:
    return OverviewOut(**console.overview(ticker.upper()))


@router.get("/{ticker}/metrics/{metric}", response_model=MetricSeriesOut)
def metrics(ticker: str, metric: str) -> MetricSeriesOut:
    points = console.metric_series(ticker.upper(), metric)
    synthetic = console.runtime.runtime_status().is_synthetic
    return MetricSeriesOut(ticker=ticker.upper(), metric=metric, points=points,
                          source="SYNTHETIC EXAMPLE" if synthetic else "SEC XBRL",
                          is_synthetic=synthetic)


@router.get("/{ticker}/filings", response_model=FilingsOut)
def filings(ticker: str) -> FilingsOut:
    result = console.filings_for(ticker.upper())
    return FilingsOut(filings=result.filings, source=result.source,
                      availability=result.availability.value,
                      is_synthetic=result.is_synthetic, message=result.message)


@router.get("/{ticker}/coverage", response_model=CompanyCoverageOut)
def company_coverage(ticker: str) -> CompanyCoverageOut:
    """What this product's sources hold for the issuer, per period and source.

    Read-only: no database writes and no SEC request. Unknown ticker: 404."""
    return coverage.company_coverage(ticker)
