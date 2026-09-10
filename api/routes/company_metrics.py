"""Bounded company metric reads without invoking the answer pipeline."""
from fastapi import APIRouter, HTTPException, Path, Query

from api.metrics_schemas import CompanyMetricsOut, MetricMode, ValuationPerformanceOut
from api.schemas import TICKER_PATTERN
from api.services import company_metrics, documents

router = APIRouter(prefix="/api/companies", tags=["company metrics"])


@router.get("/{ticker}/metrics", response_model=CompanyMetricsOut)
def company_metric_rows(ticker: str = Path(pattern=TICKER_PATTERN, max_length=12),
                        mode: MetricMode = "quarterly", peers: str = Query(default="", max_length=259)) -> CompanyMetricsOut:
    symbols = list(dict.fromkeys(value.strip().upper() for value in peers.split(","))) if peers.strip() else []
    if len(symbols) > company_metrics.MAX_PEERS_PER_REQUEST or any(not documents.valid_ticker(symbol) for symbol in symbols):
        raise HTTPException(status_code=422, detail="Each comparison request accepts at most 20 valid peer symbols. Larger watchlists load in separate batches.")
    return company_metrics.metrics_view(ticker.upper(), mode, symbols)


@router.get("/{ticker}/valuation-performance", response_model=ValuationPerformanceOut)
def company_market_context(ticker: str = Path(pattern=TICKER_PATTERN, max_length=12)) -> ValuationPerformanceOut:
    return company_metrics.valuation_performance_view(ticker.upper())
