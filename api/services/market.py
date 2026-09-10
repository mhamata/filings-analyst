"""Delayed market data for the company console, ported from ``ui/market_data.py``.

Uses yfinance (unofficial Yahoo Finance client) when installed and reachable.
Display-only context for the reader: nothing here is ever passed into the
answer pipeline. Demo mode may serve a labelled synthetic quote; live mode
reports unavailable instead of substituting a price.

Caching keeps Yahoo traffic light regardless of how many browsers poll:
quotes and intraday charts at most once per ticker per 2 minutes, daily charts
once per ticker per range per hour, statistics and profile once per 30 minutes.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

from api.cache import cached

try:
    import yfinance as _yf
    HAVE_YFINANCE = True
except Exception:  # not installed or import-time failure
    HAVE_YFINANCE = False

# key -> (yfinance period, interval, intraday?)
RANGES: dict[str, tuple[str, str, bool]] = {
    "1D": ("1d", "5m", True),
    "5D": ("5d", "30m", True),
    "1M": ("1mo", "1d", False),
    "6M": ("6mo", "1d", False),
    "YTD": ("ytd", "1d", False),
    "1Y": ("1y", "1d", False),
    "5Y": ("5y", "1wk", False),
    "Max": ("max", "1mo", False),
}


def _closes(ticker: str, period: str, interval: str) -> list[dict] | None:
    try:
        history = _yf.Ticker(ticker).history(period=period, interval=interval)
        closes = history["Close"].dropna()
        if len(closes) < 2:
            return None
        points = []
        for stamp, price in closes.items():
            value = float(price)
            if not math.isfinite(value):
                continue
            moment = stamp.to_pydatetime()
            if moment.tzinfo is not None:
                moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
            points.append({"ts": moment.isoformat(timespec="minutes"), "price": value})
        return points if len(points) >= 2 else None
    except Exception:
        return None


@cached(ttl=120)
def _history_intraday(ticker: str, period: str, interval: str) -> list[dict] | None:
    return _closes(ticker, period, interval)


@cached(ttl=3600)
def _history_daily(ticker: str, period: str, interval: str) -> list[dict] | None:
    return _closes(ticker, period, interval)


def price_history(ticker: str, range_key: str) -> list[dict] | None:
    if not HAVE_YFINANCE or range_key not in RANGES:
        return None
    period, interval, intraday = RANGES[range_key]
    fetch = _history_intraday if intraday else _history_daily
    return fetch(ticker, period, interval)


def live_quote(ticker: str) -> dict | None:
    """Quote price, currency and observation time from the same bounded response."""
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,11}", ticker):
        return None
    try:
        # Reuse the chart cache's two-minute lifetime, single-flight reads,
        # four download slots and byte/time limits. A local import avoids the
        # chart service's existing dependency on this module's demo fixtures.
        from api.services import charts
        payload, retrieved_at, error = charts._intraday(ticker, "1D", "5m")
        results = (payload or {}).get("chart", {}).get("result") or []
        if error or (payload or {}).get("chart", {}).get("error") or len(results) != 1:
            return None
        return quote_from_metadata(results[0].get("meta") or {}, ticker, retrieved_at)
    except Exception:
        return None


def quote_from_metadata(metadata: dict, ticker: str, retrieved_at: datetime) -> dict | None:
    """Never assign USD or a bar timestamp when the quote source omits them."""
    symbol = metadata.get("symbol")
    if not isinstance(symbol, str) or symbol.upper().replace(".", "-") != ticker.upper().replace(".", "-"):
        return None
    observation = _raw_observation(metadata, ticker, retrieved_at)
    price = observation["price"]
    previous = metadata.get("previousClose")
    previous_close = _positive_number(previous if previous is not None else metadata.get("chartPreviousClose"))
    if price is None or previous_close is None or observation["currency"] is None:
        return None
    change, change_pct = price - previous_close, (price / previous_close - 1) * 100
    if not math.isfinite(change) or not math.isfinite(change_pct):
        return None
    return {"price": price, "previous_close": previous_close, "change": change, "change_pct": change_pct,
            "currency": observation["currency"], "observed_at": observation["observed_at"],
            "retrieved_at": observation["retrieved_at"], "live": True}


def _epoch_to_date(value) -> str | None:
    if _positive_number(value) is None:
        return None
    try:  # Yahoo date epochs are midnight UTC; local conversion shifts the day
        return datetime.fromtimestamp(int(value), tz=timezone.utc).strftime("%b %-d, %Y")
    except Exception:
        return None


def _humanize(value) -> str | None:
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except Exception:
        return None
    if not math.isfinite(value):
        return None
    for threshold, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= threshold:
            return f"{value / threshold:,.3f}{suffix}" if threshold == 1e12 else f"{value / threshold:,.2f}{suffix}"
    return f"{value:,.0f}"


def _positive_number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def _raw_observation(info: dict, ticker: str, retrieved_at: datetime) -> dict:
    """Preserve unrounded quote inputs and distinguish quote time from retrieval.

    Market capitalization has no separate provider timestamp. It is retained
    from the same quote-summary response, never reverse-parsed from display text.
    Currency case is significant (for example GBp versus GBP).
    """
    stamp = info.get("regularMarketTime")
    observed_at = None
    if _positive_number(stamp) is not None:
        try:
            observed = datetime.fromtimestamp(stamp, timezone.utc)
            if datetime(2000, 1, 1, tzinfo=timezone.utc) <= observed <= retrieved_at + timedelta(minutes=5):
                observed_at = observed.isoformat()
        except (ValueError, OverflowError, OSError):
            pass
    currency = info.get("currency")
    currency = currency if isinstance(currency, str) and re.fullmatch(r"[A-Za-z]{3}", currency) else None
    symbol = info.get("symbol")
    matches = symbol is None or isinstance(symbol, str) and symbol.upper().replace(".", "-") == ticker.upper().replace(".", "-")
    return {"price": _positive_number(info.get("regularMarketPrice")) if matches else None,
            "market_cap": _positive_number(info.get("marketCap")) if matches else None, "currency": currency,
            "observed_at": observed_at, "retrieved_at": retrieved_at.isoformat(),
            "source": "Yahoo Finance delayed quote summary",
            "source_url": f"https://finance.yahoo.com/quote/{ticker}/",
            "message": "Price time is the provider's regular-session quote time. Market cap comes from the same response but has no separate observation timestamp; prices may be delayed." if matches else "The returned provider quote symbol does not match the requested company; its market values are unavailable."}


@cached(ttl=1800)
def stats(ticker: str) -> dict | None:
    """Key statistics plus company profile from Yahoo's quote summary."""
    if not HAVE_YFINANCE:
        return None
    try:
        stock = _yf.Ticker(ticker)
        info = stock.info or {}
    except Exception:
        return None
    if not info:
        return None
    symbol = info.get("symbol")
    if not isinstance(symbol, str) or symbol.upper().replace(".", "-") != ticker.upper().replace(".", "-"):
        return None
    from api.services import market_context
    retrieved_at = datetime.now(timezone.utc)
    observation = _raw_observation(info, ticker, retrieved_at)

    def finite(key):
        value = info.get(key)
        return value if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) else None

    def fmt_price(key):
        value = finite(key)
        return f"{value:,.2f}" if value is not None else None

    def fmt_range(low_key, high_key):
        low, high = finite(low_key), finite(high_key)
        if low is not None and high is not None and 0 < low <= high:
            return f"{low:,.2f} - {high:,.2f}"
        return None

    bid, ask = finite("bid"), finite("ask")
    bid_size, ask_size = finite("bidSize"), finite("askSize")
    dividend_rate = finite("dividendRate")
    regular_price = market_context.number(info.get("regularMarketPrice"), positive=True)
    dividend = None
    if dividend_rate is not None and dividend_rate >= 0:
        # Yield units drift across yfinance versions; derive it like Yahoo does.
        if isinstance(regular_price, (int, float)) and regular_price:
            yield_percent = dividend_rate / regular_price * 100
            if math.isfinite(yield_percent):
                dividend = f"{dividend_rate:,.2f} ({yield_percent:,.2f}%)"
        else:
            dividend = f"{dividend_rate:,.2f}"

    # The old single earnings-date row discarded the end of estimated ranges.
    # A separate typed record now preserves both endpoints and estimate status.
    earnings = market_context.estimated_earnings(info, retrieved_at)

    rows = [
        ("Previous close", fmt_price("previousClose")),
        ("Open", fmt_price("open")),
        ("Bid", f"{bid:,.2f} x {bid_size:,.0f}" if isinstance(bid, (int, float)) and bid_size else fmt_price("bid")),
        ("Ask", f"{ask:,.2f} x {ask_size:,.0f}" if isinstance(ask, (int, float)) and ask_size else fmt_price("ask")),
        ("Day's range", fmt_range("dayLow", "dayHigh")),
        ("52 week range", fmt_range("fiftyTwoWeekLow", "fiftyTwoWeekHigh")),
        ("Volume", f"{finite('volume'):,.0f}" if market_context.number(info.get("volume")) is not None else None),
        ("Provider avg. volume (window unspecified)", f"{finite('averageVolume'):,.0f}" if market_context.number(info.get("averageVolume")) is not None else None),
        ("Market cap", _humanize(info.get("marketCap"))),
        ("Beta (provider methodology)", f"{finite('beta'):,.2f}" if finite("beta") is not None else None),
        ("PE ratio (TTM)", f"{finite('trailingPE'):,.2f}" if finite("trailingPE") is not None else None),
        ("EPS (TTM)", fmt_price("trailingEps")),
        ("Fwd dividend & yield", dividend),
        ("Ex-dividend date", _epoch_to_date(info.get("exDividendDate"))),
        # The full workspace excludes analyst forecasts and price targets.
        # Keep observed market context and filed research in this panel.
    ]

    short_date = market_context.observation_time(info.get("dateShortInterest"), retrieved_at)
    if short_date:
        dated = short_date.date().isoformat()
        shares_short = market_context.number(info.get("sharesShort"))
        short_float = market_context.number(info.get("shortPercentOfFloat"))
        if shares_short is not None:
            rows.append((f"Shares short · as of {dated}", f"{shares_short:,.0f}"))
        if short_float is not None and math.isfinite(short_float * 100):
            rows.append((f"Short interest / float · as of {dated}", f"{short_float * 100:,.2f}%"))

    after_hours = None
    post_price = market_context.number(info.get("postMarketPrice"), positive=True)
    if post_price is not None and regular_price:
        post_time = market_context.observation_time(info.get("postMarketTime"), retrieved_at)
        change_pct = (post_price / regular_price - 1) * 100
        if math.isfinite(change_pct):
            after_hours = {"price": post_price, "change_pct": change_pct, "observed_at": post_time.isoformat() if post_time else None}

    employees = market_context.number(info.get("fullTimeEmployees"))
    return {
        "observation": observation,
        "retrieved_at": retrieved_at,
        "quote_observed_at": observation["observed_at"],
        "currency": observation["currency"],
        "source_url": observation["source_url"],
        "earnings_estimate": earnings,
        "ranges": market_context.quote_ranges(info, observation["currency"]),
        "current_volume": market_context.number(info.get("regularMarketVolume") if info.get("regularMarketVolume") is not None else info.get("volume")),
        "rows": [{"label": label, "value": value} for label, value in rows if value],
        "after_hours": after_hours,
        "as_of": _epoch_to_date(info.get("regularMarketTime")),
        "exchange": info.get("fullExchangeName") or info.get("exchange"),
        "profile": {
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "employees": f"{employees:,.0f}" if isinstance(employees, (int, float)) else None,
            "website": info.get("website"),
            "summary": info.get("longBusinessSummary"),
        },
    }


def demo_quote(ticker: str) -> dict:
    """Deterministic synthetic quote so a card renders offline, labelled demo."""
    seed = sum(ord(ch) for ch in ticker)
    price = round(40 + (seed * 7.3) % 400, 2)
    change_pct = 2.4 * math.sin(seed * 1.3)
    previous_close = price / (1 + change_pct / 100)
    # Dollar change uses the same prior close as the percentage change.
    return {"price": price, "previous_close": previous_close,
            "change": price - previous_close, "change_pct": change_pct,
            "currency": "USD", "live": False}
