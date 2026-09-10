"""Finite, ordered OHLCV from Yahoo's chart endpoint, with bounded requests.

The close-only market endpoint remains unchanged. Prices are display context,
never answer evidence. Dividend adjustment scales every OHLC value by the
provider's adjusted-close/close ratio; volumes remain provider volumes.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from cachetools import TLRUCache, cached as cachetools_cached

from api import runtime
from api.cache import cached
from api.chart_schemas import ChartAdjustment, ChartInterval, ChartMarker, ChartOut, ChartRange, PriceBar
from api.services import documents, market
from fa.edgar_client import EdgarClient

RANGES = {"1D": "1d", "5D": "5d", "1M": "1mo", "3M": "3mo", "6M": "6mo",
          "YTD": "ytd", "1Y": "1y", "5Y": "5y", "MAX": "max"}
DEFAULT_INTERVALS = {"1D": "5m", "5D": "30m", "5Y": "1wk", "MAX": "1mo"}
MAX_BARS = 5000
MAX_RESPONSE_BYTES = 4_000_000
_FETCH_SLOTS = threading.BoundedSemaphore(4)
_BUSY_MESSAGE = "Price provider is busy. Please retry shortly."
ADJUSTMENT_NOTES = {
    "splits": "Provider OHLC adjusted for stock splits, excluding cash-dividend adjustment. Volume is as supplied by the provider.",
    "splits_and_dividends": "OHLC scaled by Yahoo adjusted-close/close for split and cash-dividend adjustment. Volume is unchanged; this is not a reinvested-dividend return calculation.",
}


def checked_options(ticker: str, range_key: str, interval: str | None, adjustment: str) -> tuple[str, str]:
    ticker = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,11}", ticker):
        raise ValueError("Choose a valid ticker symbol.")
    if range_key not in RANGES or adjustment not in ADJUSTMENT_NOTES:
        raise ValueError("Choose a supported range and adjustment policy.")
    interval = interval or DEFAULT_INTERVALS.get(range_key, "1d")
    allowed = {"5m", "30m"} if range_key in {"1D", "5D"} else {"1d", "1wk", "1mo"}
    if range_key == "MAX":
        allowed = {"1wk", "1mo"}
    if interval not in allowed:
        raise ValueError("That interval is not supported for the selected range.")
    if interval in {"5m", "30m"} and adjustment != "splits":
        raise ValueError("Intraday charts support split adjustment only.")
    return ticker, interval


def _fetch(ticker: str, range_key: str, interval: str) -> tuple[dict | None, datetime, str | None]:
    # Across concurrent users only four chart downloads may occupy sockets.
    if not _FETCH_SLOTS.acquire(blocking=False):
        return None, datetime.now(timezone.utc), _BUSY_MESSAGE
    try:
        return _download(ticker, range_key, interval)
    finally:
        _FETCH_SLOTS.release()


def _download(ticker: str, range_key: str, interval: str) -> tuple[dict | None, datetime, str | None]:
    checked_at = datetime.now(timezone.utc)
    started = time.monotonic()
    # Yahoo silently changes range=max monthly requests to quarterly bars.
    # Explicit dates preserve the requested interval, as in the installed client.
    period = ({"period1": int(checked_at.timestamp()) - 3_122_064_000,
               "period2": int(checked_at.timestamp())} if range_key == "MAX" else {"range": RANGES[range_key]})
    try:
        with requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
                          params={**period, "interval": interval,
                                  "includePrePost": "false", "events": "div,splits"},
                          headers={"User-Agent": "FilingsAnalyst/0.1 market-chart reader"},
                          timeout=(3, 8), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                return None, checked_at, f"Price provider unavailable (HTTP {response.status_code})."
            chunks = []
            size = 0
            for chunk in response.iter_content(16_384):
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES or time.monotonic() - started > 10:
                    return None, checked_at, "Price response exceeded the download limit."
                chunks.append(chunk)
            return json.loads(b"".join(chunks)), checked_at, None
    except (requests.RequestException, ValueError):
        return None, checked_at, "Price history could not be reached. Please retry."


def _cached_history(ttl: int, maxsize: int):
    # Source outages retry after 30 seconds. Local slot contention is not a
    # provider failure: an immediately expired result lets a real retry proceed
    # once sockets are free, while retaining single-flight successful reads.
    condition = threading.Condition()
    cache = TLRUCache(maxsize=maxsize, ttu=lambda _key, value, now:
        now if value[2] == _BUSY_MESSAGE else now + (30 if value[2] else ttl))
    def decorate(function):
        wrapped = cachetools_cached(cache=cache, lock=condition, condition=condition)(function)
        wrapped.clear = wrapped.cache_clear
        return wrapped
    return decorate


@_cached_history(ttl=120, maxsize=16)
def _intraday(ticker: str, range_key: str, interval: str):
    return _fetch(ticker, range_key, interval)


@_cached_history(ttl=3600, maxsize=32)
def _daily(ticker: str, range_key: str, interval: str):
    return _fetch(ticker, range_key, interval)


def _finite(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def parse_price_bars(payload: dict, ticker: str, interval: str, adjustment: str, *, max_rows: int = MAX_BARS) -> tuple[list[PriceBar], dict, int]:
    results = payload.get("chart", {}).get("result") or []
    if not results:
        raise ValueError("No OHLCV history was supplied for this symbol.")
    result = results[0]
    metadata = result.get("meta") or {}
    if metadata.get("symbol", "").upper() != ticker:
        raise ValueError("The price provider returned a different symbol.")
    if metadata.get("dataGranularity") != interval:
        raise ValueError("The price provider returned a different interval.")
    if not metadata.get("currency") or not metadata.get("exchangeTimezoneName"):
        raise ValueError("Price currency or exchange timezone is unavailable.")
    exchange = ZoneInfo(metadata["exchangeTimezoneName"])
    timestamps = result.get("timestamp") or []
    quotes = (result.get("indicators", {}).get("quote") or [{}])[0]
    adjusted = (result.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose", [])
    if adjustment == "splits_and_dividends" and len(adjusted) != len(timestamps):
        raise ValueError("The provider did not supply dividend-adjusted prices for this interval.")
    by_time = {}
    discarded = max(0, len(timestamps) - max_rows)
    for index in range(max(0, len(timestamps) - max_rows), len(timestamps)):
        try:
            stamp = _finite(timestamps[index])
            values = [_finite(quotes.get(key, [])[index]) for key in ("open", "high", "low", "close")]
            if stamp is None or any(value is None for value in values):
                raise ValueError("Missing price")
            opened, high, low, closed = values
            if low > min(opened, closed) or high < max(opened, closed) or low > high:
                raise ValueError("Inconsistent OHLC")
            ratio = 1.0
            if adjustment == "splits_and_dividends":
                adjusted_close = _finite(adjusted[index])
                if adjusted_close is None or closed <= 0 or adjusted_close <= 0:
                    raise ValueError("Missing adjustment")
                ratio = adjusted_close / closed
            moment = datetime.fromtimestamp(stamp, timezone.utc)
            volume_values = quotes.get("volume") or []
            volume = _finite(volume_values[index]) if index < len(volume_values) else None
            if volume is not None and volume < 0:
                volume = None
            bar = PriceBar(timestamp=moment, session_date=moment.astimezone(exchange).date(),
                           open=opened * ratio, high=high * ratio, low=low * ratio, close=closed * ratio, volume=volume)
            if any(not math.isfinite(value) for value in (bar.open, bar.high, bar.low, bar.close)):
                raise ValueError("Nonfinite adjusted price")
            if moment in by_time:
                discarded += 1
            by_time[moment] = bar
        except (ValueError, TypeError, IndexError, OverflowError, OSError):
            discarded += 1
    bars = sorted(by_time.values(), key=lambda bar: bar.timestamp)
    if not bars:
        raise ValueError("No complete, finite OHLCV bars were supplied.")
    return bars, metadata, discarded


def aggregate_price_bars(bars: list[PriceBar], interval: str) -> list[PriceBar]:
    """Adjust daily OHLC first, then aggregate calendar weeks or months.

    Scaling an entire month's OHLC by its final adjusted-close ratio is wrong
    when a dividend occurs within that month. Preserve each day's own ratio.
    """
    grouped = {}
    for bar in bars:
        key = bar.session_date.isocalendar()[:2] if interval == "1wk" else (bar.session_date.year, bar.session_date.month)
        grouped.setdefault(key, []).append(bar)
    return [PriceBar(timestamp=group[0].timestamp, session_date=group[0].session_date,
                     open=group[0].open, high=max(bar.high for bar in group), low=min(bar.low for bar in group),
                     close=group[-1].close,
                     volume=None if any(bar.volume is None for bar in group) else sum(bar.volume for bar in group))
            for group in grouped.values()]


@cached(ttl=300, maxsize=128)
def _filing_markers(ticker: str, start: date, end: date) -> tuple[list[ChartMarker], str]:
    if not runtime.runtime_status().live_ready:
        return [], "Filing markers are unavailable while the filing database is offline."
    try:
        with documents._connection() as connection:
            rows = documents._query(connection, f"""
                select f.accession, f.form, f.items, f.filing_date, f.primary_doc, f.cik,
                       (f.status='ingested' and exists(select 1 from documents d where d.accession=f.accession)) as can_read
                from filings f where f.cik = {documents._COMPANY_CIK}
                  and f.filing_date between %s and %s and f.form in ('10-K','10-Q','8-K','4')
                order by f.filing_date desc, f.accession desc limit 251
            """, (ticker, ticker, start, end))
    except runtime.DataUnavailable:
        return [], "Filing markers could not be read. Price history remains available."
    markers = []
    for row in rows[:250]:
        form = row["form"]
        if form == "8-K" and "2.02" not in (row.get("items") or ""):
            continue
        label = {"10-K": "K", "10-Q": "Q", "8-K": "E", "4": "4"}[form]
        url = EdgarClient.document_url(row["cik"], row["accession"], row["primary_doc"]) if row.get("primary_doc") else None
        markers.append(ChartMarker(id=row["accession"], accession=row["accession"], form=form,
                                   filing_date=row["filing_date"], label=label,
                                   title="Earnings 8-K · Item 2.02" if label == "E" else f"Filed {form}",
                                   source_url=url, can_read=bool(row["can_read"])))
    return markers, ("Markers use actual SEC filing dates, not release or trade execution times. "
                     "Only registered filings are covered; Form 4 may be absent."
                     + (" Limited to 250 latest filings." if len(rows) > 250 else ""))


def _demo_bars(ticker: str, range_key: str, interval: str) -> list[PriceBar]:
    exchange = ZoneInfo("America/New_York")
    days = []
    day = date(2026, 9, 4)
    count = {"1D": 1, "5D": 5, "1M": 23, "3M": 66, "6M": 132, "YTD": 178,
             "1Y": 264, "5Y": 1320, "MAX": 2640}[range_key]
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    days.reverse()
    seed = sum(map(ord, ticker))
    target = market.demo_quote(ticker)["price"]
    bars = []
    step = 5 if interval == "5m" else 30
    for day_index, day in enumerate(days):
        slots = range(0, 390, step) if interval in {"5m", "30m"} else (0,)
        for minute in slots:
            index = day_index + minute / 390
            close = target * math.exp((index - count + 1) * .0003 + .03 * math.sin(index / 6 + seed))
            opened = close * (1 + .006 * math.sin(index * 2 + seed))
            moment = datetime(day.year, day.month, day.day, 9, 30, tzinfo=exchange) + timedelta(minutes=minute)
            bars.append(PriceBar(timestamp=moment.astimezone(timezone.utc), session_date=day,
                                 open=opened, high=max(opened, close) * 1.004,
                                 low=min(opened, close) * .996, close=close,
                                 volume=float(500_000 + (seed * 7_931 + int(index * 1000) * 719) % 2_000_000)))
    if interval not in {"1wk", "1mo"}:
        return bars
    return aggregate_price_bars(bars, interval)


def chart_view(ticker: str, range_key: ChartRange = "6M", interval: ChartInterval | None = None,
               adjustment: ChartAdjustment = "splits") -> ChartOut:
    ticker, interval = checked_options(ticker, range_key, interval, adjustment)
    synthetic = runtime.runtime_status().effective_mode is runtime.AppMode.DEMO
    if synthetic:
        bars = _demo_bars(ticker, range_key, interval)
        return ChartOut(ticker=ticker, range=range_key, interval=interval, adjustment=adjustment,
                        adjustment_note="Synthetic sample prices; no real corporate actions are represented.",
                        bars=bars, currency="USD", exchange_timezone="America/New_York",
                        source="DEMO · SYNTHETIC", source_url=None, as_of=bars[-1].timestamp,
                        price_window_end=date(2026, 9, 4),
                        retrieved_at=datetime.now(timezone.utc), availability=runtime.Availability.HEALTHY,
                        is_synthetic=True, message="Synthetic OHLCV examples, not market prices or real trading sessions.",
                        marker_message="Real filing markers are not attached to synthetic price history.")
    # Daily aggregation also avoids the provider appending a quote snapshot as
    # a second monthly bar and preserves history omitted by its monthly feed.
    aggregate = interval in {"1wk", "1mo"}
    source_interval = "1d" if aggregate else interval
    payload, checked_at, error = (_intraday if interval in {"5m", "30m"} else _daily)(ticker, range_key, source_interval)
    bars, metadata, discarded = [], {}, 0
    marker_end = None
    if payload is not None:
        try:
            bars, metadata, discarded = parse_price_bars(payload, ticker, source_interval, adjustment,
                                                        max_rows=40_000 if aggregate else MAX_BARS)
            marker_end = bars[-1].session_date
            if aggregate:
                bars = aggregate_price_bars(bars, interval)
                discarded += max(0, len(bars) - MAX_BARS)
                bars = bars[-MAX_BARS:]
        except (ValueError, KeyError, TypeError, AttributeError) as exception:
            error = str(exception) if type(exception) is ValueError else "The price provider response could not be read."
    markers, marker_message = (_filing_markers(ticker, bars[0].session_date, marker_end or bars[-1].session_date)
                               if bars else ([], "Markers require an available price window."))
    return ChartOut(ticker=ticker, range=range_key, interval=interval, adjustment=adjustment,
                    adjustment_note=ADJUSTMENT_NOTES[adjustment] + (" Calendar-period OHLC is aggregated from individually adjusted daily bars; volume is summed and remains unknown if any daily volume is missing." if aggregate else ""), bars=bars,
                    currency=metadata.get("currency"), exchange_timezone=metadata.get("exchangeTimezoneName"),
                    source="Yahoo Finance · delayed market context", source_url=f"https://finance.yahoo.com/quote/{ticker}/history/",
                    as_of=bars[-1].timestamp if bars else None, retrieved_at=checked_at,
                    price_window_end=marker_end if bars else None,
                    availability=runtime.Availability.UNAVAILABLE if error else runtime.Availability.DEGRADED if discarded else runtime.Availability.HEALTHY,
                    is_synthetic=False, message=error or ("Provider OHLCV; real-time exchange entitlement is not asserted. "
                                                       "Missing sessions are not filled; the latest bar may still be incomplete."
                                                       + (" MAX requests up to 99 years of available provider history." if range_key == "MAX" else "")
                                                       + (f" {discarded} incomplete, duplicate or out-of-limit rows were excluded." if discarded else "")),
                    discarded_rows=discarded, markers=markers, marker_message=marker_message)
