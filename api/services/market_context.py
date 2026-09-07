"""Source-aware quote extras; market context never enters filing answers."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def number(value, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value) if value > 0 or (not positive and value >= 0) else None


def observation_time(value, retrieved_at: datetime) -> datetime | None:
    if number(value, positive=True) is None:
        return None
    try:
        stamp = datetime.fromtimestamp(value, timezone.utc)
        return stamp if datetime(2000, 1, 1, tzinfo=timezone.utc) <= stamp <= retrieved_at + timedelta(minutes=5) else None
    except (ValueError, OverflowError, OSError):
        return None


def estimated_earnings(info: dict, retrieved_at: datetime) -> dict | None:
    """Preserve both range endpoints; an incomplete range is not a single date."""
    first, last = info.get("earningsTimestampStart"), info.get("earningsTimestampEnd")
    if first is None and last is None:
        first = last = info.get("earningsTimestamp")
    if number(first, positive=True) is None or number(last, positive=True) is None:
        return None
    try:
        start, end = (datetime.fromtimestamp(value, timezone.utc).date() for value in (first, last))
    except (ValueError, OverflowError, OSError):
        return None
    today = retrieved_at.date()
    if start > end or end < today or start > today + timedelta(days=90) or end > today + timedelta(days=90):
        return None
    return {"date": start.isoformat(), "date_end": end.isoformat() if end != start else None,
            "note": "Provider estimate from the statistics response. Company confirmation, release time and fiscal period are unverified. See Calendar for separately sourced announcements."}


def quote_ranges(info: dict, currency: str | None) -> list[dict]:
    value = number(info.get("regularMarketPrice"), positive=True)
    if value is None or currency is None:
        return []
    ranges = []
    for label, low_key, high_key in (("Day range", "dayLow", "dayHigh"), ("52-week range", "fiftyTwoWeekLow", "fiftyTwoWeekHigh")):
        low, high = number(info.get(low_key), positive=True), number(info.get(high_key), positive=True)
        if low is not None and high is not None and low <= high:
            ranges.append({"label": label, "low": low, "high": high, "value": value, "currency": currency})
    return ranges


def volume_context(ticker: str, observation: dict, current) -> dict:
    """Compare one quote session with twenty preceding supplied daily sessions.

    Today's running volume is never included in its own denominator. We do not
    claim a time-of-day-normalized comparison or fill missing daily volumes.
    """
    base = {"average": None, "current": number(current), "relative": None, "session_date": None,
            "from_date": None, "to_date": None, "sessions": 0,
            "history_retrieved_at": None, "history_source_url": None,
            "note": "Twenty complete prior daily observations and a dated quote are required for the volume comparison."}
    if not observation.get("observed_at"):
        return base
    from api.services import charts
    payload, history_retrieved_at, error = charts._daily(ticker, "3M", "1d")
    chart = payload.get("chart") if isinstance(payload, dict) else None
    if error or not isinstance(chart, dict) or chart.get("error"):
        return {**base, "note": "Daily volume history is unavailable. No provider average with an unknown window is substituted."}
    try:
        if len(payload.get("chart", {}).get("result") or []) != 1:
            return base
        bars, metadata, discarded = charts.parse_price_bars(payload, ticker, "1d", "splits")
        moment = datetime.fromisoformat(observation["observed_at"])
        if moment.tzinfo is None:
            return base
        session = moment.astimezone(ZoneInfo(metadata["exchangeTimezoneName"])).date()
        base["session_date"] = session.isoformat()
        prior = [bar for bar in bars if bar.session_date < session][-20:]
        if discarded or len(prior) != 20 or len({bar.session_date for bar in prior}) != 20 or any(bar.volume is None for bar in prior):
            return base
        average = math.fsum(bar.volume for bar in prior) / 20
        relative = base["current"] / average if average > 0 and base["current"] is not None else None
        if not math.isfinite(average) or relative is not None and not math.isfinite(relative):
            return base
        return {**base, "average": average, "relative": relative, "from_date": prior[0].session_date.isoformat(),
                "to_date": prior[-1].session_date.isoformat(), "sessions": 20,
                "history_retrieved_at": history_retrieved_at.isoformat(),
                "history_source_url": f"https://finance.yahoo.com/quote/{ticker}/history/",
                "note": "Quote-session volume divided by the average of the prior 20 supplied daily sessions. Current volume may be partial; the comparison is not adjusted for time of day. Missing market sessions are not inferred."}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return base


def demo_statistics(ticker: str) -> dict:
    """Offline examples retain the same synthetic quote and chart volumes."""
    from api.services import charts, market
    quote = market.demo_quote(ticker)
    bars = charts._demo_bars(ticker, "3M", "1d")
    prior, current = bars[-21:-1], bars[-1]
    average = math.fsum(bar.volume for bar in prior) / 20
    return {"exchange": "Synthetic example", "profile": {"summary": None}, "currency": "USD",
            "quote_observed_at": "2026-09-04T20:00:00Z", "retrieved_at": datetime.now(timezone.utc),
            "ranges": [{"label": label, "low": round(quote["price"] * low, 2), "high": round(quote["price"] * high, 2),
                        "value": quote["price"], "currency": "USD"}
                       for label, low, high in (("Day range", .98, 1.02), ("52-week range", .7, 1.3))],
            "volume_context": {"average": average, "current": current.volume, "relative": current.volume / average,
                               "session_date": current.session_date.isoformat(), "from_date": prior[0].session_date.isoformat(),
                               "to_date": prior[-1].session_date.isoformat(), "sessions": 20,
                               "note": "Fictional volume from the demo daily chart, compared with its prior 20 synthetic weekdays. These are not actual trading sessions."}}
