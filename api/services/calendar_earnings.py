"""Provider-estimated earnings dates, separate from SEC financial context."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta, timezone

from api import runtime
from api.calendar_schemas import CalendarFeedStatus, EarningsEvent
from api.services import console
from api.services.calendar_cache import cached_calendar_read
from fa.present.safety import safe_https_url

EARNINGS_DEADLINE_SECONDS = 20
_worker_slots = threading.BoundedSemaphore(2)

# Stable identifiers are live search defaults, never financial/demo fixtures.
DEFAULT_COMPANIES = {
    "AAPL": "Apple Inc.", "MSFT": "Microsoft Corporation", "NVDA": "NVIDIA Corporation",
    "GOOGL": "Alphabet Inc.", "AMZN": "Amazon.com, Inc.", "META": "Meta Platforms, Inc.",
    "TSLA": "Tesla, Inc.", "NFLX": "Netflix, Inc.", "MU": "Micron Technology, Inc.",
    "F": "Ford Motor Company", "HOOD": "Robinhood Markets, Inc.",
}


@cached_calendar_read(lambda result: bool(result[0]) and all(row.get("ok") for row in result[0].values()) and not result[2], maxsize=64)
def fetch_earnings(tickers: tuple[str, ...]) -> tuple[dict[str, dict], datetime, bool]:
    """A subprocess deadline stops hidden retries while retaining finished rows."""
    checked_at = datetime.now(timezone.utc)
    if not _worker_slots.acquire(blocking=False):
        return {}, checked_at, False
    timed_out = False
    try:
        try:
            result = subprocess.run(
                [sys.executable, "-m", "api.services.calendar_earnings_worker", *tickers],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                timeout=EARNINGS_DEADLINE_SECONDS, check=False,
                # yfinance calendar converts epoch dates with fromtimestamp.
                # Pin the isolated process timezone so host locale cannot shift dates.
                env={**os.environ, "TZ": "UTC"},
            )
            output = result.stdout
        except subprocess.TimeoutExpired as error:
            timed_out = True
            output = error.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
        except OSError:
            return {}, checked_at, False
        rows = {}
        for line in output.splitlines():
            try:
                row = json.loads(line)
                if isinstance(row, dict) and row.get("ticker") in tickers:
                    rows[row["ticker"]] = row
            except (ValueError, TypeError):
                continue
        for ticker in tickers:
            rows.setdefault(ticker, {"ticker": ticker, "ok": False})
        return rows, checked_at, timed_out
    finally:
        _worker_slots.release()


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _financial_context(ticker: str) -> dict:
    if not runtime.runtime_status().live_ready:
        return {}
    try:
        context = console.overview(ticker)
    except (runtime.DataUnavailable, LookupError):
        return {}
    if context.get("is_synthetic") is not False:
        return {}
    provenance = context.get("metric_provenance") or {}
    revenue_source, eps_source = provenance.get("revenue"), provenance.get("eps")
    primary_source = revenue_source or eps_source
    if not primary_source:
        return {}
    period = primary_source.get("period")
    # Overview has legacy zero defaults and independently chosen metric periods.
    # Provenance distinguishes a filed zero from missing/mismatched figures.
    # The existing overview uses calendar quarters, which differ from fiscal
    # quarter names for issuers such as Micron. An exact end date is unambiguous.
    period_end = primary_source.get("period_end")
    cleaned = {"name": context.get("name"), "period": f"Quarter ended {period_end}" if period_end else period,
               "context_source_url": safe_https_url(primary_source.get("url")),
               "context_source_name": primary_source.get("source") or "SEC XBRL"}
    if revenue_source and revenue_source.get("period") == period:
        cleaned["revenue_b"] = context.get("revenue_b")
        if _has_comparable_revenue_history(ticker, period):
            cleaned["revenue_yoy"] = context.get("revenue_yoy")
    # EPS is not additive; legacy annual-minus-quarters EPS is not a filed quarter result.
    if (eps_source and not eps_source.get("derived") and eps_source.get("period") == period
            and eps_source.get("period_end") == period_end):
        cleaned["eps"] = context.get("eps")
    return cleaned


def _has_comparable_revenue_history(ticker: str, period: str) -> bool:
    """Use the existing exact YoY only when its five observations are consecutive."""
    try:
        points = console.metric_series(ticker, "revenue")[-5:]
    except (runtime.DataUnavailable, LookupError):
        return False
    if len(points) < 5 or points[-1].get("period") != period:
        return False
    quarters = []
    for point in points:
        match = re.fullmatch(r"Q([1-4]) (20\d{2})", point.get("period", ""))
        if not match:
            return False
        quarters.append(int(match[2]) * 4 + int(match[1]) - 1)
    return quarters == list(range(quarters[0], quarters[0] + 5)) and bool(points[0].get("value"))


def earnings_calendar(tickers: tuple[str, ...], today: date) -> tuple[list[EarningsEvent], CalendarFeedStatus]:
    if not tickers or len(tickers) > 20 or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,11}", ticker) for ticker in tickers):
        raise ValueError("Calendar requires 1 to 20 valid ticker symbols.")
    rows, checked_at, timed_out = fetch_earnings(tickers)
    events = []
    failed = []
    for ticker in tickers:
        row = rows.get(ticker, {})
        if not row.get("ok"):
            failed.append(ticker)
            continue
        try:
            dates = sorted({date.fromisoformat(value) for value in row.get("dates", [])})
        except (TypeError, ValueError):
            failed.append(ticker)
            continue
        if len(dates) > 2:
            # A historical date array is not a continuous upcoming date range.
            failed.append(ticker)
            continue
        if not dates or dates[-1] < today or dates[0] > today + timedelta(days=90):
            continue
        context = _financial_context(ticker)
        events.append(EarningsEvent(
            id=f"earnings-{ticker}-{dates[0].isoformat()}", ticker=ticker,
            company=context.get("name") or DEFAULT_COMPANIES.get(ticker, ticker),
            date=dates[0], date_end=dates[-1] if len(dates) > 1 else None,
            time="Time unannounced", fiscal_period="Period unannounced", status="expected",
            context_period=context.get("period"), revenue_b=_number(context.get("revenue_b")),
            revenue_yoy=_number(context.get("revenue_yoy")), eps=_number(context.get("eps")),
            growth_streak=None, new_risks=None, expected_filings=None,
            source_url=f"https://finance.yahoo.com/quote/{ticker}/", source_name="Yahoo Finance via yfinance",
            retrieved_at=checked_at,
            context_source_url=context.get("context_source_url"), context_source_name=context.get("context_source_name"),
            data_note=("Provider estimate; company confirmation, release time and fiscal period are not verified. "
                       "Financial context contains SEC figures only. No filing deadline is inferred."
                       + (" SEC financial context is unavailable." if not context else "")),
        ))
    if failed:
        availability = runtime.Availability.DEGRADED if len(failed) < len(tickers) else runtime.Availability.UNAVAILABLE
        message = f"Earnings dates unavailable for {', '.join(failed)}."
        if timed_out:
            message += " The provider request deadline was reached."
    else:
        availability = runtime.Availability.HEALTHY
        message = "Provider-estimated earnings dates; no company-confirmed dates or historical reports are supplied by this adapter."
    return sorted(events, key=lambda event: (event.date, event.ticker)), CalendarFeedStatus(
        id="yahoo-earnings", name="Yahoo Finance via yfinance", source_url="https://finance.yahoo.com/calendar/earnings/",
        availability=availability, event_count=len(events), checked_at=checked_at, message=message,
    )
