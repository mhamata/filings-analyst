"""Company console reads, ported from ``ui/data.py``.

Every function honors the runtime trust mode: demo returns synthetic fixtures
that say so, live returns database or EDGAR reads and never substitutes a
fixture on failure. Callers see ``DataUnavailable`` for service failures and
``LookupError`` for unknown companies.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from api import deps, runtime
from api.cache import cached
from api.runtime import AppMode, Availability, DataUnavailable
from api.services import edgar
from fa import demo_data
from fa.present.safety import safe_https_url

DEMO_TICKERS = list(demo_data.COMPANIES)
METRICS = ("revenue", "net_income", "eps", "gross_margin")


@dataclass(frozen=True)
class FilingsResult:
    filings: list[dict]
    source: str
    availability: Availability
    is_synthetic: bool
    message: str = ""


def directory() -> dict[str, dict]:
    """Ticker directory for the active mode; never fake a live directory."""
    status = runtime.runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return {ticker: {"cik": company.cik, "name": company.name}
                for ticker, company in demo_data.COMPANIES.items()}
    return edgar.ticker_directory()


def universe() -> list[str]:
    tickers = sorted(directory())
    if not runtime.runtime_status().is_synthetic:
        return tickers
    rest = [ticker for ticker in tickers if ticker not in demo_data.COMPANIES]
    return DEMO_TICKERS + rest


def symbol_rows() -> list[list]:
    """Compact ``[ticker, name]`` rows for the client-side symbol search."""
    return [[ticker, meta["name"]] for ticker, meta in directory().items()]


def company_name(ticker: str) -> str:
    entry = directory().get(ticker)
    if entry:
        return entry["name"]
    if ticker in demo_data.COMPANIES:  # static identifier, never a financial value
        return demo_data.COMPANIES[ticker].name
    return ticker


def company_cik(ticker: str) -> int | None:
    entry = directory().get(ticker)
    if entry:
        return entry["cik"]
    if ticker in demo_data.COMPANIES:
        return demo_data.COMPANIES[ticker].cik
    return None


@cached(ttl=60, maxsize=1)
def ingested_tickers() -> set[str]:
    status = runtime.runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return set(demo_data.COMPANIES)
    if not status.live_ready:
        return set()
    try:
        return set(runtime.require_live_backend().ingested_tickers())
    except Exception:
        return set()


@cached(ttl=60)
def is_ingested(ticker: str) -> bool:
    status = runtime.runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return ticker in demo_data.COMPANIES
    try:
        return bool(runtime.require_live_backend().is_ingested(ticker))
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable("filing database", "Company ingestion status is unavailable.") from error


def overview(ticker: str) -> dict:
    status = runtime.runtime_status()
    if status.effective_mode is not AppMode.DEMO and not status.live_ready:
        raise DataUnavailable("XBRL facts", "Structured financial facts are unavailable.")
    return _overview_for_mode(ticker.upper(), status.effective_mode)


@cached(ttl=300)
def _overview_for_mode(ticker: str, mode: AppMode) -> dict:
    # Runtime auto mode can recover from demo to live without a restart.
    # Include the chosen mode in the cache identity to prevent stale fixtures.
    if mode is AppMode.DEMO:
        if ticker not in demo_data.COMPANIES:
            raise LookupError(f"No synthetic overview for {ticker}")
        result = dict(demo_data.overview(ticker))
        result.update(source="SYNTHETIC EXAMPLE", is_synthetic=True, filed_date=None)
        return result
    try:
        result = dict(runtime.require_live_backend().overview(ticker))
    except DataUnavailable:
        raise
    except LookupError:
        raise
    except Exception as error:
        raise DataUnavailable("XBRL facts", "Structured financial facts are unavailable.") from error
    result.update(source="SEC XBRL", is_synthetic=False)
    result.setdefault("filed_date", None)
    return result


def metric_series(ticker: str, metric: str) -> list[dict]:
    if metric not in METRICS:
        raise LookupError(f"Unknown metric: {metric}")
    status = runtime.runtime_status()
    if status.effective_mode is not AppMode.DEMO and not status.live_ready:
        raise DataUnavailable("XBRL facts", "Metric history is unavailable.")
    return _metric_series_for_mode(ticker.upper(), metric, status.effective_mode)


@cached(ttl=300)
def _metric_series_for_mode(ticker: str, metric: str, mode: AppMode) -> list[dict]:
    if mode is AppMode.DEMO:
        if ticker not in demo_data.COMPANIES:
            raise LookupError(f"No synthetic series for {ticker}")
        return [{"period": period, "value": float(value)}
                for period, value in zip(demo_data.QUARTERS, demo_data.series(ticker, metric)) if value is not None]
    try:
        rows = runtime.require_live_backend().metric_series(ticker, metric)
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable("XBRL facts", "Metric history is unavailable.") from error
    return [{"period": str(period), "value": float(value)} for period, value in rows]


@cached(ttl=300)
def ingested_coverage(ticker: str) -> dict | None:
    """Real ingested-history span; None in demo mode or when unavailable."""
    if runtime.runtime_status().effective_mode is AppMode.DEMO:
        return None
    try:
        coverage = runtime.require_live_backend().ingested_coverage(ticker)
    except Exception:
        return None
    if not coverage:
        return None
    return {
        "filings": int(coverage["filings"]),
        "oldest": coverage["oldest"].isoformat() if hasattr(coverage["oldest"], "isoformat") else str(coverage["oldest"]),
        "newest": coverage["newest"].isoformat() if hasattr(coverage["newest"], "isoformat") else str(coverage["newest"]),
        "years": float(coverage["years"]),
    }


def _safe_rows(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        clean = dict(row)
        clean["url"] = safe_https_url(row.get("url"), expected_hosts={"sec.gov"})
        out.append(clean)
    return out


@cached(ttl=120)
def filings_for(ticker: str) -> FilingsResult:
    """Recent filing metadata with explicit provenance and availability."""
    status = runtime.runtime_status()
    if status.effective_mode is AppMode.DEMO:
        if ticker not in demo_data.COMPANIES:
            return FilingsResult([], "DEMO", Availability.UNAVAILABLE, True,
                                 "No synthetic filing example exists for this company.")
        return FilingsResult(_safe_rows(demo_data.filings_for(ticker)), "DEMO · SYNTHETIC",
                             Availability.HEALTHY, True)
    cik = company_cik(ticker)
    if not cik:
        return FilingsResult([], "SEC EDGAR", Availability.UNAVAILABLE, False,
                             "A CIK is not available for this company.")
    live = edgar.recent_filings(cik)
    if live is None:
        return FilingsResult([], "SEC EDGAR", Availability.UNAVAILABLE, False,
                             "SEC EDGAR is temporarily unavailable.")
    return FilingsResult(_safe_rows(live), "SEC EDGAR · LIVE", Availability.HEALTHY, False)


@cached(ttl=60)
def recent_filings(ticker: str | None = None) -> FilingsResult:
    """The what's-new feed, scoped to the console symbol when one is given."""
    status = runtime.runtime_status()
    if status.effective_mode is AppMode.DEMO:
        rows = [{**row, "freshness_state": "synthetic",
                 "freshness": "Synthetic timeline · no live freshness measurement"}
                for row in demo_data.recent_filings()]
        return FilingsResult(rows, "DEMO · SYNTHETIC", Availability.HEALTHY, True)
    try:
        live = list(runtime.require_live_backend().recent_filings(ticker=ticker))
    except DataUnavailable as error:
        return FilingsResult([], "FILING DATABASE", Availability.UNAVAILABLE, False, error.user_message)
    except Exception:
        return FilingsResult([], "FILING DATABASE", Availability.UNAVAILABLE, False,
                             "The recent-filings feed is unavailable.")
    return FilingsResult(live, "FILING DATABASE · LIVE", Availability.HEALTHY, False)


