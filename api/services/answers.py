"""The answer stream: pipeline callbacks become server-sent events, the
session quota is charged before the call and refunded for outcomes that
gave no answer, and every result is normalized to the contract before it
leaves the server.

``fa.pipeline.answer`` is synchronous and reports progress through
callbacks on the thread it runs on. The stream generator runs on the event
loop; the pipeline runs on a detached worker (``api.sse.run_detached``) whose
callbacks put frames on an ``EventQueue``. Draft text never crosses: the
token callback keeps a word count and nothing else.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Mapping
from typing import Any

import anyio

from api import runtime, session, streaming
from api.runtime import AppMode
from api.schemas import AnswerRequest
from api.services import console, documents
from api.sse import run_detached, safe_close, safe_put
from api.streaming import EventQueue
from fa import demo_data, filing_scope as scopes
from fa.present import chat, presentation
from fa.present.safety import SEC_HOSTS, safe_https_url
from fa.provider_errors import is_provider_auth_failure

log = logging.getLogger(__name__)

# ui/data.answer's words, kept as they are (the dash is existing copy).
DEMO_PREFIX = "Synthetic demo fixture — not company-reported or SEC-sourced.\n\n"
DEMO_SOURCE_STATE = "synthetic_fixture"
ANSWER_FAILED_MESSAGE = "The answer service could not complete this question. Please retry."
ANSWER_FAILED_EVENT = {"route": "service_error", "error_code": "answer_failed",
                       "message": ANSWER_FAILED_MESSAGE}
START_NODE = "start"
# A label the pipeline emits that no node in EVENT_LABELS owns (a cache
# replay, a future node) still gets a status frame under this node name.
UNKNOWN_NODE = "node"
PROGRESS_STEP_WORDS = 25

# Never serialized: telemetry, eval context, and internal bookkeeping.
SERVER_ONLY_KEYS = ("rule_events", "context_blocks", "timings", "selected_accessions", "filing_scope_violation")
ENRICHMENT_SERVER_ONLY_KEYS = ("usage", "dropped_examples")
USAGE_TOTAL_KEYS = ("input_tokens", "output_tokens", "total_tokens", "cached_tokens",
                    "web_search_calls")
# What an error result from ``_error_result`` or a cache hit lacks.
RESULT_DEFAULTS: dict[str, Any] = {
    "answer": "", "route": "narrative", "tier": None, "suggestions": [], "latency_ms": 0,
    "can_rate": False, "verification_failed": False, "evidence_unavailable": False,
    "outside_corpus_transcript": False, "error_code": None, "source_state": "unavailable",
    "cost_usd": None, "cache_hit": False, "conversation_continuable": True,
    "omitted_sentences": 0, "omitted_details": [], "citations_repaired": 0,
    "next_actions": [], "report": None, "query_id": None,
}
_LABEL_TO_NODE = {label: node for node, label in chat.EVENT_LABELS.items()}


# ------------------------------------------------------------- normalize --


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _usage_totals(usage: Any) -> dict[str, int]:
    """Token totals only; the per-model map is operator telemetry."""
    totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    if not isinstance(usage, Mapping):
        return totals
    for key in USAGE_TOTAL_KEYS:
        if usage.get(key) is not None:
            totals[key] = _int(usage[key])
    return totals


def _safe_citation(citation: Mapping) -> dict:
    """Filing links are sec.gov https or nothing: the client never validates
    a URL, it renders a link or a plain label."""
    clean = dict(citation)
    clean["url"] = safe_https_url(citation.get("url"), expected_hosts=SEC_HOSTS)
    clean["source_url"] = safe_https_url(citation.get("source_url"), expected_hosts=SEC_HOSTS)
    return clean


def sanitize_enrichment(enrichment: Any) -> dict | None:
    """The web card minus provider telemetry, with any-host https source
    links (rejected ones become null)."""
    if not isinstance(enrichment, Mapping):
        return None
    clean = {key: value for key, value in enrichment.items()
             if key not in ENRICHMENT_SERVER_ONLY_KEYS}
    sources = []
    for source in clean.get("sources") or []:
        if not isinstance(source, Mapping):
            continue
        safe = dict(source)
        safe["url"] = safe_https_url(source.get("url"))
        sources.append(safe)
    clean["sources"] = sources
    return clean


def _safe_report(report: Any) -> dict | None:
    """The report as built, except that its facts-table links pass the same
    sec.gov allowlist as citations (rejected ones become null)."""
    if not isinstance(report, Mapping):
        return None
    clean = dict(report)
    sources = []
    for row in clean.get("sources") or []:
        if not isinstance(row, Mapping):
            continue
        safe = dict(row)
        safe["url"] = safe_https_url(row.get("url"), expected_hosts=SEC_HOSTS)
        sources.append(safe)
    if "sources" in clean or sources:
        clean["sources"] = sources
    return clean


def _offers_free_retry(result: Mapping) -> bool:
    """A retry or console switch the answer itself suggested is free once."""
    actions = result.get("next_actions") or []
    return any(isinstance(action, Mapping) and action.get("kind") in ("retry", "switch_ticker")
               for action in actions)


def _tickers(result: Mapping, context_ticker: str | None) -> list[str]:
    raw = result.get("tickers")
    tickers = ([str(ticker).strip().upper() for ticker in raw if str(ticker).strip()]
               if isinstance(raw, (list, tuple)) else [])
    if tickers:
        return list(dict.fromkeys(tickers))
    return [context_ticker] if context_ticker else []


def normalize_result(raw: Any, *, context_ticker: str | None, is_synthetic: bool, charged: bool,
                     questions_asked: int, question_limit: int,
                     directory: Mapping[str, str] | None = None,
                     can_ingest: bool = False) -> dict:
    """Contract section 3 for one pipeline result: server-only keys gone,
    URLs safe, defaults filled, the API's additions set, and the
    presentation built from the cleaned result."""
    result = dict(raw) if isinstance(raw, Mapping) else {}
    for key in SERVER_ONLY_KEYS:
        result.pop(key, None)
    result["citations"] = [_safe_citation(citation) for citation in (result.get("citations") or [])
                           if isinstance(citation, Mapping)]
    result["enrichment"] = sanitize_enrichment(result.get("enrichment"))
    result["report"] = _safe_report(result.get("report"))
    result["usage"] = _usage_totals(result.get("usage"))
    result["tickers"] = _tickers(result, context_ticker)
    for key, default in RESULT_DEFAULTS.items():
        if result.get(key) is None:
            result[key] = default
    result["is_synthetic"] = bool(is_synthetic or result.get("is_synthetic"))
    result["charged"] = bool(charged)
    result["questions_asked"] = int(questions_asked)
    result["question_limit"] = int(question_limit)
    result["presentation"] = presentation.build(result, directory=directory, can_ingest=can_ingest)
    return result


def name_directory() -> dict[str, str]:
    """Casefolded company name to ticker, for citations that name a company
    but carry no ticker. A directory failure costs a chip, not the answer."""
    try:
        rows = console.directory()
    except Exception:
        return {}
    return {str(meta.get("name") or "").casefold(): ticker
            for ticker, meta in rows.items() if isinstance(meta, Mapping) and meta.get("name")}


# ------------------------------------------------------------------ demo --


def demo_result(question: str, context_ticker: str | None) -> dict:
    """ui/data.answer's demo branch: scoped to the console symbol when the
    question names no company, labelled synthetic, never rated."""
    explicit = demo_data.find_tickers(question)
    scoped = question if explicit or not context_ticker else f"{context_ticker}: {question}"
    result = dict(demo_data.answer(scoped))
    result["answer"] = DEMO_PREFIX + str(result.get("answer") or "")
    result.update(is_synthetic=True, query_id=None, can_rate=False,
                  tickers=explicit or ([context_ticker] if context_ticker else []),
                  source_state=DEMO_SOURCE_STATE)
    return result


def _start_frame() -> str:
    return streaming.frame("status", {"label": chat.READING_LABEL, "node": START_NODE, "draft": 0})


def _quota_error(limit: int) -> dict:
    return {"route": "quota_exceeded", "error_code": "session_question_limit",
            "message": chat.session_limit_message(limit)}


def validate_filing_scope(request: AnswerRequest) -> scopes.ValidatedScope | None:
    if request.filing_scope is None:
        return None
    scope = scopes.request_scope(request.filing_scope, request.context_ticker)
    status = runtime.runtime_status()
    if status.effective_mode is not AppMode.DEMO:
        if not status.live_ready:
            raise scopes.ScopeUnavailable("The exact filing sources cannot be validated while live filing data is unavailable.", status=503)
        return scopes.validate_live(scope)
    selected = [(filing, chunks) for filing, _document, _text, chunks in documents._demo_sources()
                if filing["ticker"] == scope.ticker and filing["accession"] in scope.accessions]
    if {filing["accession"] for filing, chunks in selected if chunks} != set(scope.accessions):
        raise scopes.ScopeUnavailable("The selected synthetic filing is unavailable for this company. No other example was substituted.")
    return scopes.ValidatedScope(scope, selected[0][0]["cik"], tuple(scopes.ScopedFiling(
        accession=filing["accession"], form=filing["form"], filing_date=str(filing["filing_date"]),
        report_date=str(filing["report_date"]), indexed_passages=len(chunks)) for filing, chunks in selected))


def _scoped_demo_result(request: AnswerRequest, scope: scopes.ValidatedScope) -> dict:
    """Demonstrate exact source attachment with quotes, not a pretend AI brief."""
    citations, lines = [], []
    words = {word.casefold().strip(".,?!") for word in request.question.split() if len(word) > 3}
    for filing, document, _text, chunks in documents._demo_sources():
        if filing["ticker"] != scope.request.ticker or filing["accession"] not in scope.request.accessions:
            continue
        ranked = sorted(chunks, key=lambda chunk: -sum(word in chunk["content"].casefold() for word in words))
        for chunk in ranked[:2]:
            number = len(citations) + 1
            text = chunk["content"]
            citations.append({"n": number, "ticker": filing["ticker"], "cik": filing["cik"], "company": filing["company"],
                "header": f"Synthetic {filing['form']} · {chunk['section_label']}", "accession": filing["accession"],
                "form": filing["form"], "filed_date": str(filing["filing_date"]), "period_end": str(filing["report_date"]),
                "section": chunk["section_label"], "chunk_ids": [chunk["id"]], "document_id": document["id"], "snippet": text[:180],
                "evidence_span": {"kind": "filing_text", "text": text, "chunk_ids": [chunk["id"]]}})
            lines.append(f"{filing['accession']} · Item {chunk['section_label']}: {text[:550]} [{number}]")
    return scopes.guard_result({"answer": DEMO_PREFIX + "Selected synthetic source excerpts demonstrate filing scope. They are not an AI-generated filing brief.\n\n" + "\n\n".join(lines),
        "route": "narrative", "citations": citations, "source_state": DEMO_SOURCE_STATE,
        "tickers": [scope.request.ticker], "can_rate": False, "suggestions": [], "enrichment": None}, scope.state())


def demo_frames(request: AnswerRequest, *, session_id: str, charged: bool, limit: int,
                filing_scope: scopes.ValidatedScope | None = None) -> list[str]:
    """status, answer, done for a synthetic answer; no thread, no pipeline.
    The quota counts demo questions too, and gives them back by route."""
    result = _scoped_demo_result(request, filing_scope) if filing_scope else demo_result(request.question, request.context_ticker)
    shared = {"context_ticker": request.context_ticker, "is_synthetic": True,
              "question_limit": limit, "directory": name_directory(),
              "can_ingest": runtime.can_ingest()}
    frames = [_start_frame(), streaming.frame("answer", normalize_result(
        result, charged=charged, questions_asked=session.quota.asked(session_id), **shared))]
    if charged and chat.should_refund(result):
        session.quota.refund(session_id)
        charged = False
    frames.append(streaming.frame("done", normalize_result(
        result, charged=charged, questions_asked=session.quota.asked(session_id), **shared)))
    return frames


# ------------------------------------------------------------------ live --


class AnswerRun:
    """One live question on the worker thread: the pipeline's callbacks,
    then the quota settlement and the final frame. ``run`` never raises."""

    def __init__(self, request: AnswerRequest, *, session_id: str, api_key: str | None,
                 queue: EventQueue, charged: bool, limit: int, filing_scope: scopes.ValidatedScope | None = None) -> None:
        self.request = request
        self.session_id = session_id
        self.api_key = api_key
        self.queue = queue
        self.charged = charged
        self.limit = limit
        self.filing_scope = filing_scope.state() if filing_scope else None
        self._scope_failed = False
        self.drafts = 0
        self.words = 0
        self._reported_steps = 0
        self._directory: dict[str, str] | None = None
        self._can_ingest: bool | None = None

    # -- normalization inputs, resolved once on the worker thread --

    def _presentation_inputs(self) -> dict:
        if self._directory is None:
            self._directory = name_directory()
        if self._can_ingest is None:
            self._can_ingest = runtime.can_ingest()
        return {"directory": self._directory, "can_ingest": self._can_ingest}

    def _normalized(self, result: Any, *, charged: bool) -> dict:
        result = self._guarded(result)
        return normalize_result(
            result, context_ticker=self.request.context_ticker, is_synthetic=False,
            charged=charged, questions_asked=session.quota.asked(self.session_id),
            question_limit=self.limit, **self._presentation_inputs())

    def _guarded(self, result: Any) -> dict:
        guarded = scopes.guard_result(result if isinstance(result, Mapping) else {}, self.filing_scope)
        if guarded.get("filing_scope_violation"):
            self._scope_failed = True
        return {**guarded, **scopes.withheld_result(self.filing_scope)} if self._scope_failed and self.filing_scope else guarded

    # -- pipeline callbacks (worker thread) --

    def on_event(self, label: str) -> None:
        label = str(label)
        if label == chat.DRAFT_EVENT:
            # The label arrives when a draft finishes; the next draft's words
            # count from zero.
            self.drafts += 1
            self.words = 0
            self._reported_steps = 0
        safe_put(self.queue, "status", {"label": label,
                                        "node": _LABEL_TO_NODE.get(label, UNKNOWN_NODE),
                                        "draft": self.drafts})

    def on_token(self, delta: str) -> None:
        # Count only: the draft may still be retracted by the verifier.
        self.words += len(str(delta).split())
        steps = self.words // PROGRESS_STEP_WORDS
        if steps <= self._reported_steps:
            return
        self._reported_steps = steps
        safe_put(self.queue, "progress", {"words": self.words})

    def on_answer(self, partial: Mapping) -> None:
        # The pipeline swallows callback errors; log here or the frame just vanishes.
        try:
            safe_put(self.queue, "answer", self._normalized(partial, charged=self.charged))
        except Exception:
            log.exception("the answer frame could not be built")

    def on_background(self, card: Mapping) -> None:
        if self.filing_scope:
            return
        safe_put(self.queue, "background", {"enrichment": sanitize_enrichment(card)})

    # -- the call --

    def _pipeline_session_id(self) -> str:
        # The pipeline hashes this for the checkpoint thread: a new
        # conversation is a fresh thread, the quota stays on the session.
        return f"{self.session_id}:{self.request.conversation_id}"

    def _enrich(self) -> bool:
        if self.filing_scope:
            return False
        # Always an explicit bool: the pipeline's own default for None differs
        # from the deployment default the runtime reports.
        if self.request.enrich is not None:
            return bool(self.request.enrich)
        return runtime.web_enrichment_default()

    def _refund(self) -> None:
        if not self.charged:
            return
        session.quota.refund(self.session_id)
        self.charged = False

    def run(self, backend: Any) -> None:
        """Worker thread entry point: call the pipeline, settle, close.
        Exactly one terminal frame leaves, whatever raises."""
        try:
            scope_options = {"filing_scope": self.request.filing_scope.model_dump()} if self.request.filing_scope else {}
            final = backend.answer(
                self.request.question, session_id=self._pipeline_session_id(),
                api_key=self.api_key, on_event=self.on_event, on_token=self.on_token,
                on_answer=self.on_answer, context_ticker=self.request.context_ticker,
                enrich=self._enrich(), web_tiers=self.request.web_tiers,
                on_background=self.on_background, **scope_options)
            self._settle(final)
        except Exception as error:
            self._refund()
            safe_put(self.queue, "error", self._failure_event(error))
        finally:
            safe_close(self.queue)

    def _failure_event(self, error: Exception) -> dict:
        """The error frame for a pipeline that raised. A rejected key gets
        its own code and words; anything else is the generic retry."""
        if is_provider_auth_failure(error):
            # No traceback: the provider's message quotes part of the key.
            log.warning("answer provider rejected the %s key", "visitor" if self.api_key else "operator")
            return chat.provider_auth_failure(user_key=bool(self.api_key))
        # The type only in the message; redaction covers the traceback.
        log.warning("answer pipeline raised %s", type(error).__name__, exc_info=error)
        return dict(ANSWER_FAILED_EVENT)

    def _settle(self, final: Any) -> None:
        final = self._guarded(final)
        if isinstance(final, Mapping):
            if chat.should_refund(final):
                self._refund()
            if _offers_free_retry(final):
                session.free_retries.grant(self.session_id)
            session.query_owners.remember(self.session_id, final.get("query_id"))
        safe_put(self.queue, "done", self._normalized(final, charged=self.charged))


def _keepalive(value: float | None) -> float:
    # Read at call time so a deployment (or a test) can tune the interval.
    return streaming.KEEPALIVE_SECONDS if value is None else value


async def stream(request: AnswerRequest, *, session_id: str, api_key: str | None,
                 keepalive: float | None = None, filing_scope: scopes.ValidatedScope | None = None) -> AsyncIterator[str]:
    """The frames for one question, in contract order.

    Stops being produced when the client goes away; the pipeline keeps
    running on its detached worker and settles the quota on its own.
    """
    if request.filing_scope and filing_scope is None:
        try:
            filing_scope = await anyio.to_thread.run_sync(lambda: validate_filing_scope(request))
        except scopes.ScopeUnavailable as error:
            yield streaming.frame("error", {"route": "invalid_request", "error_code": error.code, "message": str(error)})
            return
    limit = runtime.question_limit()
    # A free re-ask is spent from a token the previous answer granted; a
    # bare ``charge: false`` is charged like any other question.
    free = not request.charge and session.free_retries.consume(session_id)
    charged = False if free else session.quota.charge(session_id, limit)
    if not free and not charged:
        yield streaming.frame("error", _quota_error(limit))
        return
    # Readiness and the directory can touch Postgres or EDGAR: never on the loop.
    status = await anyio.to_thread.run_sync(runtime.runtime_status)
    if status.effective_mode is AppMode.DEMO:
        frames = await anyio.to_thread.run_sync(
            lambda: demo_frames(request, session_id=session_id, charged=charged, limit=limit, filing_scope=filing_scope))
        for text in frames:
            yield text
        return
    try:
        backend = await anyio.to_thread.run_sync(runtime.require_live_backend, "answer service")
    except runtime.DataUnavailable:
        # Readiness was checked before the stream opened; this is the race.
        if charged:
            session.quota.refund(session_id)
        yield streaming.frame("error", dict(ANSWER_FAILED_EVENT))
        return
    queue = EventQueue()
    queue.put("status", {"label": chat.READING_LABEL, "node": START_NODE, "draft": 0})
    run = AnswerRun(request, session_id=session_id, api_key=api_key, queue=queue,
                    charged=charged, limit=limit, filing_scope=filing_scope)
    run_detached(run.run, backend)
    async for text in streaming.sse_frames(queue, _keepalive(keepalive)):
        yield text
