"""Delayed market context for the console. Display only; never an answer input.

Demo mode serves a labelled synthetic quote and never contacts Yahoo, so the
test suite and demo deployments generate no market-data traffic.
"""
from __future__ import annotations

import math

from fastapi import APIRouter, HTTPException, Query

from api import runtime
from api.services import market
from api.schemas import HistoryOut, QuoteOut, StatsOut

router = APIRouter(prefix="/api/market", tags=["market"])


def _demo_history(ticker: str, range_key: str) -> list[dict]:
    quote = market.demo_quote(ticker)
    count = 40
    return [{"ts": f"point-{index:02d}", "price": round(quote["previous_close"]
             * (1 + 0.02 * math.sin(index / 5 + len(ticker)) + (quote["change_pct"] / 100) * index / count), 2)}
            for index in range(count)]


@router.get("/{ticker}/quote", response_model=QuoteOut)
def quote(ticker: str) -> QuoteOut:
    ticker = ticker.upper()
    if runtime.runtime_status().is_synthetic:
        return QuoteOut(ticker=ticker, is_synthetic=True, **market.demo_quote(ticker))
    live = market.live_quote(ticker)
    if live is None:
        raise HTTPException(status_code=503, detail={"error": {"code": "unavailable", "service": "market data",
                                                               "message": "Market quote unavailable; no synthetic quote substituted."}})
    return QuoteOut(ticker=ticker, is_synthetic=False, **live)


@router.get("/{ticker}/history", response_model=HistoryOut)
def history(ticker: str, range: str = Query(default="1M", pattern="^(1D|5D|1M|6M|YTD|1Y|5Y|Max)$")) -> HistoryOut:
    ticker = ticker.upper()
    if runtime.runtime_status().is_synthetic:
        return HistoryOut(ticker=ticker, range=range, points=_demo_history(ticker, range), is_synthetic=True)
    points = market.price_history(ticker, range)
    if points is None:
        raise HTTPException(status_code=503, detail={"error": {"code": "unavailable", "service": "market data",
                                                               "message": "Chart unavailable for this range."}})
    return HistoryOut(ticker=ticker, range=range, points=points, is_synthetic=False)


@router.get("/{ticker}/stats", response_model=StatsOut)
def stats(ticker: str) -> StatsOut:
    ticker = ticker.upper()
    if runtime.runtime_status().is_synthetic:
        from api.services import market_context
        return StatsOut(ticker=ticker, is_synthetic=True, **market_context.demo_statistics(ticker))
    details = market.stats(ticker)
    if details is None:
        raise HTTPException(status_code=503, detail={"error": {"code": "unavailable", "service": "market data",
                                                               "message": "Key statistics unavailable."}})
    from api.services import market_context
    details = {**details, "volume_context": market_context.volume_context(ticker, details.get("observation") or {}, details.get("current_volume"))}
    return StatsOut(ticker=ticker, is_synthetic=False, **details)
