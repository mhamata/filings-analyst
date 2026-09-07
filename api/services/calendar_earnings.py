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
from api.services import console, calendar_context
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
    # Every displayed metric keeps its own inputs; a revenue link cannot stand
    # in for separately selected EPS or the two inputs of a YoY calculation.
    period_end = primary_source.get("period_end")
    cleaned = {"name": context.get("name"), "period": f"Quarter ended {period_end}" if period_end else period,
               "context_source_url": safe_https_url(primary_source.get("url")),
               "context_source_name": primary_source.get("source") or "SEC XBRL", "context_evidence": []}
    for key, source in (("revenue", revenue_source), ("eps", eps_source)):
        if not source or source.get("period") != period or source.get("period_end") != period_end:
            continue
        # EPS is not additive; annual-minus-quarters EPS is not a filed result.
        if key == "eps" and source.get("derived"):
            continue
        evidence = calendar_context.metric_evidence(source, key)
        if source.get("unit") != {"revenue": "USD", "eps": "USD/shares"}[key]:
            continue
        value = _number(context.get("revenue_b" if key == "revenue" else key))
        if evidence is not None and value is not None and calendar_context.matches_displayed_metric(evidence, value):
            cleaned["revenue_b" if key == "revenue" else key] = value
            cleaned["context_evidence"].append(evidence)
    # Fiscal/date provenance replaces the obsolete five calendar-label regex.
    # Calculate YoY and streak from one bounded snapshot, and attach them only
    # when its current-revenue identity and value match the displayed context.
    if revenue_source and period_end and "revenue_b" in cleaned:
        growth = calendar_context.growth_context(ticker, period_end)
        current_evidence = next(item for item in cleaned["context_evidence"] if item.metric == "revenue")
        if current_evidence == growth.get("current_revenue_evidence") and cleaned["revenue_b"] == growth.get("current_revenue_b"):
            cleaned.update({key: growth[key] for key in ("growth_streak", "growth_streak_basis", "growth_streak_note") if key in growth})
            for key in ("growth_streak_evidence", "revenue_yoy_evidence"):
                if growth.get(key):
                    cleaned["context_evidence"].append(growth[key])
            cleaned["revenue_yoy"] = _number(growth.get("revenue_yoy_value"))
        else:
            cleaned["growth_streak_basis"] = "unavailable"
            cleaned["growth_streak_note"] = growth.get("growth_streak_note") if not growth.get("current_revenue_evidence") else "Revenue source versions changed between the context and history reads; growth comparisons are withheld until matching sources are available."
    return cleaned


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
            growth_streak=context.get("growth_streak"), new_risks=None, expected_filings=None,
            growth_streak_basis=context.get("growth_streak_basis", "unavailable"), growth_streak_note=context.get("growth_streak_note"),
            context_evidence=context.get("context_evidence", []),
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
