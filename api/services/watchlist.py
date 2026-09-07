"""Bounded watchlist reads: delayed quotes and exact registered filings.

The quote worker shares a process-wide admission limit, then reuses the chart
reader's single-flight cache and four download slots. Filings use one bounded,
read-only database query; form names never establish an earnings release.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
import math
import re
import threading
import time

from pydantic import ValidationError

from api import runtime
from api.cache import cached
from api.services import documents, edgar, market
from api.watchlist_schemas import WatchlistFeedOut, WatchlistFiling, WatchlistOut, WatchlistQuote, WatchlistRow
from fa import demo_data, operations
from fa.edgar_client import EdgarClient
from fa.present.safety import safe_https_url

MAX_SYMBOLS = 20
MAX_FILINGS = 40
QUOTE_BATCH_DEADLINE_SECONDS = 12
# Background quotes may occupy one socket, leaving the other shared slots for
# the selected company's chart, quote and statistics history on a cold load.
_QUOTE_WORKERS = ThreadPoolExecutor(max_workers=1, thread_name_prefix="watchlist-quotes")
_QUOTE_ADMISSIONS = threading.BoundedSemaphore(MAX_SYMBOLS)
_DEMO_TIME = datetime(2026, 9, 6, 20, tzinfo=timezone.utc)
_TITLES = {**edgar._FORM_TITLES, "8-K/A": "Current report (amended)", "4": "Insider ownership report", "4/A": "Insider ownership report (amended)"}
_COVERAGE = ("Up to 40 latest registered filings across the selected companies. Registration may be incomplete. "
             "Dates are SEC filing dates, not announcement dates. Indexed means this exact filing has indexed passages. "
             "Freshness measures SEC acceptance-to-index latency only when both source timestamps are available.")


def selected_symbols(value: str | list[str]) -> list[str]:
    values = value.split(",") if isinstance(value, str) and value.strip() else [] if isinstance(value, str) else value
    symbols = list(dict.fromkeys(symbol.strip().upper() for symbol in values))
    if len(symbols) > MAX_SYMBOLS or any(not documents.valid_ticker(symbol) for symbol in symbols):
        raise ValueError("Choose at most 20 valid company symbols.")
    return symbols


def _missing(message: str = "A delayed quote with complete price, currency and observation time is unavailable.") -> WatchlistQuote:
    return WatchlistQuote(message=message)


def _checked_quote(ticker: str, raw: dict | None) -> WatchlistQuote:
    if not raw:
        return _missing()
    try:
        if any(isinstance(raw.get(key), bool) for key in ("price", "previous_close", "change", "change_pct")):
            return _missing()
        result = WatchlistQuote(availability="available", **{key: raw[key] for key in (
            "price", "previous_close", "change", "change_pct", "currency", "observed_at", "retrieved_at")},
            source_url=f"https://finance.yahoo.com/quote/{ticker}/",
            message="Delayed regular-session quote; change is relative to the provider's previous close. Display context, not filing evidence.")
        if any(value is None for value in (result.price, result.previous_close, result.change, result.change_pct, result.currency, result.observed_at, result.retrieved_at)):
            return _missing()
        if result.price <= 0 or result.previous_close <= 0 or not re.fullmatch(r"[A-Za-z]{3}", result.currency):
            return _missing()
        if not datetime(2000, 1, 1, tzinfo=timezone.utc) <= result.observed_at <= result.retrieved_at + timedelta(minutes=5):
            return _missing()
        if not math.isclose(result.change, result.price - result.previous_close, rel_tol=1e-9, abs_tol=1e-9) or not math.isclose(result.change_pct, (result.price / result.previous_close - 1) * 100, rel_tol=1e-9, abs_tol=1e-9):
            return _missing("The quote's price and change fields are inconsistent; the quote is unavailable.")
        return result
    except (KeyError, TypeError, ValueError, ValidationError):
        return _missing()


def _quote_job(ticker: str, deadline: float) -> WatchlistQuote:
    try:
        if time.monotonic() >= deadline:
            return _missing("The quote batch deadline was reached. Retry to refresh this company.")
        return _checked_quote(ticker, market.live_quote(ticker))
    except Exception:
        return _missing()
    finally:
        _QUOTE_ADMISSIONS.release()


def _quotes(tickers: list[str]) -> dict[str, WatchlistQuote]:
    deadline = time.monotonic() + QUOTE_BATCH_DEADLINE_SECONDS
    pending, results = {}, {}
    for ticker in tickers:
        if not _QUOTE_ADMISSIONS.acquire(blocking=False):
            results[ticker] = _missing("The quote reader is busy. Retry to refresh this company.")
            continue
        try:
            pending[ticker] = _QUOTE_WORKERS.submit(_quote_job, ticker, deadline)
        except RuntimeError:
            _QUOTE_ADMISSIONS.release()
            results[ticker] = _missing("The quote reader is unavailable. Please retry.")
    completed, _unfinished = wait(pending.values(), timeout=max(0, deadline - time.monotonic()))
    for ticker, future in pending.items():
        if future not in completed:
            # Do not free queued admissions on Future.cancel(): cancelled work
            # items would accumulate in the executor queue while workers block.
            # Expired jobs drain without provider work, then release their slot.
            results[ticker] = _missing("The quote batch deadline was reached. Retry to refresh this company.")
        else:
            results[ticker] = future.result()
    return results


def watchlist_view(tickers: list[str]) -> WatchlistOut:
    symbols = selected_symbols(tickers)
    status = runtime.runtime_status()
    synthetic = status.effective_mode is runtime.AppMode.DEMO
    source = "DEMO · SYNTHETIC" if synthetic else "SEC company directory · Yahoo Finance delayed quotes"
    checked_at = _DEMO_TIME if synthetic else datetime.now(timezone.utc)
    if not symbols:
        return WatchlistOut(tickers=[], rows=[], source=source, is_synthetic=synthetic, availability=runtime.Availability.HEALTHY,
                            checked_at=checked_at, message="Add a company to your watchlist to see selected-company context.")
    directory = ({ticker: {"name": company.name, "cik": company.cik} for ticker, company in demo_data.COMPANIES.items()}
                 if synthetic else edgar.ticker_directory())
    if synthetic:
        quotes = {}
        for ticker in symbols:
            if ticker not in directory:
                quotes[ticker] = _missing("No synthetic quote fixture is available for this company.")
                continue
            raw = market.demo_quote(ticker)
            # The old demo's absolute change was rounded from the current
            # price; preserve its fixture price/previous close consistently.
            raw.update(change=raw["price"] - raw["previous_close"], observed_at=_DEMO_TIME, retrieved_at=_DEMO_TIME)
            quote = _checked_quote(ticker, raw)
            quotes[ticker] = quote.model_copy(update={"source_url": None, "message": "Synthetic example quote and timestamp; no live market observation."})
    else:
        quotes = _quotes(symbols)
    rows = [WatchlistRow(ticker=ticker, company=directory.get(ticker, {}).get("name"), cik=directory.get(ticker, {}).get("cik"), quote=quotes[ticker]) for ticker in symbols]
    complete = sum(row.company is not None and row.quote.availability == "available" for row in rows)
    return WatchlistOut(tickers=symbols, rows=rows, source=source, is_synthetic=synthetic, checked_at=checked_at,
                        availability=runtime.Availability.HEALTHY if complete == len(rows) else runtime.Availability.DEGRADED,
                        message="Synthetic example names, prices and fixed timestamps." if synthetic else
                        "Quotes are delayed. Observation time and retrieval time are shown separately; missing company names or quotes remain unavailable.")


def _read_feed(tickers: tuple[str, ...]) -> tuple[list[dict], list[str]]:
    with documents._connection() as connection:
        records = documents._query(connection, """
            with requested as (select * from unnest(%s::text[]) with ordinality as r(ticker, position)),
            resolved as (
                select r.ticker,r.position,c.cik,c.name from requested r left join companies c on c.cik=coalesce(
                    (select ct.cik from company_tickers ct where ct.ticker=r.ticker limit 1),
                    (select co.cik from companies co where co.ticker=r.ticker limit 1))),
            issuers as (select cik,name,array_agg(ticker order by position) as tickers from resolved
                        where cik is not null group by cik,name),
            recent as (
                select i.cik,i.name as company,i.tickers,f.*,
                       (f.status='ingested' and exists(select 1 from documents d join chunks ch on ch.document_id=d.id
                           where d.accession=f.accession)) as indexed
                from issuers i join lateral (
                    select accession,form,filing_date,report_date,status,primary_doc,acceptance_datetime,ingested_at from filings
                    where cik=i.cik order by filing_date desc,accession desc limit %s) f on true
                order by f.filing_date desc,f.accession desc limit %s)
            select coalesce((select jsonb_agg(to_jsonb(recent) order by filing_date desc,accession desc) from recent),'[]'::jsonb) as filings,
                   array(select ticker from resolved where cik is null order by position) as unknown_symbols
        """, (list(tickers), MAX_FILINGS + 1, MAX_FILINGS + 1))
    return (records[0]["filings"], records[0]["unknown_symbols"]) if records else ([], list(tickers))


def _aware_time(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        return parsed if isinstance(parsed, datetime) and parsed.tzinfo is not None else None
    except ValueError:
        return None


def _filing(row: dict) -> WatchlistFiling:
    source_url = EdgarClient.document_url(row["cik"], row["accession"], row["primary_doc"]) if row.get("primary_doc") else None
    accepted, ingested = _aware_time(row.get("acceptance_datetime")), _aware_time(row.get("ingested_at"))
    freshness_state, freshness = operations.filing_freshness(row["form"], accepted, ingested)
    return WatchlistFiling(ticker=row["tickers"][0], tickers=row["tickers"], company=row["company"], cik=row["cik"],
        accession=row["accession"], form=row["form"], title=_TITLES.get(row["form"], f"Filed {row['form']}"),
        filing_date=row["filing_date"], report_date=row.get("report_date"), status=row["status"], indexed=bool(row["indexed"]),
        acceptance_datetime=accepted, ingested_at=ingested, freshness_state=freshness_state,
        freshness="Freshness unmeasured" if freshness_state == "unmeasured" else freshness,
        source_url=safe_https_url(source_url, expected_hosts={"sec.gov"}))


@cached(ttl=60, maxsize=64)
def _live_feed(tickers: tuple[str, ...]) -> WatchlistFeedOut:
    checked_at = datetime.now(timezone.utc)
    rows, unknown = _read_feed(tickers)
    return WatchlistFeedOut(tickers=list(tickers), filings=[_filing(row) for row in rows[:MAX_FILINGS]], unknown_symbols=unknown,
        source="SEC EDGAR · registered filings", is_synthetic=False, availability=runtime.Availability.DEGRADED if unknown else runtime.Availability.HEALTHY,
        checked_at=checked_at, more_available=len(rows) > MAX_FILINGS,
        message="Registered filings from your selected watchlist companies." if rows else "No registered filings were found for the selected companies.", coverage_note=_COVERAGE)


def watchlist_feed(tickers: list[str]) -> WatchlistFeedOut:
    symbols = selected_symbols(tickers)
    status = runtime.runtime_status()
    synthetic = status.effective_mode is runtime.AppMode.DEMO
    result = WatchlistFeedOut(tickers=symbols, source="DEMO · SYNTHETIC" if synthetic else "SEC EDGAR · registered filings",
        is_synthetic=synthetic, availability=runtime.Availability.HEALTHY, checked_at=_DEMO_TIME if synthetic else datetime.now(timezone.utc),
        message="Add a company to your watchlist to see its registered filings.", coverage_note=_COVERAGE)
    if not symbols:
        return result
    if synthetic:
        selected, seen = [], set()
        for filing, document, _text, chunks in documents._demo_sources():
            if filing["ticker"] not in symbols or filing["accession"] in seen:
                continue
            seen.add(filing["accession"])
            selected.append(_filing({**filing, "tickers": [filing["ticker"]], "status": "ingested", "indexed": bool(chunks)}))
        selected.sort(key=lambda filing: (filing.filing_date, filing.accession), reverse=True)
        return result.model_copy(update={"filings": selected[:MAX_FILINGS], "more_available": len(selected) > MAX_FILINGS,
            "unknown_symbols": [symbol for symbol in symbols if symbol not in demo_data.COMPANIES],
            "message": "Synthetic filing examples for the selected companies; these are not actual SEC filings.",
            "coverage_note": "Fixed synthetic examples. Reader links open synthetic source passages; no freshness is measured."})
    try:
        if not status.live_ready:
            raise runtime.DataUnavailable("watchlist feed", "The registered filing database is unavailable. Please retry.")
        return _live_feed(tuple(symbols))
    except runtime.DataUnavailable:
        return result.model_copy(update={"availability": runtime.Availability.UNAVAILABLE,
            "message": "The registered filing database is unavailable. Please retry."})
