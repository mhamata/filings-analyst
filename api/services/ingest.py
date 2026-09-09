"""Public ingestion as a stream (contract section 6).

``fa.ingest.ingest_ticker`` emits bounded phase/filing progress and runs for minutes,
so the stream includes status frames, keepalives, and one done or error frame.
The work runs on a detached worker and finishes even if the client leaves:
each filing commits on its own, and the claims it holds must be released.
"""
from __future__ import annotations

import logging
import os
import threading
from collections.abc import AsyncIterator, Mapping
from typing import Any

import anyio

from api import runtime, streaming
from api.runtime import DataUnavailable
from api.services import console, keys
from api.sse import run_detached, safe_close, safe_put
from api.streaming import EventQueue
from fa.ingestion_budget import IngestionBudgetError
from fa.public_ingestion import IngestionMaintenance, IngestionPolicyChanged, require_no_transfer

log = logging.getLogger(__name__)

OPERATOR_ONLY_MESSAGE = "Ingestion is operator-only on this deployment."
KEY_REQUIRED_MESSAGE = ("This shared deployment ingests new companies with your own OpenAI key; "
                        "add one in settings first.")
FAILED_MESSAGE = "Ingestion could not be completed. Retry later or contact the operator."
WORKING_DETAIL = "Discovering five years of supported filings, loading XBRL facts, and indexing within the reviewed allowance."
WORKING_LABEL = "Ingesting {ticker}"
DONE_LABEL = "Ingested {filings} filings, {chunks:,} chunks, {facts:,} facts"
BUSY_MESSAGE = "Ingestion is busy; try again in a few minutes."
DUPLICATE_MESSAGE = "Ingestion of {ticker} is already running; check back in a few minutes."
PUBLIC_INGEST_MAX_CONCURRENT = int(os.environ.get("PUBLIC_INGEST_MAX_CONCURRENT", "2"))


class IngestSlots:
    """A few public ingestions at a time, one per company: each holds a
    worker thread and EDGAR budget for minutes, and a repeat for the same
    symbol would only fight the first one for filing claims."""

    def __init__(self, limit: int = PUBLIC_INGEST_MAX_CONCURRENT) -> None:
        self.limit = max(1, limit)
        self._running: set[str] = set()
        self._lock = threading.Lock()

    def acquire(self, ticker: str) -> str:
        """``ok``, ``duplicate`` (this symbol is running) or ``busy`` (no slot)."""
        with self._lock:
            if ticker in self._running:
                return "duplicate"
            if len(self._running) >= self.limit:
                return "busy"
            self._running.add(ticker)
            return "ok"

    def release(self, ticker: str) -> None:
        with self._lock:
            self._running.discard(ticker)

    def running(self) -> set[str]:
        with self._lock:
            return set(self._running)

    def clear(self) -> None:
        with self._lock:
            self._running.clear()


slots = IngestSlots()


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def check_gates(ticker: str) -> str:
    """The pre-stream gates, in contract order; returns the normalized
    symbol. ``DataUnavailable`` is the app's 503, ``LookupError`` its 404."""
    if not runtime.can_ingest():
        raise DataUnavailable("ingestion", runtime.ingestion_unavailable_reason() or OPERATOR_ONLY_MESSAGE)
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
        "embedding_budget": result.get("embedding_budget"),
        "stopped_reason": result.get("stopped_reason"),
        "remaining_filings": _int(result.get("remaining_filings")),
        "since_date": result.get("since_date"),
        **{field: _int(result.get(field)) for field in
           ("scoped_filings", "indexed_filings", "scope_gaps", "protected_filings")},
    }


def run_ingest(backend: Any, ticker: str, api_key: str | None, policy: dict, queue: EventQueue) -> None:
    """Worker thread entry point: ingest, report, close. Never raises."""
    try:
        require_no_transfer()
        result = backend.ingest(ticker, api_key=api_key, policy=policy,
                                progress=lambda label, detail: safe_put(
                                    queue, "status", {"label": label, "detail": detail}))
        safe_put(queue, "done", sanitized_result(result, ticker))
    except (IngestionMaintenance, IngestionPolicyChanged) as error:
        safe_put(queue, "error", {"error_code": "ingestion_unavailable", "message": str(error)})
    except IngestionBudgetError as error:
        safe_put(queue, "error", {"error_code": "embedding_budget", "message": str(error)})
    except Exception as error:
        # The type only in the message; redaction covers the traceback.
        log.warning("ingestion of %s raised %s", ticker, type(error).__name__, exc_info=error)
        safe_put(queue, "error", {"error_code": "ingest_failed", "message": FAILED_MESSAGE})
    finally:
        slots.release(ticker)
        safe_close(queue)


def _keepalive(value: float | None) -> float:
    return streaming.KEEPALIVE_SECONDS if value is None else value


async def stream(ticker: str, *, backend: Any, api_key: str | None, policy: dict,
                 keepalive: float | None = None) -> AsyncIterator[str]:
    """status, keepalives, then done or error. ``ticker`` has passed
    :func:`check_gates`; the key gate is a frame because the shared
    deployment's answer is a setting the client can fix and retry."""
    try:
        require_no_transfer()
    except IngestionMaintenance as error:
        yield streaming.frame("error", {"error_code": "ingestion_unavailable", "message": str(error)})
        return
    if not api_key:
        yield streaming.frame("error", {"error_code": "api_key_required",
                                        "message": KEY_REQUIRED_MESSAGE})
        return
    if api_key:
        # A key that OpenAI rejects would mark every pending filing failed
        # for good; one models call settles it before any filing is touched.
        ok, message = ((False, keys.FORMAT_MESSAGE) if not keys.looks_like_key(api_key)
                       else await anyio.to_thread.run_sync(keys.validate, api_key))
        if not ok:
            yield streaming.frame("error", {"error_code": "api_key_invalid", "message": message})
            return
    slot = slots.acquire(ticker)
    if slot != "ok":
        message = DUPLICATE_MESSAGE.format(ticker=ticker) if slot == "duplicate" else BUSY_MESSAGE
        yield streaming.frame("error", {"error_code": "ingest_busy", "message": message})
        return
    queue = EventQueue()
    queue.put("status", {"label": WORKING_LABEL.format(ticker=ticker), "detail": WORKING_DETAIL})
    run_detached(run_ingest, backend, ticker, api_key, dict(policy), queue)
    async for text in streaming.sse_frames(queue, _keepalive(keepalive)):
        yield text
