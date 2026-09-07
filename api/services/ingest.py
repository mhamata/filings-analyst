"""Public ingestion as a stream (contract section 6).

``fa.ingest.ingest_ticker`` has no progress callback and runs for minutes,
so the stream is a status frame, keepalives, and one done or error frame.
The work runs on a detached worker and finishes even if the client leaves:
each filing commits on its own, and the claims it holds must be released.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Mapping
from typing import Any

from api import runtime, streaming
from api.runtime import DataUnavailable
from api.services import console
from api.sse import run_detached, safe_put
from api.streaming import EventQueue

log = logging.getLogger(__name__)

OPERATOR_ONLY_MESSAGE = "Ingestion is operator-only on this deployment."
KEY_REQUIRED_MESSAGE = ("This shared deployment ingests new companies with your own OpenAI key; "
                        "add one in settings first.")
FAILED_MESSAGE = "Ingestion could not be completed. Retry later or contact the operator."
WORKING_DETAIL = "Fetching filings, loading XBRL facts, embedding sections. A minute or three."
WORKING_LABEL = "Ingesting {ticker}"
DONE_LABEL = "Ingested {filings} filings, {chunks:,} chunks, {facts:,} facts"


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def check_gates(ticker: str) -> str:
    """The pre-stream gates, in contract order; returns the normalized
    symbol. ``DataUnavailable`` is the app's 503, ``LookupError`` its 404."""
    if not runtime.can_ingest():
        raise DataUnavailable("ingestion", OPERATOR_ONLY_MESSAGE)
    symbol = ticker.strip().upper()
    if symbol not in console.directory():
        raise LookupError(f"Unknown ticker: {symbol}")
    return symbol


def _safe_attempt(attempt: Mapping) -> dict:
    # error.message is raw provider or SEC text; the type and whether a
    # retry is worth it are all the client needs.
    error = attempt.get("error")
    safe_error = ({"error_type": str(error.get("error_type") or ""),
                   "transient": bool(error.get("transient"))}
                  if isinstance(error, Mapping) else None)
    return {"accession": str(attempt.get("accession") or ""),
            "state": str(attempt.get("state") or ""),
            "chunks": _int(attempt.get("chunks")),
            "error": safe_error}


def sanitized_result(raw: Any, ticker: str) -> dict:
    """The done frame: ``ingest_ticker``'s dict with attempt errors reduced
    to type and transience, plus the label the shell showed."""
    result = raw if isinstance(raw, Mapping) else {}
    ingested = _int(result.get("filings_ingested"))
    chunks = _int(result.get("chunks"))
    facts = _int(result.get("fact_rows"))
    readiness = result.get("readiness")
    return {
        "ticker": str(result.get("ticker") or ticker),
        "filings_registered": _int(result.get("filings_registered")),
        "filings_ingested": ingested,
        "failed": _int(result.get("failed")),
        "chunks": chunks,
        "fact_rows": facts,
        "readiness": dict(readiness) if isinstance(readiness, Mapping) else {},
        "attempts": [_safe_attempt(attempt) for attempt in (result.get("attempts") or [])
                     if isinstance(attempt, Mapping)],
        "label": DONE_LABEL.format(filings=ingested, chunks=chunks, facts=facts),
    }


def run_ingest(backend: Any, ticker: str, api_key: str | None, queue: EventQueue) -> None:
    """Worker thread entry point: ingest, report, close. Never raises."""
    try:
        result = backend.ingest(ticker, api_key=api_key)
    except Exception as error:
        # The type only: an upstream message could echo a key.
        log.warning("ingestion of %s raised %s", ticker, type(error).__name__)
        safe_put(queue, "error", {"error_code": "ingest_failed", "message": FAILED_MESSAGE})
    else:
        safe_put(queue, "done", sanitized_result(result, ticker))
    finally:
        queue.close()


def _keepalive(value: float | None) -> float:
    return streaming.KEEPALIVE_SECONDS if value is None else value


async def stream(ticker: str, *, backend: Any, api_key: str | None,
                 keepalive: float | None = None) -> AsyncIterator[str]:
    """status, keepalives, then done or error. ``ticker`` has passed
    :func:`check_gates`; the key gate is a frame because the shared
    deployment's answer is a setting the client can fix and retry."""
    if runtime.require_user_key() and not api_key:
        yield streaming.frame("error", {"error_code": "api_key_required",
                                        "message": KEY_REQUIRED_MESSAGE})
        return
    queue = EventQueue()
    queue.put("status", {"label": WORKING_LABEL.format(ticker=ticker), "detail": WORKING_DETAIL})
    run_detached(run_ingest, backend, ticker, api_key, queue)
    async for text in streaming.sse_frames(queue, _keepalive(keepalive)):
        yield text