def _short_company_name(ticker: str) -> str:
    name = company_name(ticker)
    return re.sub(
        r",?\s+(?:incorporated|inc\.?|corporation|corp\.?|company|co\.?|"
        r"limited|ltd\.?|llc|plc)$",
        "",
        name.strip(),
        flags=re.IGNORECASE,
    ) or ticker


def is_indexed(ticker: str | None) -> bool:
    """Whether questions about this ticker can be answered right now.

    Fails open: when the status cannot be read the console behaves as before
    rather than hiding every example."""
    if not ticker:
        return False
    try:
        return bool(is_ingested(ticker))
    except Exception:
        return True


def indexed_examples(limit: int = 3) -> list[str]:
    tickers = sorted(ingested_tickers())[:limit]
    return [f"What was {_short_company_name(ticker)}'s revenue in the most recent quarter?"
            for ticker in tickers]


def placeholder_text(ticker: str | None) -> str:
    if ticker and not is_indexed(ticker):
        examples = ", ".join(sorted(ingested_tickers())[:3]) or "an indexed company"
        hint = f", or ingest {ticker} above" if runtime.can_ingest() else ""
        return f"{ticker} is not indexed yet. Ask about {examples}{hint}"
    return f"Ask about {ticker}'s revenue, risks, or SEC filings"


