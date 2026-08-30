"""Data access for the UI: real backend when it exists, demo data until then.

The UI only ever imports this module. Three sources compose here:
- `fa.pipeline` (the real RAG backend, once built) — answers + ingested facts
- `ui.edgar_live` — free, LLM-free EDGAR reads (full filer directory, filings)
- `ui.demo_data` — synthetic facts/answers for the 8 pre-"ingested" companies

Any SEC filer can be selected; companies outside the ingested set show live
EDGAR filings and a delayed quote, with facts/chat marked pending ingestion.
When the backend lands, implement `fa/pipeline.answer()` (same dict shape as
`ui.demo_data.answer`) plus an `is_ingested(ticker)` — this file is the only
place to update.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import streamlit as st

from ui import demo_data, edgar_live

try:  # Real backend (built in weeks 1-3 of the PRD plan).
    from fa import pipeline as _backend  # type: ignore  # noqa: F401
    MODE = "live"
except Exception:
    MODE = "demo"

DEMO_TICKERS = list(demo_data.COMPANIES)


def directory() -> dict[str, dict]:
    """Full EDGAR ticker map, falling back to the demo eight when offline."""
    live = edgar_live.ticker_directory()
    if live:
        return live
    return {t: {"cik": c.cik, "name": c.name} for t, c in demo_data.COMPANIES.items()}


@st.cache_data(ttl=86400, show_spinner=False)
def universe() -> list[str]:
    """Ingested companies first, then every other EDGAR filer alphabetically."""
    rest = sorted(t for t in directory() if t not in demo_data.COMPANIES)
    return DEMO_TICKERS + rest


@st.cache_data(ttl=86400, show_spinner=False)
def universe_labels() -> dict[str, str]:
    """Precomputed picker labels; built once so the selectbox render stays O(n)."""
    names = directory()
    return {t: f"{t} · {meta['name']}" for t, meta in names.items()}


def write_symbol_file(path: Path, directory: dict[str, dict]) -> None:
    """Serialize the filer directory as compact [ticker, name] rows for the
    symbol-search component. Atomic write so the component never fetches a
    half-written file."""
    rows = [[ticker, meta["name"]] for ticker, meta in directory.items()]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def ensure_symbol_file(path: Path, max_age_seconds: int = 86400) -> None:
    """Refresh the component's directory file when missing or a day old,
    matching the EDGAR directory cache window."""
    try:
        age = time.time() - path.stat().st_mtime
        if age < max_age_seconds:
            return
    except FileNotFoundError:
        pass
    write_symbol_file(path, directory())


def company_name(ticker: str) -> str:
    if ticker in demo_data.COMPANIES:
        return demo_data.COMPANIES[ticker].name
    entry = directory().get(ticker)
    return entry["name"] if entry else ticker


def company_cik(ticker: str) -> int | None:
    if ticker in demo_data.COMPANIES:
        return demo_data.COMPANIES[ticker].cik
    entry = directory().get(ticker)
    return entry["cik"] if entry else None


def ingested_tickers() -> set[str]:
    """Every company in the facts store; used to boost search ranking."""
    if MODE == "live":
        try:
            return set(_backend.ingested_tickers())
        except Exception:
            pass
    return set(demo_data.COMPANIES)


def is_ingested(ticker: str) -> bool:
    if MODE == "live":
        try:
            return _backend.is_ingested(ticker)
        except Exception:
            pass
    return ticker in demo_data.COMPANIES


def overview(ticker: str) -> dict:
    if MODE == "live":
        try:
            return _backend.overview(ticker)
        except Exception:
            pass
    return demo_data.overview(ticker)


def metric_series(ticker: str, metric: str) -> list[tuple[str, float]]:
    if MODE == "live":
        try:
            return _backend.metric_series(ticker, metric)
        except Exception:
            return []
    return list(zip(demo_data.QUARTERS, demo_data.series(ticker, metric)))


def filings_for(ticker: str) -> tuple[list[dict], str]:
    """(filings, source) where source is 'edgar' or 'demo'."""
    cik = company_cik(ticker)
    if cik:
        live = edgar_live.recent_filings(cik)
        if live:
            return live, "edgar"
    if ticker in demo_data.COMPANIES:
        return demo_data.filings_for(ticker), "demo"
    return [], "edgar"


def recent_filings() -> list[dict]:
    if MODE == "live":
        try:
            live = _backend.recent_filings()
            if live:
                return live
        except Exception:
            pass
    return demo_data.recent_filings()


def example_questions() -> list[str]:
    return demo_data.EXAMPLE_QUESTIONS


def rate(query_id, value: int) -> None:
    """Persist a thumbs rating when the backend is live; no-op in demo."""
    if MODE == "live" and query_id:
        try:
            _backend.rate(query_id, value)
        except Exception:
            pass


def can_ingest() -> bool:
    return MODE == "live"


def ingest(ticker: str, api_key: str | None = None) -> dict:
    """Lazy ingestion of one company. Blocking; a minute or three."""
    return _backend.ingest(ticker, api_key=api_key)


def answer(question: str, session_id: str = "", api_key: str | None = None,
           on_event=None, on_token=None) -> dict:
    """api_key is the user's session-scoped BYOK key, passed through for this
    one call and never stored or logged here. on_event receives progress
    labels; on_token receives generation text deltas for live streaming."""
    if MODE == "live":
        return _backend.answer(question, session_id=session_id, api_key=api_key,
                               on_event=on_event, on_token=on_token)
    return demo_data.answer(question)
