"""One company's source coverage for the console, the terminal DES and CF.

Read-only: SELECT statements on the filing corpus and the SEC submissions JSON
read by path from the EDGAR cache (``settings.cache_dir``; never fetched,
never locked). A company whose submissions are not cached gets its
calendar-dependent cells as ``unassessed.calendar_unavailable``. The classes
and rules are the coverage matrix's (fa/coverage.py).

Cost: about 0.1 s per company on the local corpus (one statement build and a
handful of per-CIK queries), so the result is cached briefly per ticker, keyed
by the corpus version (latest acceptance and filing count) and the day.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from api import runtime
from api.cache import cached
from api.coverage_schemas import CompanyCoverageOut
from api.runtime import AppMode, DataUnavailable
from fa import coverage, db, demo_data
from fa.config import settings

DEMO_MESSAGE = ("Coverage is measured against the filing corpus. This deployment runs synthetic examples "
                "(demo mode), so no coverage is assessed for the synthetic companies.")
SERVICE = "coverage"


def _corpus_version(conn) -> str:
    acceptance, count = conn.execute("select max(acceptance_datetime), count(*) from filings").fetchone()
    return f"{acceptance.isoformat() if acceptance else 'empty'}:{count}"


@cached(ttl=600, maxsize=256)
def _live_coverage(ticker: str, version: str, today: date) -> dict:
    # `version` and `today` are cache keys: a corpus change or a new day recomputes.
    conn = db.connect()
    try:
        conn.execute("set transaction read only")
        conn.execute("set local statement_timeout = '8s'")
        return coverage.company_coverage(conn, ticker, today=today, submissions_cache=Path(settings.cache_dir))
    finally:
        conn.close()


def _version() -> str:
    conn = db.connect()
    try:
        conn.execute("set transaction read only")
        return _corpus_version(conn)
    finally:
        conn.close()


def company_coverage(ticker: str, *, today: date | None = None) -> CompanyCoverageOut:
    ticker = ticker.upper()
    status = runtime.runtime_status()
    if status.effective_mode is AppMode.DEMO:
        if ticker not in demo_data.COMPANIES:
            raise LookupError(f"Unknown ticker: {ticker}")
        return CompanyCoverageOut(ticker=ticker, availability="unavailable", message=DEMO_MESSAGE, is_synthetic=True)
    runtime.require_live_backend(SERVICE)
    try:
        view = _live_coverage(ticker, _version(), today or date.today())
    except LookupError:
        raise
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable(SERVICE, "Coverage is unavailable right now: the filing database did not answer.") from error
    message = ("Assessed from the filing corpus and the cached SEC filing calendar."
               if view["calendar"]["status"] == "cached" else view["calendar"]["reason"])
    return CompanyCoverageOut(availability="assessed", message=message, is_synthetic=False, **view)


def clear_caches() -> None:
    clear = getattr(_live_coverage, "clear", None)  # a test may have replaced it
    if callable(clear):
        clear()