def example_note(ticker: str | None) -> str | None:
    """Why the examples are not about the selected company, when they are not."""
    if not ticker or is_indexed(ticker):
        return None
    hint = f" Ingest {ticker} above to ask about it." if runtime.can_ingest() else ""
    return f"{ticker} is not indexed yet, so these examples use indexed companies.{hint}"


def example_questions(ticker: str | None = None) -> list[str]:
    """Console-scoped suggestions: every pane runs on the active symbol."""
    if not ticker:
        return demo_data.EXAMPLE_QUESTIONS
    if not is_indexed(ticker):
        indexed = indexed_examples()
        if indexed:
            first = sorted(ingested_tickers())[0]
            return indexed + [
                f"What are the main risk factors {_short_company_name(first)} "
                "lists in its latest 10-K?",
                f"Should I buy {first} before earnings?",
            ]
        return demo_data.EXAMPLE_QUESTIONS
    name = _short_company_name(ticker)
    return [
        f"What was {name}'s revenue in the most recent quarter?",
        f"What are the main risk factors {name} lists in its latest 10-K?",
        f"What is {name}'s diluted EPS trend over the last eight quarters?",
        f"What did {name}'s latest earnings press release say?",
        f"Should I buy {ticker} before earnings?",
    ]


def company_summary(ticker: str) -> dict[str, Any]:
    """Everything the console header and composer need in one read."""
    ticker = ticker.upper()
    status = runtime.runtime_status()
    if ticker not in directory() and ticker not in demo_data.COMPANIES:
        raise LookupError(f"Unknown ticker: {ticker}")
    error = None
    try:
        ingested = is_ingested(ticker)
    except DataUnavailable as failure:
        ingested = False
        error = failure.user_message
    coverage = ingested_coverage(ticker) if ingested and not error else None
    return {
        "ticker": ticker,
        "name": company_name(ticker),
        "cik": company_cik(ticker),
        "ingested": ingested,
        "indexed": is_indexed(ticker),
        "coverage": coverage,
        "examples": example_questions(ticker),
        "placeholder": placeholder_text(ticker),
        "example_note": example_note(ticker),
        "can_ingest": runtime.can_ingest(),
        "ingest_unavailable_reason": runtime.ingestion_unavailable_reason(),
        "is_synthetic": status.is_synthetic,
        "error": error,
    }


def clear_caches() -> None:
    """Forget every cached read (tests and operator tooling)."""
    for function in (ingested_tickers, is_ingested, _overview_for_mode, _metric_series_for_mode,
                     ingested_coverage, filings_for, recent_filings, runtime.runtime_status):
        clear = getattr(function, "clear", None)  # a test may have replaced the cached function
        if callable(clear):
            clear()
