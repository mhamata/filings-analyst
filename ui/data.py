"""Trust-aware data access for the Streamlit UI.

``APP_MODE=demo`` uses clearly labelled synthetic filing data. ``live`` never
substitutes synthetic data when a dependency fails. ``auto`` performs a health
decision before rendering and may start a clearly labelled demo.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import streamlit as st

from fa.runtime_flags import public_ingestion_enabled
from fa import demo_data
from ui import edgar_live

# The answer pipeline (LangChain, LangGraph, the OpenAI client) is a second
# or more of imports and a few hundred megabytes; it loads on first use, not
# when the process starts, so the health check passes sooner and a page that
# only shows the console does not pay for it. Tests may set _backend directly.
_backend = None
_backend_loaded = False


def _get_backend():
    global _backend, _backend_loaded
    if _backend is None and not _backend_loaded:
        _backend_loaded = True
        try:
            from fa import pipeline as backend  # type: ignore
            _backend = backend
        except Exception:
            _backend = None
    return _backend


class AppMode(str, Enum):
    DEMO = "demo"
    LIVE = "live"
    AUTO = "auto"


class Availability(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class RuntimeStatus:
    requested_mode: AppMode
    effective_mode: AppMode
    availability: Availability
    label: str
    detail: str
    is_synthetic: bool

    @property
    def live_ready(self) -> bool:
        return (self.effective_mode is AppMode.LIVE
                and self.availability is Availability.HEALTHY)


@dataclass(frozen=True)
class QueryReadiness:
    ready: bool
    code: str
    message: str


@dataclass(frozen=True)
class FilingsResult:
    filings: list[dict]
    source: str
    availability: Availability
    is_synthetic: bool
    message: str = ""


class DataUnavailable(RuntimeError):
    """Safe UI-facing service failure with no internal exception details."""

    def __init__(self, service: str, message: str) -> None:
        super().__init__(message)
        self.service = service
        self.user_message = message


DEMO_TICKERS = list(demo_data.COMPANIES)


def configured_mode(value: str | None = None) -> AppMode:
    raw = value if value is not None else os.environ.get("APP_MODE", "auto")
    try:
        return AppMode(raw.strip().lower())
    except ValueError as error:
        raise ValueError("APP_MODE must be one of: demo, live, auto") from error


def _backend_is_healthy(backend: Any) -> tuple[bool, str]:
    if backend is None:
        return False, "The filing database service is not installed."
    try:
        if hasattr(backend, "readiness"):
            report = backend.readiness()
            if isinstance(report, dict):
                return bool(report.get("ready")), str(report.get("message") or "")
            return bool(report), ""
        # Importing the backend proves nothing. This compatibility probe proves
        # that Postgres and its minimum schema answer a real read.
        backend.ingested_tickers()
        return True, ""
    except Exception:
        return False, "The filing database is unavailable or not initialized."


def resolve_runtime_status(requested: AppMode, backend: Any) -> RuntimeStatus:
    """Resolve one product mode before any data is rendered."""
    if requested is AppMode.DEMO:
        return RuntimeStatus(
            requested, AppMode.DEMO, Availability.HEALTHY, "DEMO DATA",
            "Synthetic examples are active; no displayed filing figure is live.", True)

    healthy, detail = _backend_is_healthy(backend)
    if healthy:
        return RuntimeStatus(
            requested, AppMode.LIVE, Availability.HEALTHY, "LIVE · XBRL",
            detail or "Structured facts are available from the filing database.",
            False)

    if requested is AppMode.AUTO:
        return RuntimeStatus(
            requested, AppMode.DEMO, Availability.DEGRADED, "DEMO DATA",
            "Live filing data is unavailable, so auto mode started a clearly labelled demo.",
            True)

    return RuntimeStatus(
        requested, AppMode.LIVE, Availability.UNAVAILABLE, "LIVE · UNAVAILABLE",
        detail or "The live filing service is unavailable.", False)


@st.cache_data(ttl=20, show_spinner=False)
def runtime_status() -> RuntimeStatus:
    return resolve_runtime_status(configured_mode(), _get_backend())


def _require_live_backend(service: str = "filing data") -> Any:
    status = runtime_status()
    backend = _get_backend()
    if not status.live_ready or backend is None:
        raise DataUnavailable(
            service, "Live filing data is unavailable. Check the database connection "
            "and migrations, then retry.")
    return backend


def query_readiness(api_key: str | None) -> QueryReadiness:
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return QueryReadiness(True, "demo", "Demo questions use synthetic examples.")
    if not status.live_ready:
        return QueryReadiness(False, "backend_unavailable", status.detail)
    user_key_required = os.environ.get("REQUIRE_USER_KEY", "0") == "1"
    operator_key_available = bool(os.environ.get("OPENAI_API_KEY", "").strip())
    if not api_key and (user_key_required or not operator_key_available):
        return QueryReadiness(
            False, "api_key_required",
            "Add an OpenAI API key to ask live questions. It stays in session memory only.")
    return QueryReadiness(True, "ready", "Live filing questions are ready.")


def web_enrichment_enabled() -> bool:
    """Web background is a visible per-session opt-in and defaults off."""
    # On by default: the background is part of the product's value, and the
    # sidebar toggle remains the opt-out for faster filings-only answers.
    return bool(st.session_state.get("web_enrichment", True))


def directory() -> dict[str, dict]:
    """Ticker directory for the active mode; never fake a live directory."""
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return {ticker: {"cik": company.cik, "name": company.name}
                for ticker, company in demo_data.COMPANIES.items()}
    return edgar_live.ticker_directory()


def universe() -> list[str]:
    tickers = sorted(directory())
    if not runtime_status().is_synthetic:
        return tickers
    rest = [ticker for ticker in tickers if ticker not in demo_data.COMPANIES]
    return DEMO_TICKERS + rest


def universe_labels() -> dict[str, str]:
    names = directory()
    return {ticker: f"{ticker} · {meta['name']}" for ticker, meta in names.items()}


def write_symbol_file(path: Path, ticker_directory: dict[str, dict]) -> None:
    rows = [[ticker, meta["name"]] for ticker, meta in ticker_directory.items()]
    # Per-writer temporary name plus atomic replace (the write_json_atomic
    # pattern): concurrent sessions refreshing an expired file must not steal
    # a shared .tmp out from under each other's rename.
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(rows, separators=(",", ":")))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def ensure_symbol_file(path: Path, max_age_seconds: int = 86400) -> None:
    mode_key = runtime_status().effective_mode.value
    if st.session_state.get("_symbol_file_mode") != mode_key:
        write_symbol_file(path, directory())
        st.session_state["_symbol_file_mode"] = mode_key
        return
    try:
        age = time.time() - path.stat().st_mtime
        if age < max_age_seconds:
            return
    except FileNotFoundError:
        pass
    write_symbol_file(path, directory())


@st.cache_data(ttl=3600, show_spinner=False)
def company_name(ticker: str) -> str:
    entry = directory().get(ticker)
    if entry:
        return entry["name"]
    if ticker in demo_data.COMPANIES:  # Static identifier, never a financial value.
        return demo_data.COMPANIES[ticker].name
    return ticker


@st.cache_data(ttl=3600, show_spinner=False)
def company_cik(ticker: str) -> int | None:
    entry = directory().get(ticker)
    if entry:
        return entry["cik"]
    if ticker in demo_data.COMPANIES:
        return demo_data.COMPANIES[ticker].cik
    return None


@st.cache_data(ttl=60, show_spinner=False)
def ingested_tickers() -> set[str]:
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return set(demo_data.COMPANIES)
    if not status.live_ready:
        return set()
    try:
        return set(_require_live_backend().ingested_tickers())
    except Exception:
        return set()


@st.cache_data(ttl=60, show_spinner=False)
def is_ingested(ticker: str) -> bool:
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return ticker in demo_data.COMPANIES
    try:
        return bool(_require_live_backend().is_ingested(ticker))
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable("filing database", "Company ingestion status is unavailable.") from error


@st.cache_data(ttl=300, show_spinner=False)
def overview(ticker: str) -> dict:
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        result = dict(demo_data.overview(ticker))
        result.update(source="SYNTHETIC EXAMPLE", is_synthetic=True, filed_date=None)
        return result
    try:
        result = dict(_require_live_backend().overview(ticker))
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable("XBRL facts", "Structured financial facts are unavailable.") from error
    result.update(source="SEC XBRL", is_synthetic=False)
    result.setdefault("filed_date", None)
    return result


@st.cache_data(ttl=300, show_spinner=False)
def metric_series(ticker: str, metric: str) -> list[tuple[str, float]]:
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return list(zip(demo_data.QUARTERS, demo_data.series(ticker, metric)))
    try:
        return list(_require_live_backend().metric_series(ticker, metric))
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable("XBRL facts", "Metric history is unavailable.") from error


@st.cache_data(ttl=300, show_spinner=False)
def ingested_coverage(ticker: str) -> dict | None:
    """Real ingested-history span; None in demo mode or when unavailable."""
    if runtime_status().effective_mode is AppMode.DEMO:
        return None
    try:
        return _require_live_backend().ingested_coverage(ticker)
    except Exception:
        return None


@st.cache_data(ttl=120, show_spinner=False)
def filings_for(ticker: str) -> FilingsResult:
    """Recent filing metadata with explicit provenance and availability."""
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        if ticker not in demo_data.COMPANIES:
            return FilingsResult([], "DEMO", Availability.UNAVAILABLE, True,
                                 "No synthetic filing example exists for this company.")
        return FilingsResult(demo_data.filings_for(ticker), "DEMO · SYNTHETIC",
                             Availability.HEALTHY, True)

    cik = company_cik(ticker)
    if not cik:
        return FilingsResult([], "SEC EDGAR", Availability.UNAVAILABLE, False,
                             "A CIK is not available for this company.")
    live = edgar_live.recent_filings(cik)
    if live is None:
        return FilingsResult([], "SEC EDGAR", Availability.UNAVAILABLE, False,
                             "SEC EDGAR is temporarily unavailable.")
    return FilingsResult(live, "SEC EDGAR · LIVE", Availability.HEALTHY, False)


@st.cache_data(ttl=60, show_spinner=False)
def recent_filings(ticker: str | None = None) -> FilingsResult:
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        synthetic_rows = [
            {
                **row,
                "freshness_state": "synthetic",
                "freshness": "Synthetic timeline · no live freshness measurement",
            }
            for row in demo_data.recent_filings()
        ]
        return FilingsResult(synthetic_rows, "DEMO · SYNTHETIC",
                             Availability.HEALTHY, True)
    try:
        live = list(_require_live_backend().recent_filings(ticker=ticker))
    except DataUnavailable as error:
        return FilingsResult([], "FILING DATABASE", Availability.UNAVAILABLE,
                             False, error.user_message)
    except Exception:
        return FilingsResult([], "FILING DATABASE", Availability.UNAVAILABLE,
                             False, "The recent-filings feed is unavailable.")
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
        hint = f", or ingest {ticker} above" if can_ingest() else ""
        return f"{ticker} is not indexed yet. Ask about {examples}{hint}"
    return f"Ask about {ticker}'s revenue, risks, or SEC filings"


def example_note(ticker: str | None) -> str | None:
    """Why the examples are not about the selected company, when they are not."""
    if not ticker or is_indexed(ticker):
        return None
    hint = f" Ingest {ticker} above to ask about it." if can_ingest() else ""
    return f"{ticker} is not indexed yet, so these examples use indexed companies.{hint}"


def example_questions(ticker: str | None = None) -> list[str]:
    """Console-scoped suggestions: every pane runs on the active symbol.

    A company that is not indexed gets examples about companies that are;
    four of the five console-scoped chips would otherwise spend a pipeline
    run and a question slot to say the company is not ingested."""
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


def rate_background(query_id: int, rating: int) -> bool:
    """Record whether the web-background card helped; never breaks the page."""
    if not runtime_status().live_ready or not query_id:
        return False
    try:
        _require_live_backend("feedback").record_background_rating(
            query_id, rating)
        return True
    except Exception:
        return False


def record_console_view(ticker: str) -> None:
    """Attention signal for the watcher: only viewed symbols stay refreshed."""
    if not ticker or runtime_status().effective_mode is AppMode.DEMO:
        return
    try:
        _require_live_backend("console view").record_console_view(ticker)
    except Exception:
        return


def rate(query_id, value: int, *, reason: str | None = None,
         comment: str | None = None) -> bool:
    if runtime_status().live_ready and query_id:
        try:
            return bool(_require_live_backend().rate(
                query_id, value, reason=reason, comment=comment))
        except Exception:
            return False
    return False


def can_ingest() -> bool:
    return runtime_status().live_ready and public_ingestion_enabled()


def ingest(ticker: str, api_key: str | None = None) -> dict:
    if not can_ingest():
        raise DataUnavailable("ingestion", "Ingestion is operator-only on this deployment.")
    try:
        return _require_live_backend("ingestion").ingest(ticker, api_key=api_key)
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable(
            "ingestion", "Ingestion could not be completed. Retry later or contact the operator.") from error


WEB_SOURCE_CHOICES = {
    "Everything, including forums": "all",
    "Official and press": "press",
    "Official only": "official",
}


def web_source_setting() -> str:
    """The sidebar's web-source choice as a pipeline setting ("all" default)."""
    label = st.session_state.get("web_tiers_choice")
    return WEB_SOURCE_CHOICES.get(str(label), "all")


def answer(question: str, session_id: str = "", api_key: str | None = None,
           on_event=None, on_token=None, context_ticker: str | None = None,
           enrich: bool = False, on_answer=None, web_tiers: str | None = None,
           on_background=None) -> dict:
    """Answer with explicit ticker context and web enrichment opt-in.

    on_answer receives the grounded answer as soon as it is verified and
    assembled, before any web background search completes; on_background
    receives provisional background cards as bullets complete."""
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        explicit = demo_data.find_tickers(question)
        scoped = question if explicit or not context_ticker else f"{context_ticker}: {question}"
        result = dict(demo_data.answer(scoped))
        result["answer"] = ("Synthetic demo fixture — not company-reported or SEC-sourced.\n\n"
                            + result["answer"])
        result["is_synthetic"] = True
        return result

    readiness = query_readiness(api_key)
    if not readiness.ready:
        raise DataUnavailable("answer service", readiness.message)
    try:
        return _require_live_backend("answer service").answer(
            question, session_id=session_id, api_key=api_key,
            on_event=on_event, on_token=on_token, on_answer=on_answer,
            context_ticker=context_ticker, enrich=bool(enrich),
            web_tiers=web_tiers, on_background=on_background)
    except DataUnavailable:
        raise
    except Exception as error:
        raise DataUnavailable(
            "answer service", "The answer service could not complete this question. Please retry.") from error
