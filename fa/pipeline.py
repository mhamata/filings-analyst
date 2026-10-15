"""The seam between the UI and the graph. ui/data.py imports exactly this.

Contract (mirrors ui.demo_data.answer, so the UI needs no changes):

    answer(question, session_id, api_key=None, on_event=None) ->
        {"answer", "route", "tier", "citations": [{n, header, snippet, url}],
         "latency_ms"}

Also serves the dashboard from real XBRL facts (overview, metric_series) once
a company is ingested. Nothing here connects to the database at import time:
the UI imports this module at startup to decide demo vs live, and that import
must always succeed.

The compiled graph is process-wide, while its Postgres checkpointer borrows
short-lived connections from a bounded pool. Request execution is bounded but
not serialized: independent sessions can run concurrently.
"""
from __future__ import annotations

import logging

from collections import defaultdict
import hashlib
import json
import math
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlparse

from langchain_core.callbacks import BaseCallbackHandler
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from fa import analytics, db, facts, fiscal, fiscal_identity, model_budget, operations, privacy, rule_events, statements
from fa import clarify, filing_scope as scopes, provider_errors
from fa.config import settings
from fa.edgar_client import EdgarClient
from fa.feedback import RATING_COMMENT_MAX_CHARS, RATING_REASONS
from fa.graph import (BYOK_KEY, ENRICH_ENABLED, ENRICH_ON_PARTIAL, ENRICH_TIERS,
                      build_graph)
from fa.ingestion_jobs import company_readiness
from fa.present.chat import provider_auth_failure
from fa.statement_coverage import read_statement_coverage
from fa import earnings

_graph = None
_standalone_graph = None
_checkpoint_pool: ConnectionPool | None = None
_graph_init_lock = threading.Lock()
_standalone_graph_init_lock = threading.Lock()
_agent_graph_init_lock = threading.Lock()

if settings.answer_max_concurrency < 1:
    raise ValueError("ANSWER_MAX_CONCURRENCY must be at least 1")
if settings.checkpoint_pool_size < 1:
    raise ValueError("CHECKPOINT_POOL_SIZE must be at least 1")
_answer_slots = threading.BoundedSemaphore(settings.answer_max_concurrency)

log = logging.getLogger(__name__)

_PROMPT_VERSION = "filings-answer-v2"
_CONFIG_VERSION = "pooled-graph-v2"
_OPERATOR_SPEND_LOCK = 7_640_913_217
_RESPONSE_CACHE_LOCK = 7_640_913_218

_EVENT_LABELS = {
    "rewrite": "Restating the question",
    "analyze": "Analyzing the question",
    "facts": "Checking XBRL facts",
    "statement_analysis": "Building the statements",
    "retrieve": "Searching the filings",
    "generate": "Drafting with citations",
    "verify": "Verifying the numbers",
    "enrich": "Searching the web for background",
    "refuse": "Declining",
    "finish": "Assembling citations",
}

_NO_KEY_ANSWER = ("No OpenAI API key is available. Add your key in the sidebar "
                  "(kept in session memory only) to ask live questions, or run "
                  "the server with OPENAI_API_KEY set.")

_BYOK_REQUIRED_ANSWER = (
    "This shared demo answers questions with your own OpenAI API key, so "
    "nobody's budget is spent but yours. Add a project-scoped key with a "
    "monthly cap in the sidebar; it stays in session memory, is sent only to "
    "OpenAI, and is never stored. The dashboards above are free to explore "
    "without a key.")


def _effective_key(api_key: str | None) -> str | None:
    """The key a request may use. In shared mode the operator's key is off
    the table: user key or nothing."""
    if settings.require_user_key:
        return api_key
    return api_key or (settings.openai_api_key or None)


def _operator_key_is_in_use(api_key: str | None) -> bool:
    return bool(not settings.require_user_key and not api_key and settings.openai_api_key)


def _usage_identity(
    key: str,
    *,
    operator_funded: bool,
    session_id: str = "",
) -> str:
    """Stable quota identity without retaining keys or browser identifiers.

    BYOK users deliberately carry their quota with their payer key across a
    browser refresh. Operator-funded traffic is isolated per browser session;
    the global dollar ceiling is still enforced by summing every daily row.
    """
    if operator_funded:
        session_digest = privacy.stable_session_identifier(session_id).split(":")[-1]
        return f"operator-session:{session_digest}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return f"byok:{digest}"


def _create_checkpoint_pool() -> ConnectionPool:
    pool = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=settings.checkpoint_pool_size,
        kwargs={
            "autocommit": True,
            "row_factory": dict_row,
            "prepare_threshold": 0,
        },
        open=False,
        timeout=settings.checkpoint_pool_timeout_seconds,
        name="answer-checkpoints",
    )
    pool.open(wait=True, timeout=settings.checkpoint_pool_timeout_seconds)
    return pool


def _build_pooled_graph() -> tuple[Any, ConnectionPool]:
    """Build completely before publishing either global to other threads."""
    from langgraph.checkpoint.postgres import PostgresSaver

    pool = _create_checkpoint_pool()
    try:
        saver = PostgresSaver(pool)
        saver.setup()  # idempotent, guarded so startup races cannot duplicate it
        return build_graph(checkpointer=saver), pool
    except Exception:
        pool.close()
        raise


def _get_graph():
    global _graph, _checkpoint_pool
    if _graph is not None:
        return _graph
    with _graph_init_lock:
        if _graph is None:
            graph, pool = _build_pooled_graph()
            _graph = graph
            _checkpoint_pool = pool
    return _graph


def _get_standalone_graph():
    """A process-wide graph with no checkpoint or conversation state."""
    global _standalone_graph
    if _standalone_graph is not None:
        return _standalone_graph
    with _standalone_graph_init_lock:
        if _standalone_graph is None:
            _standalone_graph = build_graph(checkpointer=None)
    return _standalone_graph


def _get_agent_graph():
    global _agent_graph
    if _agent_graph is not None:
        return _agent_graph
    with _agent_graph_init_lock:
        if _agent_graph is None:
            from fa.agent_graph import build_agent_graph
            _agent_graph = build_agent_graph()
    return _agent_graph


def readiness() -> dict[str, Any]:
    """Typed serving contract: warnings do not make usable evidence unavailable."""
    snapshot = operations.serving_readiness_snapshot()
    ready = snapshot.ready
    warnings = [
        message
        for present, message in (
            (snapshot.has_ingestion_failures,
             operations.INGESTION_FAILURE_WARNING),
            (snapshot.has_pending_filings,
             operations.PENDING_FILINGS_WARNING),
            (snapshot.has_skipped_filings,
             operations.SKIPPED_FILINGS_WARNING),
        )
        if present
    ]
    if ready:
        message = "The filing corpus is ready."
        if warnings:
            message += " " + " ".join(warnings)
    else:
        message = "The filing database is unavailable or not ready."
        if snapshot.database == "available" and snapshot.reasons:
            message = " ".join(snapshot.reasons)
    return {
        "ready": ready,
        "code": snapshot.status if ready else "backend_not_ready",
        "message": message,
        "warnings": warnings,
        "details": snapshot.as_dict(),
    }


def _error_result(message: str, route: str, error_code: str,
                  *, latency_ms: int = 0, steps: int | None = None) -> dict:
    result = {
        "answer": message,
        "route": route,
        "tier": None,
        "citations": [],
        "suggestions": [],
        "enrichment": None,
        "selected_accessions": [],
        "latency_ms": latency_ms,
        "query_id": None,
        "can_rate": False,
        "source_state": "unavailable",
        "verification_failed": error_code == "verification_failed",
        "evidence_unavailable": error_code == "evidence_unavailable",
        "outside_corpus_transcript": error_code == "outside_corpus_transcript",
        "error_code": error_code,
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
                  "models": {}},
        # A busy or failed service is worth one click to retry; a rejected
        # request is not.
        "next_actions": ([{"kind": "retry"}]
                         if route in {"service_busy", "service_error"} else []),
    }
    if steps is not None:
        result["steps"] = steps
    return result


def _provider_auth_result(*, operator_funded: bool, latency_ms: int,
                          steps: int | None = None) -> dict:
    """The provider rejected the key, so asking again with the same key
    cannot help. The operator's key needs the operator: that card offers
    nothing to click. A visitor can fix their key in the key box and retry."""
    failure = provider_auth_failure(user_key=not operator_funded)
    result = _error_result(failure["message"], failure["route"], failure["error_code"],
                           latency_ms=latency_ms, steps=steps)
    result["next_actions"] = [] if operator_funded else [{"kind": "retry"}]
    return result


def _log_provider_auth(session_id: str, *, operator_funded: bool) -> None:
    # No traceback: the cause is known, and the provider's message quotes
    # part of the key. The operator still learns which key to replace.
    log.warning("answer provider rejected the %s key (session %s)",
                "operator" if operator_funded else "visitor",
                privacy.stable_session_identifier(session_id)[:16] if session_id else "-")


_GRAPH_UNAVAILABLE_CODES = frozenset({
    "evidence_unavailable",
    "outside_corpus_transcript",
    "verification_failed",
})


def _graph_error_code(state: dict[str, Any]) -> str | None:
    """Preserve public graph outcomes whether emitted as a code or a flag."""
    for field in ("error_code", "result_code"):
        value = state.get(field)
        if value in _GRAPH_UNAVAILABLE_CODES:
            return str(value)
    # The transcript outcome is the more specific evidence gap when a graph
    # also emits the generic evidence-unavailable flag.
    for code in ("outside_corpus_transcript", "evidence_unavailable",
                 "verification_failed"):
        if state.get(code) is True:
            return code
    return None


def _result_tickers(state: dict[str, Any], *, fallback: str | None = None) -> list[str]:
    """Keep the graph's actual company scope on success and evidence gaps."""
    candidates: list[Any] = []
    direct = state.get("tickers")
    if isinstance(direct, (list, tuple, set)):
        candidates.extend(direct)
    analysis = state.get("analysis")
    if isinstance(analysis, dict):
        analyzed = analysis.get("tickers")
        if isinstance(analyzed, (list, tuple, set)):
            candidates.extend(analyzed)
    for evidence in state.get("fact_evidence") or []:
        if not isinstance(evidence, dict):
            continue
        company = evidence.get("company") or {}
        result = evidence.get("result") or {}
        if isinstance(company, dict):
            candidates.append(company.get("ticker"))
        if isinstance(result, dict):
            candidates.append(result.get("ticker"))
    for citation in state.get("citations") or []:
        if isinstance(citation, dict):
            candidates.append(citation.get("ticker"))
    if not candidates and fallback:
        candidates.append(fallback)

    tickers: list[str] = []
    for candidate in candidates:
        ticker = str(candidate or "").strip().upper()
        if ticker and ticker not in tickers:
            tickers.append(ticker)
    return tickers


@dataclass(frozen=True)
class _Reservation:
    accepted: bool
    error_code: str | None = None
    message: str = ""
    reserved_cost_usd: float = 0.0


class _ProviderBudgetCallback(BaseCallbackHandler):
    """Reject a chat request before dispatch when its envelope is exhausted."""

    raise_error = True

    def on_chat_model_start(self, serialized, messages, **kwargs) -> None:
        texts: list[str] = []
        for batch in messages:
            for message in batch:
                content = getattr(message, "content", "")
                texts.append(content if isinstance(content, str) else json.dumps(
                    content, default=str, sort_keys=True
                ))
        invocation = kwargs.get("invocation_params")
        if invocation:
            texts.append(json.dumps(invocation, default=str, sort_keys=True))
        model_budget.consume_provider_request(texts, usage_reported=True)

    def on_llm_end(self, response, **kwargs) -> None:
        if _llm_result_reports_usage(response):
            model_budget.mark_provider_usage_complete()
        else:
            model_budget.mark_provider_usage_failed()

    def on_llm_error(self, error, **kwargs) -> None:
        model_budget.mark_provider_usage_failed()


def _usage_mapping_has_tokens(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    token_keys = {
        "input_tokens", "prompt_tokens", "output_tokens",
        "completion_tokens", "total_tokens",
    }
    return any(
        key in token_keys
        and isinstance(amount, (int, float))
        and not isinstance(amount, bool)
        and amount > 0
        for key, amount in value.items()
    )


def _message_reports_usage(message: Any) -> bool:
    if _usage_mapping_has_tokens(getattr(message, "usage_metadata", None)):
        return True
    metadata = getattr(message, "response_metadata", None)
    if not isinstance(metadata, dict):
        return False
    return any(_usage_mapping_has_tokens(metadata.get(key))
               for key in ("token_usage", "usage"))


def _llm_result_reports_usage(response: Any) -> bool:
    """Accept a completion only when that exact callback carries token usage."""
    output = getattr(response, "llm_output", None)
    if isinstance(output, dict) and any(
        _usage_mapping_has_tokens(output.get(key))
        for key in ("token_usage", "usage")
    ):
        return True
    for batch in getattr(response, "generations", None) or []:
        for generation in batch or []:
            message = getattr(generation, "message", None)
            if message is not None and _message_reports_usage(message):
                return True
            if _usage_mapping_has_tokens(
                getattr(generation, "generation_info", None)
            ):
                return True
    return False


def _pricing_is_complete() -> bool:
    return all(value > 0 for value in (
        settings.gen_input_cost_per_million_tokens,
        settings.gen_output_cost_per_million_tokens,
        settings.fast_input_cost_per_million_tokens,
        settings.fast_output_cost_per_million_tokens,
        settings.embed_input_cost_per_million_tokens,
    ))


def _maximum_answer_cost_usd() -> float:
    """Conservative cost of the enforced per-answer provider envelope."""
    maximum_input_price = max(
        settings.gen_input_cost_per_million_tokens,
        settings.fast_input_cost_per_million_tokens,
        settings.embed_input_cost_per_million_tokens,
    )
    maximum_output_price = max(
        settings.gen_output_cost_per_million_tokens,
        settings.fast_output_cost_per_million_tokens,
    )
    billable_input_ceiling = math.ceil(
        settings.answer_max_input_tokens * 1.10
        + settings.answer_max_model_calls * 128
    )
    return (
        billable_input_ceiling * maximum_input_price
        + settings.answer_max_model_calls
        * settings.model_max_output_tokens
        * maximum_output_price
    ) / 1_000_000


def _reserve_question(
    usage_identity: str,
    *,
    operator_funded: bool,
    reserve_spend: bool = True,
) -> _Reservation:
    """Atomically reserve a daily session question before any model call.

    Database errors fail closed. The operator spend gate is protected by an
    advisory transaction lock so multiple server processes inspect one ordered
    recorded-spend value.
    """
    if settings.session_question_limit < 1:
        return _Reservation(False, "session_question_limit",
                            "This session has reached its question limit.")
    if (operator_funded and settings.operator_daily_spend_limit_usd > 0
            and not _pricing_is_complete()):
        return _Reservation(
            False, "spend_pricing_not_configured",
            "Operator-funded answers are paused because token pricing is not configured.")

    connection = None
    try:
        connection = db.connect()
        reserved_cost = 0.0
        if operator_funded and settings.operator_daily_spend_limit_usd > 0:
            connection.execute(
                "select pg_advisory_xact_lock(%s)", (_OPERATOR_SPEND_LOCK,))
            spend = connection.execute(
                """select coalesce(sum(cost_usd), 0)
                   from session_usage
                   where window_start = date_trunc('day', now())"""
            ).fetchone()[0]
            reserved_cost = _maximum_answer_cost_usd() if reserve_spend else 0.0
            if float(spend) + reserved_cost > settings.operator_daily_spend_limit_usd:
                connection.rollback()
                return _Reservation(
                    False, "operator_daily_spend_limit",
                    "Operator-funded answers are paused for today.")

        row = connection.execute(
            """insert into session_usage
                   (session_id, window_start, question_count, cost_usd, updated_at)
               values (%s, date_trunc('day', now()), 1, %s, now())
               on conflict (session_id, window_start) do update
                 set question_count = session_usage.question_count + 1,
                     cost_usd = session_usage.cost_usd + %s,
                     updated_at = now()
               where session_usage.question_count < %s
               returning question_count""",
            (
                usage_identity,
                reserved_cost,
                reserved_cost,
                settings.session_question_limit,
            ),
        ).fetchone()
        if row is None:
            connection.rollback()
            return _Reservation(False, "session_question_limit",
                                "This session has reached its question limit.")
        connection.commit()
        return _Reservation(True, reserved_cost_usd=reserved_cost)
    except Exception:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
        return _Reservation(
            False, "usage_service_unavailable",
            "Question limits could not be verified. Please retry shortly.")
    finally:
        if connection is not None:
            connection.close()


def _merge_usage(target: dict, message: Any, metadata: dict | None = None) -> None:
    usage = getattr(message, "usage_metadata", None) or {}
    if not usage:
        response = getattr(message, "response_metadata", None) or {}
        usage = response.get("token_usage") or response.get("usage") or {}
    if not usage:
        return
    input_tokens = int(usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0)
    output_tokens = int(usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0)
    total_tokens = int(usage.get("total_tokens", input_tokens + output_tokens) or 0)
    details = usage.get("input_token_details") or usage.get("prompt_tokens_details") or {}
    cached_tokens = int(details.get("cache_read", details.get("cached_tokens", 0)) or 0)
    response = getattr(message, "response_metadata", None) or {}
    model = str(
        response.get("model_name")
        or response.get("model")
        or (metadata or {}).get("ls_model_name")
        or ""
    )
    if not model:
        node = (metadata or {}).get("langgraph_node")
        model = settings.fast_model if node in {"rewrite", "analyze", "verify"} else settings.gen_model
    model_usage = target.setdefault("models", {}).setdefault(
        model, {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cached_tokens": 0})
    for bucket, value in (("input_tokens", input_tokens),
                          ("output_tokens", output_tokens),
                          ("total_tokens", total_tokens)):
        target[bucket] = int(target.get(bucket, 0)) + value
        model_usage[bucket] += value
    model_usage["cached_tokens"] = int(model_usage.get("cached_tokens", 0)) + cached_tokens
    target["cached_tokens"] = int(target.get("cached_tokens", 0)) + cached_tokens


def add_model_usage(target: dict, model: str, *, input_tokens: int = 0, output_tokens: int = 0,
                    cached_tokens: int = 0, web_search_calls: int = 0) -> None:
    """Usage from a call outside the graph (the web background card's
    Responses API call) joins the answer's usage and cost."""
    model_usage = target.setdefault("models", {}).setdefault(
        model, {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cached_tokens": 0})
    for bucket, value in (("input_tokens", int(input_tokens)), ("output_tokens", int(output_tokens)),
                          ("total_tokens", int(input_tokens) + int(output_tokens))):
        target[bucket] = int(target.get(bucket, 0)) + value
        model_usage[bucket] = int(model_usage.get(bucket, 0)) + value
    model_usage["cached_tokens"] = int(model_usage.get("cached_tokens", 0)) + int(cached_tokens)
    target["cached_tokens"] = int(target.get("cached_tokens", 0)) + int(cached_tokens)
    target["web_search_calls"] = int(target.get("web_search_calls", 0)) + int(web_search_calls)


def _model_prices(model: str) -> tuple[float, float, float] | None:
    """(input, output, cached input) prices per million tokens for a model
    name as the provider reports it ("gpt-5.4-2026-03-05" is gpt-5.4); a
    cached price of zero means cached tokens cost the input price."""
    candidates = sorted((
        (settings.gen_model, settings.gen_input_cost_per_million_tokens,
         settings.gen_output_cost_per_million_tokens, settings.gen_cached_input_cost_per_million_tokens),
        (settings.fast_model, settings.fast_input_cost_per_million_tokens,
         settings.fast_output_cost_per_million_tokens, settings.fast_cached_input_cost_per_million_tokens),
    ), key=lambda candidate: len(candidate[0]), reverse=True)
    for configured_model, input_price, output_price, cached_price in candidates:
        if model == configured_model or model.startswith(configured_model + "-"):
            return input_price, output_price, (cached_price or input_price)
    return None


def _usage_cost(usage: dict) -> tuple[float | None, bool]:
    """Dollars for an answer's usage: uncached input at the input price,
    cached input at the cached price, output at the output price, plus the
    web search tool's per-call price; None when a price is not configured."""
    total = 0.0
    for model, values in usage.get("models", {}).items():
        prices = _model_prices(model)
        if prices is None or prices[0] <= 0 or prices[1] <= 0:
            return None, False
        input_tokens = int(values.get("input_tokens", 0))
        cached = min(int(values.get("cached_tokens", 0) or 0), input_tokens)
        total += (
            (input_tokens - cached) * prices[0]
            + cached * prices[2]
            + int(values.get("output_tokens", 0)) * prices[1]
        ) / 1_000_000
    if usage.get("total_tokens", 0) and not usage.get("models"):
        return None, False
    calls = int(usage.get("web_search_calls", 0) or 0)
    if calls:
        if settings.web_search_cost_per_call_usd <= 0:
            return None, False
        total += calls * settings.web_search_cost_per_call_usd
    return total, True


def _record_usage(
    usage_identity: str,
    usage: dict,
    *,
    operator_funded: bool,
    reserved_cost_usd: float = 0.0,
    usage_complete: bool = True,
) -> float | None:
    cost, complete = _usage_cost(usage)
    # BYOK usage is useful operational telemetry but is never operator spend.
    actual_cost = cost if operator_funded and complete and cost is not None else 0.0
    # Missing usage retains the conservative preauthorization. A verified
    # actual settles it downward; accounting failure can therefore only reduce
    # future availability, never create unmetered traffic.
    settled_cost = (
        actual_cost
        if operator_funded and complete and usage_complete and usage.get("total_tokens")
        else reserved_cost_usd if operator_funded else 0.0
    )
    cost_delta = settled_cost - (reserved_cost_usd if operator_funded else 0.0)
    try:
        connection = db.connect()
        try:
            connection.execute(
                """update session_usage
                   set token_count = token_count + %s,
                       cost_usd = greatest(cost_usd + %s, 0),
                       updated_at = now()
                   where session_id = %s
                     and window_start = date_trunc('day', now())""",
                (int(usage.get("total_tokens", 0)), cost_delta,
                 usage_identity),
            )
            connection.commit()
        finally:
            connection.close()
    except Exception:
        return None
    return actual_cost if complete else None


def _refund_question(usage_identity: str) -> None:
    """Best-effort refund when internal execution produced no answer."""
    try:
        connection = db.connect()
        try:
            connection.execute(
                """update session_usage
                   set question_count = greatest(question_count - 1, 0),
                       updated_at = now()
                   where session_id = %s
                     and window_start = date_trunc('day', now())""",
                (usage_identity,),
            )
            connection.commit()
        finally:
            connection.close()
    except Exception:
        # Reservation is fail-closed; a refund is deliberately best-effort so
        # an accounting outage can never turn into unmetered model traffic.
        pass


@dataclass(frozen=True)
class _CacheLookup:
    cache_key: str | None = None
    corpus_version: int | None = None
    response: dict[str, Any] | None = None


def _response_cache_requested(
    *,
    standalone: bool,
    include_context: bool,
    enrichment_enabled: bool,
    on_event: Any = None,
    on_token: Any = None,
) -> bool:
    """Cache only a caller-asserted public request with no hidden context.

    Eval-only context blocks are excluded because the cache deliberately stores
    only the public response. Web background is excluded because its freshness
    is not represented by the SEC corpus version. Callback presence is safe:
    cache hits replay one progress event and the complete answer text.
    """
    return bool(
        settings.response_cache_enabled
        and standalone
        and not include_context
        and not enrichment_enabled
    )


def _response_cache_key(
    question: str, context_ticker: str | None, corpus_version: int, filing_scope: dict | None = None
) -> str:
    payload = {
        "question": " ".join(question.split()),
        "context_ticker": (context_ticker or "").strip().upper(),
        "corpus_version": corpus_version,
        "prompt_version": _PROMPT_VERSION,
        "config_version": _CONFIG_VERSION,
        "gen_model": settings.gen_model,
        "fast_model": settings.fast_model,
        "embed_model": settings.embed_model,
        "context_budget_tokens": settings.context_budget_tokens,
        "use_rerank": settings.use_rerank,
    }
    if filing_scope is not None:
        payload["filing_scope"] = scopes.identity(filing_scope)
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8", errors="surrogatepass")
    return hashlib.sha256(encoded).hexdigest()


def _cleanup_response_cache(connection) -> None:
    """Remove at most one configured batch; repeated traffic converges."""
    batch_size = settings.response_cache_cleanup_batch_size
    connection.execute(
        """delete from response_cache
           where cache_key in (
             select cache_key from response_cache
             where expires_at <= now()
             order by expires_at, cache_key
             limit %s
             for update skip locked
           )""",
        (batch_size,),
    )
    overflow_row = connection.execute(
        """select greatest(count(*) - %s, 0)
           from response_cache""",
        (settings.response_cache_max_entries,),
    ).fetchone()
    overflow = min(int(overflow_row[0] if overflow_row else 0), batch_size)
    if overflow:
        connection.execute(
            """delete from response_cache
               where cache_key in (
                 select cache_key from response_cache
                 order by last_accessed_at, cache_key
                 limit %s
                 for update skip locked
               )""",
            (overflow,),
        )


def _lookup_response_cache(
    question: str, context_ticker: str | None, filing_scope: dict | None = None
) -> _CacheLookup:
    """Fail open: cache/schema trouble must never make answering unavailable."""
    connection = None
    try:
        connection = db.connect()
        corpus_version = operations.current_corpus_version(connection)
        if corpus_version is None:
            return _CacheLookup()
        cache_key = _response_cache_key(question, context_ticker, corpus_version, filing_scope)
        _cleanup_response_cache(connection)
        row = connection.execute(
            """select response
               from response_cache
               where cache_key = %s
                 and corpus_version_id = %s
                 and expires_at > now()
               for update""",
            (cache_key, corpus_version),
        ).fetchone()
        if row is None:
            connection.commit()
            return _CacheLookup(cache_key, corpus_version)
        connection.execute(
            """update response_cache
               set last_accessed_at = now(), hit_count = hit_count + 1
               where cache_key = %s""",
            (cache_key,),
        )
        connection.commit()
        response = row[0]
        if not isinstance(response, dict):
            return _CacheLookup(cache_key, corpus_version)
        return _CacheLookup(cache_key, corpus_version, response)
    except Exception:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
        return _CacheLookup()
    finally:
        if connection is not None:
            connection.close()


def _is_sec_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in {
        "sec.gov", "www.sec.gov"
    }


def _cacheable_response(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the public response subset, or None when evidence is unsafe."""
    citations = result.get("citations")
    if (
        result.get("error_code") is not None
        or result.get("enrichment")
        or result.get("source_state") not in {
            "tier_1_xbrl", "tier_2_press_release", "sec_filing_text"
        }
        or not isinstance(result.get("answer"), str)
        or not result["answer"].strip()
        or not isinstance(citations, list)
        or not citations
        or not all(
            isinstance(citation, dict) and _is_sec_url(citation.get("url"))
            for citation in citations
        )
    ):
        return None
    return {
        "answer": result["answer"],
        "route": result.get("route", "narrative"),
        "tier": result.get("tier"),
        "citations": citations,
        "suggestions": result.get("suggestions", []),
        "enrichment": None,
        "selected_accessions": result.get("selected_accessions", []),
        "tickers": result.get("tickers", []),
        "source_state": result["source_state"],
        "filing_scope": result.get("filing_scope"),
    }


def _store_response_cache(lookup: _CacheLookup, result: dict[str, Any]) -> None:
    response = _cacheable_response(result)
    if not response or lookup.cache_key is None or lookup.corpus_version is None:
        return
    connection = None
    try:
        connection = db.connect()
        # Serialize writers so the configured maximum remains a hard bound for
        # all writes made through the application, including multiple workers.
        connection.execute("select pg_advisory_xact_lock(%s)", (_RESPONSE_CACHE_LOCK,))
        _cleanup_response_cache(connection)
        current_version = operations.current_corpus_version(connection)
        count_row = connection.execute("select count(*) from response_cache").fetchone()
        entry_count = int(count_row[0] if count_row else 0)
        if current_version != lookup.corpus_version:
            connection.rollback()
            return
        if entry_count > settings.response_cache_max_entries:
            # A lowered operator limit converges by one bounded batch at a time;
            # do not grow the table again before it reaches the new bound.
            connection.commit()
            return
        if entry_count == settings.response_cache_max_entries:
            connection.execute(
                """delete from response_cache
                   where cache_key = (
                     select cache_key from response_cache
                     order by last_accessed_at, cache_key
                     limit 1 for update
                   )"""
            )
        connection.execute(
            """insert into response_cache
                   (cache_key, corpus_version_id, prompt_version,
                    config_version, response, expires_at)
               values (%s, %s, %s, %s, %s,
                       now() + make_interval(secs => %s))
               on conflict (cache_key) do update
                 set response = excluded.response,
                     expires_at = excluded.expires_at,
                     last_accessed_at = now()""",
            (
                lookup.cache_key,
                lookup.corpus_version,
                _PROMPT_VERSION,
                _CONFIG_VERSION,
                Jsonb(response),
                settings.response_cache_ttl_seconds,
            ),
        )
        connection.commit()
    except Exception:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
    finally:
        if connection is not None:
            connection.close()


def _cached_result(response: dict[str, Any], *, started: float) -> dict[str, Any]:
    latency_ms = int((time.perf_counter() - started) * 1000)
    result = dict(response)
    result.update({
        "latency_ms": latency_ms,
        "can_rate": True,
        "verification_failed": False,
        "error_code": None,
        "timings": {
            "nodes_ms": {}, "total_ms": latency_ms, "first_token_ms": None,
            "cache_hit": True,
        },
        "usage": {
            "input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
            "models": {},
        },
        "cost_usd": 0.0,
        "cache_hit": True,
        "conversation_continuable": False,
    })
    return result


def _replay_cached_callbacks(
    result: dict[str, Any], *, on_event: Any = None, on_token: Any = None
) -> None:
    """Keep a cache hit compatible with the live progress/streaming shell."""
    if on_event:
        try:
            on_event("Using a verified cached filing answer")
        except Exception:
            pass
    if on_token:
        try:
            on_token(result.get("answer", ""))
        except Exception:
            pass


def _next_actions(merged: dict, error_code: str | None) -> list[dict]:
    """Recoveries the UI can offer for this outcome."""
    actions = [action for action in (merged.get("next_actions") or [])
               if isinstance(action, dict)]
    if actions:
        return actions
    if error_code in ("verification_failed", "evidence_unavailable"):
        analysis = merged.get("analysis") or {}
        asked = merged.get("standalone_question") or merged.get("question") or ""
        restated = [{"kind": "ask_instead", "question": question}
                    for question in clarify.clarifications(
                        asked, (analysis.get("company_names") or [None])[0],
                        (analysis.get("tickers") or [None])[0])]
        if error_code == "verification_failed":
            return [{"kind": "retry"}] + restated
        status = merged.get("latest_filing_status")
        if isinstance(status, dict):
            return [{"kind": "pending_filing", "accession": status.get("accession"),
                     "status": status.get("status")}] + restated
        return restated
    return []


def _public_result(merged: dict, *, context_ticker: str | None, started: float,
                   node_timings: dict, first_token_ms: int | None, usage: dict,
                   standalone: bool) -> dict:
    """The public answer contract, built from graph state.

    Built twice per question: once when the finish node completes (the
    grounded answer, citations, and suggestions are final and can be shown)
    and once at the very end, when the web background, cost, cache, and query
    bookkeeping are added.
    """
    latency_ms = int((time.perf_counter() - started) * 1000)
    error_code = _graph_error_code(merged)
    result = {
        "answer": merged.get("answer") or merged.get("draft") or
                  "No answer was produced. Try rephrasing the question.",
        "route": merged.get("route", "narrative"),
        "tier": merged.get("tier"),
        "citations": merged.get("citations", []),
        "suggestions": merged.get("suggestions", []),
        "enrichment": merged.get("enrichment"),
        "selected_accessions": merged.get("selected_accessions", []),
        "tickers": _result_tickers(merged, fallback=context_ticker),
        "latency_ms": latency_ms,
        "can_rate": True,
        "verification_failed": error_code == "verification_failed",
        "evidence_unavailable": error_code == "evidence_unavailable",
        "outside_corpus_transcript": error_code == "outside_corpus_transcript",
        "error_code": error_code,
        "source_state": "unavailable" if error_code else _source_state(merged),
        "timings": {"nodes_ms": dict(node_timings), "total_ms": latency_ms,
                    "first_token_ms": first_token_ms},
        "usage": usage,
        "cache_hit": False,
        "conversation_continuable": not standalone,
        # Sentences the narrative verifier removed rather than refuse; shown
        # to the reader so a trimmed answer never passes as a complete one.
        "omitted_sentences": int(merged.get("omitted_sentences") or 0),
        # Which sentences the verifier removed and why; quote_covered marks
        # the ones the cited passage literally contains (false rejections).
        "omitted_details": list(merged.get("omitted_details") or [])[:10],
        "next_actions": _next_actions(merged, error_code),
        # Statement analysis: headline rows, chart series, data notes, and
        # the facts the report used, for the report card in the UI.
        "report": merged.get("report") if not error_code else None,
        "filing_scope_violation": bool(merged.get("filing_scope_violation")),
    }
    return scopes.guard_result(result, merged.get("filing_scope"))


def answer(question: str, session_id: str = "", api_key: str | None = None,
           on_event=None, on_token=None, include_context: bool = False,
           enrich: bool | None = None,
           context_ticker: str | None = None,
           standalone: bool = False, on_answer=None,
           web_tiers: str | tuple[str, ...] | None = None,
           on_background=None, filing_scope: dict | None = None) -> dict:
    """on_event receives node labels; on_token receives generation text deltas
    (from the generate node only), so the UI can stream the draft as it forms.
    on_answer receives the complete grounded result (answer, citations, route,
    suggestions) as soon as the graph's finish node completes and before the
    web background search runs, so the UI can show a verified answer without
    waiting for the slowest step.
    enrich turns web background on (UI default from settings); eval callers
    pass False so benchmark and calibration runs never touch the web.
    web_tiers is the source setting ("official", "press", "all", or a tuple of
    tiers); on_background receives provisional background cards as bullets
    complete, so the UI can render the card while the search continues.

    standalone is an explicit caller assertion that the question is complete,
    public, and must not use conversation history. It is a terminal one-shot:
    the result cannot be continued under session_id because no checkpoint is
    read or written. Only that path is eligible for corpus-versioned response
    reuse; ordinary chat is never cached.
    """
    started = time.perf_counter()
    scope_state = None
    if filing_scope is not None:
        try:
            scope_request = scopes.request_scope(filing_scope, context_ticker)
            validated_scope = scopes.validate_live(scope_request)
            scope_state = validated_scope.state()
            context_ticker = scope_request.ticker
        except scopes.ScopeUnavailable as error:
            return _error_result(str(error), "invalid_request" if error.status < 500 else "service_error", error.code)
        except (ValueError, TypeError):
            return _error_result("Choose one company's one or two valid exact filing IDs.", "invalid_request", "invalid_filing_scope")
    key = _effective_key(api_key)
    if not key:
        message = (_BYOK_REQUIRED_ANSWER if settings.require_user_key
                   else _NO_KEY_ANSWER)
        return _error_result(message, "setup_required", "api_key_required")
    if not question.strip():
        return _error_result("Enter a question about an SEC filing.",
                             "setup_required", "empty_question")
    if len(question) > settings.question_max_chars:
        return _error_result(
            f"Questions are limited to {settings.question_max_chars:,} characters.",
            "invalid_request", "question_too_long")
    if not _answer_slots.acquire(timeout=settings.answer_queue_timeout_seconds):
        return _error_result(
            "The answer service is handling its maximum number of questions. Retry shortly.",
            "service_busy", "concurrency_limit",
            latency_ms=int((time.perf_counter() - started) * 1000))

    operator_funded = _operator_key_is_in_use(api_key)
    usage_identity = _usage_identity(
        key, operator_funded=operator_funded, session_id=session_id
    )
    enrichment_enabled = False if scope_state else settings.web_enrich if enrich is None else enrich
    enrichment_paused_reason: str | None = None
    if (enrichment_enabled and operator_funded
            and settings.operator_daily_spend_limit_usd > 0):
        # Web-search tools can carry non-token fees. Keep them outside a hard
        # token-priced ceiling unless the caller supplies its own key. The
        # result records why, because the UI toggle still reads "on".
        enrichment_enabled = False
        enrichment_paused_reason = "operator_budget"
    cache_enabled = _response_cache_requested(
        standalone=standalone,
        include_context=include_context,
        enrichment_enabled=enrichment_enabled,
        on_event=on_event,
        on_token=on_token,
    )
    cache_lookup = (
        (_lookup_response_cache(question, context_ticker, scope_state) if scope_state else _lookup_response_cache(question, context_ticker))
        if cache_enabled else _CacheLookup()
    )
    if cache_lookup.response is not None and scope_state:
        checked_cache = scopes.guard_result(cache_lookup.response, scope_state)
        cache_lookup = _CacheLookup(cache_lookup.cache_key, cache_lookup.corpus_version,
            None if checked_cache.get("filing_scope_violation") else checked_cache)
    if cache_lookup.response is not None:
        try:
            reservation = _reserve_question(
                usage_identity,
                operator_funded=operator_funded,
                reserve_spend=False,
            )
            if not reservation.accepted:
                route = ("quota_exceeded" if reservation.error_code in {
                    "session_question_limit", "operator_daily_spend_limit"
                } else "service_error")
                return _error_result(
                    reservation.message, route,
                    reservation.error_code or "quota_unavailable",
                    latency_ms=int((time.perf_counter() - started) * 1000))
            cached = _cached_result(cache_lookup.response, started=started)
            _replay_cached_callbacks(
                cached, on_event=on_event, on_token=on_token
            )
            cached["query_id"] = _log_query(session_id, question, cached)
            return cached
        finally:
            _answer_slots.release()

    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "models": {}}
    node_timings: dict[str, int] = defaultdict(int)
    first_token_ms: int | None = None
    merged: dict = {"question": question, "context_ticker": context_ticker,
                    "filing_scope": scope_state,
                    "history": [{"role": "user", "content": question}]}
    token = BYOK_KEY.set(key)  # ContextVar, never near the checkpoint
    enrich_token = ENRICH_ENABLED.set(enrichment_enabled)
    from fa.web_enrich import tiers_for
    tiers = (tuple(web_tiers) if isinstance(web_tiers, (tuple, list))
             else tiers_for(web_tiers or settings.web_source_tiers))
    tiers_token = ENRICH_TIERS.set(tiers)
    partial_token = ENRICH_ON_PARTIAL.set(on_background if enrichment_enabled else None)
    events_token = rule_events.start()
    budget_token = None
    request_budget: model_budget.RequestModelBudget | None = None
    reservation = _Reservation(False)
    try:
        try:
            graph = _get_standalone_graph() if standalone else _get_graph()
        except Exception:
            return _error_result(
                "The answer service is not ready. Please retry shortly.",
                "service_error", (
                    "answer_initialization_failed" if standalone
                    else "checkpoint_unavailable"
                ),
                latency_ms=int((time.perf_counter() - started) * 1000))

        reservation = _reserve_question(
            usage_identity, operator_funded=operator_funded)
        if not reservation.accepted:
            route = ("quota_exceeded" if reservation.error_code in {
                "session_question_limit", "operator_daily_spend_limit"
            } else "service_error")
            return _error_result(
                reservation.message, route, reservation.error_code or "quota_unavailable",
                latency_ms=int((time.perf_counter() - started) * 1000))

        request_budget = model_budget.RequestModelBudget(
            max_input_tokens=settings.answer_max_input_tokens,
            max_calls=settings.answer_max_model_calls,
        )
        budget_token = model_budget.set_budget(request_budget)

        config = {"configurable": {
            "thread_id": privacy.stable_session_identifier(f"{session_id}:filing:{scopes.identity(scope_state)}" if scope_state else session_id)
        }}
        if request_budget is not None:
            config["callbacks"] = [_ProviderBudgetCallback()]
        state = dict(merged)
        last_update = time.perf_counter()
        try:
            for mode, chunk in graph.stream(state, config=config,
                                            stream_mode=["updates", "messages"]):
                if mode == "updates":
                    for node, values in chunk.items():
                        now = time.perf_counter()
                        node_timings[node] += int((now - last_update) * 1000)
                        last_update = now
                        if on_event:
                            on_event(_EVENT_LABELS.get(node, node))
                        if values:
                            merged.update(values)
                        if node == "finish" and scope_state:
                            merged.update(scopes.guard_result(merged, scope_state))
                            # Public scope omits trusted ownership. The local
                            # state retains it for later frame checks.
                            merged["filing_scope"] = scope_state
                        if node == "finish" and on_answer:
                            # Answer, citations, route, and suggestions are
                            # final here; only the optional web background
                            # is still to come.
                            try:
                                on_answer(_public_result(
                                    merged, context_ticker=context_ticker,
                                    started=started, node_timings=node_timings,
                                    first_token_ms=first_token_ms, usage=usage,
                                    standalone=standalone))
                            except Exception:
                                pass
                elif mode == "messages":
                    message, metadata = chunk
                    _merge_usage(usage, message, metadata)
                    if (metadata or {}).get("langgraph_node") == "generate":
                        delta = message.content if isinstance(message.content, str) else ""
                        if delta and first_token_ms is None:
                            first_token_ms = int((time.perf_counter() - started) * 1000)
                        if delta and on_token:
                            on_token(delta)
        except Exception as error:
            latency_ms = int((time.perf_counter() - started) * 1000)
            if provider_errors.is_provider_auth_failure(error):
                _log_provider_auth(session_id, operator_funded=operator_funded)
                failure = _provider_auth_result(
                    operator_funded=operator_funded, latency_ms=latency_ms)
            else:
                # The user sees a retry message; the operator needs the cause. A
                # benchmark run recorded one of these with nothing in the log.
                log.warning("answer execution failed (session %s)",
                            privacy.stable_session_identifier(session_id)[:16] if session_id else "-",
                            exc_info=True)
                failure = _error_result(
                    "The answer service could not complete this question. Please retry.",
                    "service_error", "answer_execution_failed", latency_ms=latency_ms)
            _refund_question(usage_identity)
            failure["timings"] = {
                "nodes_ms": dict(node_timings), "total_ms": failure["latency_ms"],
                "first_token_ms": first_token_ms}
            failure["usage"] = usage
            failure["cost_usd"] = _record_usage(
                usage_identity,
                usage,
                operator_funded=operator_funded,
                reserved_cost_usd=reservation.reserved_cost_usd,
                usage_complete=False,
            )
            failure["query_id"] = _log_query(session_id, question, failure)
            return failure
    finally:
        if budget_token is not None:
            model_budget.reset_budget(budget_token)
        BYOK_KEY.reset(token)
        ENRICH_ENABLED.reset(enrich_token)
        ENRICH_TIERS.reset(tiers_token)
        ENRICH_ON_PARTIAL.reset(partial_token)
        collected_events = rule_events.drain(events_token)
        _answer_slots.release()

    if merged.get("route") == "out_of_scope" or merged.get("filing_scope_violation"):
        # A scope or advice refusal is a redirect, not an answer; it must not
        # cost the user one of the session's questions.
        _refund_question(usage_identity)
    card_usage = (merged.get("enrichment") or {}).get("usage") if isinstance(merged.get("enrichment"), dict) else None
    if isinstance(card_usage, dict) and card_usage.get("model"):
        add_model_usage(usage, str(card_usage["model"]),
                        input_tokens=card_usage.get("input_tokens", 0), output_tokens=card_usage.get("output_tokens", 0),
                        cached_tokens=card_usage.get("cached_tokens", 0), web_search_calls=card_usage.get("web_search_calls", 0))
    result = _public_result(
        merged, context_ticker=context_ticker, started=started,
        node_timings=node_timings, first_token_ms=first_token_ms, usage=usage,
        standalone=standalone)
    if result.get("enrichment") is None and enrichment_paused_reason:
        result["enrichment"] = {"text": "", "sources": [], "empty": True,
                                "reason": enrichment_paused_reason}
    # Every verifier decision, for the query log and the rule grader.
    result["rule_events"] = collected_events
    if include_context:  # for the eval judge, never for the UI
        result["context_blocks"] = merged.get("blocks", [])
    result["cost_usd"] = _record_usage(
        usage_identity,
        usage,
        operator_funded=operator_funded,
        reserved_cost_usd=reservation.reserved_cost_usd,
        usage_complete=request_budget.usage_complete,
    )
    if cache_enabled:
        _store_response_cache(cache_lookup, result)
    result["query_id"] = _log_query(session_id, question, result)
    return result


def answer_agent(question: str, session_id: str = "", api_key: str | None = None,
                 on_event=None, include_context: bool = False) -> dict:
    """The orchestration-ablation twin of answer(): same tools, agent-chosen
    sequence, no conversation checkpoint. Adds `steps` (tool rounds used)."""
    from langchain_core.messages import HumanMessage
    started = time.perf_counter()
    key = _effective_key(api_key)
    if not key:
        message = (_BYOK_REQUIRED_ANSWER if settings.require_user_key
                   else _NO_KEY_ANSWER)
        return _error_result(message, "setup_required", "api_key_required", steps=0)
    if not question.strip():
        return _error_result("Enter a question about an SEC filing.",
                             "setup_required", "empty_question", steps=0)
    if len(question) > settings.question_max_chars:
        return _error_result(
            f"Questions are limited to {settings.question_max_chars:,} characters.",
            "invalid_request", "question_too_long", steps=0)
    if not _answer_slots.acquire(timeout=settings.answer_queue_timeout_seconds):
        return _error_result(
            "The answer service is handling its maximum number of questions. Retry shortly.",
            "service_busy", "concurrency_limit",
            latency_ms=int((time.perf_counter() - started) * 1000), steps=0)

    operator_funded = _operator_key_is_in_use(api_key)
    usage_identity = _usage_identity(
        key, operator_funded=operator_funded, session_id=session_id
    )
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "models": {}}
    node_timings: dict[str, int] = defaultdict(int)
    token = BYOK_KEY.set(key)
    budget_token = None
    request_budget: model_budget.RequestModelBudget | None = None
    reservation = _Reservation(False)
    try:
        try:
            agent_graph = _get_agent_graph()
        except Exception:
            return _error_result(
                "The answer service is not ready. Please retry shortly.",
                "service_error", "agent_initialization_failed",
                latency_ms=int((time.perf_counter() - started) * 1000), steps=0)

        reservation = _reserve_question(
            usage_identity, operator_funded=operator_funded)
        if not reservation.accepted:
            route = ("quota_exceeded" if reservation.error_code in {
                "session_question_limit", "operator_daily_spend_limit"
            } else "service_error")
            return _error_result(
                reservation.message, route, reservation.error_code or "quota_unavailable",
                latency_ms=int((time.perf_counter() - started) * 1000), steps=0)

        request_budget = model_budget.RequestModelBudget(
            max_input_tokens=settings.answer_max_input_tokens,
            max_calls=settings.answer_max_model_calls,
        )
        budget_token = model_budget.set_budget(request_budget)

        try:
            merged: dict = {}
            state = {"messages": [HumanMessage(content=question)], "steps": 0}
            last_update = time.perf_counter()
            stream_kwargs = {"stream_mode": "updates"}
            if request_budget is not None:
                stream_kwargs["config"] = {
                    "callbacks": [_ProviderBudgetCallback()]
                }
            for update in agent_graph.stream(state, **stream_kwargs):
                for node, values in update.items():
                    now = time.perf_counter()
                    node_timings[node] += int((now - last_update) * 1000)
                    last_update = now
                    if on_event:
                        labels = {"agent": "Choosing the next step",
                                  "tools": "Gathering evidence",
                                  "finish": "Writing the answer"}
                        on_event(labels.get(node, node))
                    if values:
                        for field, value in values.items():
                            if field == "messages":
                                for message in value if isinstance(value, list) else [value]:
                                    _merge_usage(usage, message, {"langgraph_node": node})
                            elif field == "blocks":  # additive reducer: mirror it
                                merged["blocks"] = merged.get("blocks", []) + value
                            else:
                                merged[field] = value
        except Exception as error:
            _refund_question(usage_identity)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if provider_errors.is_provider_auth_failure(error):
                _log_provider_auth(session_id, operator_funded=operator_funded)
                failure = _provider_auth_result(
                    operator_funded=operator_funded, latency_ms=latency_ms, steps=0)
            else:
                failure = _error_result(
                    "The answer service could not complete this question. Please retry.",
                    "service_error", "agent_execution_failed", latency_ms=latency_ms, steps=0)
            failure["timings"] = {"nodes_ms": dict(node_timings),
                                  "total_ms": failure["latency_ms"]}
            failure["usage"] = usage
            failure["cost_usd"] = _record_usage(
                usage_identity,
                usage,
                operator_funded=operator_funded,
                reserved_cost_usd=reservation.reserved_cost_usd,
                usage_complete=False,
            )
            failure["query_id"] = _log_query(session_id, question, failure)
            return failure
    finally:
        if budget_token is not None:
            model_budget.reset_budget(budget_token)
        BYOK_KEY.reset(token)
        _answer_slots.release()

    latency_ms = int((time.perf_counter() - started) * 1000)
    error_code = _graph_error_code(merged)
    verification_failed = error_code == "verification_failed"
    result = {
        "answer": merged.get("answer", ""),
        "route": merged.get("route", "agent"),
        "tier": merged.get("tier"),
        "citations": merged.get("citations", []),
        "latency_ms": latency_ms,
        "steps": merged.get("steps", 0),
        "tickers": _result_tickers(merged),
        "can_rate": True,
        "verification_failed": verification_failed,
        "evidence_unavailable": error_code == "evidence_unavailable",
        "outside_corpus_transcript": error_code == "outside_corpus_transcript",
        "error_code": error_code,
        "source_state": (
            "unavailable" if error_code else _source_state(merged, route="agent")
        ),
        "timings": {"nodes_ms": dict(node_timings), "total_ms": latency_ms},
        "usage": usage,
    }
    if include_context:
        result["context_blocks"] = merged.get("blocks", [])
    result["cost_usd"] = _record_usage(
        usage_identity,
        usage,
        operator_funded=operator_funded,
        reserved_cost_usd=reservation.reserved_cost_usd,
        usage_complete=request_budget.usage_complete,
    )
    result["query_id"] = _log_query(session_id, question,
                                    {**result, "route": "agent"})
    return result


_agent_graph = None


def rate(
    query_id: int | None,
    value: int,
    *,
    reason: str | None = None,
    comment: str | None = None,
) -> bool:
    """Persist bounded feedback; return whether the database accepted it."""
    if not query_id:
        return False
    if value not in {-1, 1}:
        raise ValueError("rating value must be -1 or 1")
    normalized_reason = (reason or "").strip().lower() or None
    normalized_comment = (comment or "").strip() or None
    if value == 1:
        normalized_reason = None
        normalized_comment = None
    elif normalized_reason is not None and normalized_reason not in RATING_REASONS:
        raise ValueError("unsupported rating reason")
    if (normalized_comment is not None
            and len(normalized_comment) > RATING_COMMENT_MAX_CHARS):
        raise ValueError(
            f"rating comments are limited to {RATING_COMMENT_MAX_CHARS:,} characters"
        )
    try:
        conn = db.connect()
        try:
            conn.execute(
                """insert into ratings (query_id, value, reason_code, comment)
                   values (%s, %s, %s, %s)""",
                (query_id, value, normalized_reason, normalized_comment),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        return False
    return True


def record_background_rating(query_id: int, rating: int) -> None:
    """Thumbs on the web-background card, for the quality feedback loop."""
    conn = db.connect()
    try:
        conn.execute(
            """insert into operation_events
                   (event_type, severity, entity_type, entity_id, detail)
               values ('web_background.rating', 'info', 'query', %s, %s)""",
            (str(query_id), Jsonb({"rating": 1 if rating >= 0 else -1})))
        conn.commit()
    finally:
        conn.close()


def record_console_view(ticker: str) -> None:
    """Attention signal from the console: the watcher refreshes only symbols
    someone has actually viewed recently."""
    conn = db.connect()
    try:
        conn.execute(
            """insert into operation_events
                   (event_type, severity, entity_type, entity_id, detail)
               values ('console.view', 'info', 'ticker', %s, '{}'::jsonb)""",
            (ticker.upper(),))
        conn.commit()
    finally:
        conn.close()


def ingest(ticker: str, api_key: str | None = None, *, policy: dict | None = None,
           progress=None) -> dict:
    """Lazy ingestion for the UI: one company, fetched and embedded once."""
    # A public click never inherits the operator's key, even in a deployment
    # that permits operator-funded answers. Its own reviewed allowance is required.
    key = (api_key or "").strip()
    if not key:
        raise RuntimeError("This shared demo ingests new companies with your "
                           "own OpenAI key; add one in the sidebar first.")
    from fa.ingest import ingest_ticker
    from fa.ingestion_budget import configured_budget
    from fa.public_ingestion import require_no_transfer, require_reviewed_policy
    require_no_transfer()
    reviewed = require_reviewed_policy(settings, policy)
    budget = configured_budget(settings)
    # Retain the five-year discovery window, but every embedding call now
    # shares this click's explicit token/USD allowance. The optional filing
    # count limit is an additional bound, not a substitute for spending caps.
    return ingest_ticker(ticker, since=reviewed["since_date"],
                         limit=reviewed["filing_limit"], api_key=key, budget=budget,
                         public_run=True, progress=progress)


def recent_filings(limit: int = 6, ticker: str | None = None) -> list[dict]:
    """The sidebar what's-new feed, scoped to the console's active symbol."""
    conn = db.connect()
    try:
        if ticker:
            rows = conn.execute(
                """select co.ticker, f.form, f.filing_date,
                          f.acceptance_datetime, f.ingested_at
                   from filings f
                   join companies co using (cik)
                   join company_tickers ct on ct.cik = f.cik
                   where f.status = 'ingested' and ct.ticker = %s
                   order by f.filing_date desc limit %s""",
                (ticker.upper(), limit)).fetchall()
        else:
            rows = conn.execute(
                """select co.ticker, f.form, f.filing_date,
                          f.acceptance_datetime, f.ingested_at
                   from filings f join companies co using (cik)
                   where f.status = 'ingested'
                   order by f.filing_date desc limit %s""", (limit,)).fetchall()
    finally:
        conn.close()
    titles = {"10-K": "Annual report", "10-Q": "Quarterly report",
              "8-K": "Earnings release"}
    result = []
    for ticker, form, filing_date, accepted_at, ingested_at in rows:
        freshness_state, freshness = operations.filing_freshness(
            form, accepted_at, ingested_at
        )
        result.append({
            "ticker": ticker,
            "form": form,
            "what": titles.get(form, form),
            "when": filing_date.strftime("%b %-d"),
            "freshness_state": freshness_state,
            "freshness": freshness,
            "acceptance_datetime": (
                accepted_at.isoformat() if accepted_at is not None else None
            ),
            "ingested_at": ingested_at.isoformat() if ingested_at is not None else None,
        })
    return result


def _source_state(state: dict, route: str | None = None) -> str:
    if state.get("enrichment"):
        return "filings_plus_web_background"
    tier = state.get("tier")
    if tier == 1:
        return "tier_1_xbrl"
    if tier == 2:
        return "tier_2_press_release"
    if state.get("blocks") or state.get("citations"):
        return "sec_filing_text"
    if (route or state.get("route")) == "out_of_scope":
        return "policy_refusal"
    return "live_corpus"


def _query_tickers(result: dict) -> list[str]:
    tickers = result.get("tickers") or []
    return [str(ticker).upper() for ticker in (tickers or [])]


def _json_for_log(value: object) -> str:
    """JSON for telemetry columns. Derived fourth-quarter facts carry Decimal
    derivation inputs; the default encoder rejected them and the whole answer
    went unlogged, which also left the UI with no query id to rate."""
    return json.dumps(value, default=str)


def _log_query(session_id: str, question: str, result: dict) -> int | None:
    """Outcome logging for the eval loop. Never the API key, never a failure.
    Returns the row id so the UI can attach thumbs ratings."""
    try:
        conn = db.connect()
        try:
            corpus_version = operations.current_corpus_version(conn)
            config = json.dumps({
                "version": _CONFIG_VERSION,
                "gen_model": settings.gen_model,
                "fast_model": settings.fast_model,
                "context_budget_tokens": settings.context_budget_tokens,
                "rerank": settings.use_rerank,
            }, sort_keys=True)
            row = conn.execute(
                """insert into queries (session_id, question, route, answer,
                                        citations, tickers, latency_ms, cost_usd,
                                        model, config, corpus_version_id,
                                        source_state, error_code, timings, usage,
                                        prompt_version)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           %s, %s, %s, %s, %s, %s) returning id""",
                (privacy.stable_session_identifier(session_id), question,
                 result["route"], result["answer"],
                 Jsonb(result.get("citations", []), dumps=_json_for_log),
                 _query_tickers(result),
                 result.get("latency_ms", 0), result.get("cost_usd"),
                 settings.gen_model, config, corpus_version,
                 result.get("source_state"), result.get("error_code"),
                 Jsonb(result.get("timings", {}), dumps=_json_for_log),
                 Jsonb(result.get("usage", {}), dumps=_json_for_log),
                 _PROMPT_VERSION)).fetchone()
            query_id = row[0]
            events = result.get("rule_events") or []
            if events:
                # Optional companion rows: a missing table (migration not yet
                # applied) or a bad row must never cost the query log itself.
                conn.execute("savepoint rule_events")
                try:
                    conn.cursor().executemany(
                    """insert into rule_events (query_id, rule, decision, sentence, token,
                                                reason, block_n, path, evidence,
                                                figures_present, quote_covered,
                                                prompt_version, corpus_version_id)
                       values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    [(query_id, event.get("rule"), event.get("decision"),
                      event.get("sentence"), event.get("token"), event.get("reason"),
                      event.get("block"), event.get("path"), event.get("evidence"),
                      event.get("figures_present"), event.get("quote_covered"),
                      _PROMPT_VERSION, corpus_version)
                         for event in events[:rule_events.MAX_EVENTS]])
                    conn.execute("release savepoint rule_events")
                except Exception:
                    conn.execute("rollback to savepoint rule_events")
                    log.warning("rule events could not be logged", exc_info=True)
            conn.commit()
            return query_id
        finally:
            conn.close()
    except Exception:
        log.warning("query outcome could not be logged", exc_info=True)
        return None


# ----------------------------------------------------- dashboard from facts --

def _label(end_date, fiscal_identities: dict | None = None) -> str:
    # Fiscal year-end geometry cannot establish an issuer's fiscal year name.
    return fiscal_identity.label("quarter", end_date, fiscal_identities or {})


def _company_fiscal_month(conn, cik: int) -> int | None:
    # Legacy geometry helper retained for existing offline callers; live labels use verified identities.
    row = conn.execute("select fiscal_year_end from companies where cik = %s", (cik,)).fetchone()
    return fiscal.fiscal_year_end_month(row[0]) if row else None


def is_ingested(ticker: str) -> bool:
    conn = db.connect()
    try:
        company = facts.lookup_company(conn, ticker)
        return bool(company and company_readiness(conn, int(company[0])).ready)
    finally:
        conn.close()


def ingested_tickers() -> list[str]:
    conn = db.connect()
    try:
        return [ticker for (ticker,) in conn.execute(
            """select distinct ct.ticker
               from company_tickers ct
               where exists (
                   select 1 from filings fi
                   where fi.cik = ct.cik and fi.status = 'ingested'
               )
                 and exists (select 1 from chunks ch where ch.cik = ct.cik)
                 and exists (select 1 from facts f where f.cik = ct.cik)
               order by ct.ticker"""
        )]
    finally:
        conn.close()


def _series(conn, cik: int, metric: str, n: int = 8) -> list[dict]:
    # Console charts and the full statement view must select the same facts,
    # including safe year-to-date derivation and non-additive EPS/share gaps.
    item = statements.line_item(metric)
    rows = statements.fetch_rows(conn, cik, list(item.concepts))
    selected = statements.canonical_series(item, rows)["quarter"][:n]
    return [{**row, "unit": item.unit} for row in reversed(selected)]


def _source_record(cik: int, row: dict) -> dict[str, Any]:
    accession = row.get("accession") or ""
    primary_doc = row.get("primary_doc") or ""
    return {
        **earnings.earnings_metadata(row),
        "concept": f"us-gaap:{row.get('concept')}" if row.get("concept") else None,
        "value": float(row["val"]) if row.get("val") is not None else row.get("value"),
        "period_start": str(row.get("start_date") or row.get("start") or ""),
        "period_end": str(row.get("end_date") or row.get("end") or ""),
        "filed_date": str(row.get("filed") or ""),
        "form": row.get("form"),
        "accession": accession or None,
        "primary_doc": primary_doc or None,
        "url": (EdgarClient.document_url(cik, accession, primary_doc or f"{accession}-index.htm")
                if accession else None),
    }


def _provenance_graph(cik: int, rows: list[dict], unit: str) -> tuple[list[dict], list[dict], list[str]]:
    """Return filed leaves, explicit subtraction nodes, and ordered metric inputs."""
    leaves, derivations = {}, {}
    budget = [1024]
    def visit(source: dict) -> str:
        prefix = "SD" if source["derived"] else "SF"
        identifier = f"{prefix}-{cik}-{facts.source_fingerprint(source)[:24]}"
        if identifier in leaves or identifier in derivations:
            return identifier
        if not source["derived"]:
            leaves[identifier] = {**_source_record(cik, source), "id": identifier,
                                  "unit": source["unit"], "derived": False}
            return identifier
        inputs = [visit(child) for child in source["derivation_sources"]]
        derivations[identifier] = {"id": identifier, "concept": f"us-gaap:{source['concept']}" if source.get("concept") else None,
            **earnings.earnings_metadata(source),
            "value": source["value"], "unit": source["unit"], "period_start": source["start"], "period_end": source["end"],
            "derived": True, "derived_from": source["derived_from"], "op": "subtract",
            "formula": " − ".join(inputs), "inputs": inputs}
        return identifier
    roots = []
    for row in rows:
        snapshot = facts.source_snapshot(row, row.get("unit") or unit, _budget=budget)
        facts.validate_filed_source_identity(snapshot)
        roots.append(visit(snapshot))
    return list(leaves.values()), list(derivations.values()), roots


def _metric_provenance(
    cik: int,
    metric: str,
    rows: list[dict],
    *,
    period_end=None,
    formula: str | None = None,
    year_end_month: int | None = None,
    fiscal_identities: dict | None = None,
    unit: str | None = None,
) -> dict[str, Any] | None:
    # year_end_month remains accepted for older callers, but cannot prove a fiscal label.
    if not rows:
        return None
    direct = rows[0]
    # Provenance used to flatten one level and mislabel normalized Q2/Q3 as
    # filed inputs of Q4. Keep all intermediate formulas beside raw leaves.
    try:
        source_records, derivations, root_inputs = _provenance_graph(cik, rows, direct.get("unit") or facts.default_unit(metric))
    except (TypeError, ValueError):
        return None
    end = period_end or direct.get("end_date")
    filed_dates = [source["filed_date"] for source in source_records
                   if source["filed_date"]]
    accessions = list(dict.fromkeys(
        source["accession"] for source in source_records if source["accession"]))
    forms = list(dict.fromkeys(
        source["form"] for source in source_records if source["form"]))
    concepts = list(dict.fromkeys(
        source["concept"] for source in source_records if source["concept"]))
    derived = bool(formula or any(row.get("derived") for row in rows))
    return {
        "metric": metric,
        **(earnings.earnings_metadata({**direct, 'metric': metric}) if len(rows) == 1 else
           {'earnings_scope': earnings.source_earnings_scope(direct), 'earnings_scope_basis': 'same_scope_inputs'}
           if metric == 'net_income_yoy' and earnings.compatible_earnings(rows) else {}),
        **({'value': float(direct['val']), 'period_start': str(direct.get('start_date') or '') or None}
           if len(rows) == 1 and formula is None else {}),
        "period": _label(end, fiscal_identities) if end else "",
        "period_end": str(end or ""),
        "filed_date": max(filed_dates, default=""),
        "form": ", ".join(forms),
        "accession": accessions[0] if len(accessions) == 1 else None,
        "accessions": accessions,
        "concept": " + ".join(concepts),
        "unit": unit or ("ratio" if metric == "gross_margin"
                 else direct.get("unit") or facts.default_unit(metric)),
        "source": "Derived from SEC XBRL" if derived else "SEC XBRL",
        "url": next((source["url"] for source in source_records if source["url"]), None),
        "derived": derived,
        "formula": formula or (("year-to-date amount minus the preceding year-to-date amount"
                                 if direct.get("derived_from") == "year_to_date" else "full year minus Q1–Q3")
                                if derived else None),
        "sources": source_records,
        "derivations": derivations,
        "root_inputs": root_inputs,
    }


def _financial_activity_ends(conn, cik: int, revenue_ends: set[date]) -> set[date]:
    """Match the selected revenue dates before limiting financing observations."""
    matched: set[date] = set()
    for key in statements.GROSS_PROFIT_SCOPE_LINES:
        item = statements.line_item(key)
        rows = statements.fetch_rows(conn, cik, list(item.concepts))
        # Each bounded source may have newer quarters than the revenue source.
        # Slicing it independently could conceal an older matching activity.
        matched.update(row["end_date"] for row in statements.canonical_series(item, rows)["quarter"]
                       if row["end_date"] in revenue_ends)
    return matched


def _margin_series(conn, cik: int, n: int = 8, *, unavailable_reasons: dict | None = None) -> list[dict[str, Any]]:
    """Gross margin with the exact numerator and denominator facts retained."""
    revenue = {row["end_date"]: row for row in _series(conn, cik, "revenue", n)}
    gross = {row["end_date"]: row for row in _series(conn, cik, "gross_profit", n)}
    cost = {
        row["end_date"]: row for row in _series(conn, cik, "cost_of_revenue", n)
    }
    points: list[dict[str, Any]] = []
    financial_activity = None
    for end, revenue_row in revenue.items():
        revenue_value = float(revenue_row["val"])
        if revenue_value <= 0:
            if unavailable_reasons is not None:
                unavailable_reasons[end] = "A positive revenue denominator is required for gross margin."
            continue
        if end in gross:
            if gross[end].get("start_date") != revenue_row.get("start_date"):
                if unavailable_reasons is not None:
                    unavailable_reasons[end] = "The filed gross-profit subtotal does not match the revenue period."
                continue
            numerator = float(gross[end]["val"])
            source_rows = [gross[end], revenue_row]
            formula = "gross profit ÷ revenue"
        elif end in cost and cost[end].get("start_date") == revenue_row.get("start_date"):
            # Matching dates do not establish matching economic scope. Read
            # the bounded source once, only when a missing subtotal needs
            # reconstruction, and retain genuine zero financial-activity rows.
            if financial_activity is None:
                financial_activity = _financial_activity_ends(conn, cik, set(revenue))
            if end in financial_activity:
                if unavailable_reasons is not None:
                    unavailable_reasons[end] = statements.GROSS_PROFIT_SCOPE_REASON
                continue
            numerator = revenue_value - float(cost[end]["val"])
            source_rows = [revenue_row, cost[end]]
            formula = "(revenue − cost of revenue) ÷ revenue"
        else:
            continue
        points.append({
            "end_date": end,
            "value": numerator / revenue_value,
            "source_rows": source_rows,
            "formula": formula,
        })
    return sorted(points, key=lambda point: point["end_date"])


def _aligned_row(rows: list[dict], anchor: dict | None) -> dict | None:
    if anchor is None:
        return None
    return next((row for row in rows if row["end_date"] == anchor["end_date"]
                 and row.get("start_date") == anchor.get("start_date")), None)


def _year_ago_row(rows: list[dict], current: dict | None, fiscal_identities: dict) -> dict | None:
    if current is None:
        return None
    identity = fiscal_identities.get(str(current["end_date"]))
    if identity is None:
        return None
    return next((row for row in reversed(rows)
                 if (prior := fiscal_identities.get(str(row["end_date"])))
                 and prior["fiscal_year"] == identity["fiscal_year"] - 1
                 and prior["fiscal_quarter"] == identity["fiscal_quarter"]), None)


def overview(ticker: str) -> dict:
    conn = db.connect()
    try:
        company = facts.lookup_company(conn, ticker)
        if company is None:
            raise LookupError(f"Unknown ticker: {facts.normalize_ticker(ticker)}")
        cik, name, primary_ticker = company
        identities = fiscal_identity.load_identities(conn, cik)
        series = {key: _series(conn, cik, metric, 8) for key, metric in (
            ("revenue", "revenue"), ("net_income", "net_income"), ("eps", "eps_diluted"))}
        margin_reasons: dict = {}
        margins = _margin_series(conn, cik, 8, unavailable_reasons=margin_reasons)
        candidates = [row for rows in series.values() for row in rows]
        anchor = series["revenue"][-1] if series["revenue"] else max(candidates, key=lambda row: row["end_date"], default=None)
        current = {key: _aligned_row(rows, anchor) for key, rows in series.items()}
        metric_provenance: dict[str, dict | None] = {}
        changes: dict[str, float | None] = {}
        comparisons = {}
        for key, now in current.items():
            metric = "eps_diluted" if key == "eps" else key
            metric_provenance[key] = _metric_provenance(cik, metric, [now] if now else [], fiscal_identities=identities)
            prior = _year_ago_row(series[key], now, identities)
            if key == 'net_income' and now is not None and prior is not None and not earnings.compatible_earnings([now, prior]):
                scope = earnings.source_earnings_scope(now)
                if scope in earnings.KNOWN:
                    # Retain the current source-selected level. Only its comparison
                    # searches the original candidates for the same attribution.
                    from dataclasses import replace
                    item = statements.line_item('net_income')
                    item = replace(item, concepts=tuple(name for name in item.concepts if earnings.SCOPES.get(name) == scope))
                    rows = statements.fetch_rows(conn, cik, list(item.concepts))
                    candidates = statements.canonical_series(item, rows)['quarter']
                    matched = _year_ago_row(list(reversed(candidates)), now, identities)
                    if matched is not None:
                        prior = {**matched, 'unit': item.unit}
            change_key = f"{key}_yoy"
            changes[change_key] = None
            metric_provenance[change_key] = None
            compatible = now is not None and prior is not None
            if compatible and key == 'net_income':
                compatible = earnings.compatible_earnings([now, prior])
            if compatible and key == 'eps':
                compatible = all(earnings.concept(row) == 'EarningsPerShareDiluted' and not row.get('derived') for row in (now, prior))
            if compatible and float(prior["val"]) != 0:
                # Reuse the analytical engine's signed-base convention so
                # an improving loss does not appear as negative growth.
                changes[change_key] = analytics.OPS["growth"]([float(now["val"]), float(prior["val"])], {})
                formula = f"({metric} {_label(now['end_date'], identities)} − {metric} {_label(prior['end_date'], identities)}) ÷ |prior-year {metric}|"
                metric_provenance[change_key] = _metric_provenance(cik, change_key, [now, prior],
                    formula=formula, fiscal_identities=identities, unit="ratio")
            prior_source = _metric_provenance(cik, metric, [prior] if prior else [], fiscal_identities=identities)
            compatible = compatible and earnings.comparable_headline_periods(metric_provenance[key], prior_source)
            def observation(row, source):
                if row is None:
                    return None
                return {'value': float(row['val']), 'unit': row.get('unit') or facts.default_unit(metric),
                    'period_start': str(row.get('start_date') or '') or None, 'period_end': str(row.get('end_date') or '') or None,
                    **((earnings.earnings_metadata({**row, 'metric': 'net_income'}) if source else
                        {'earnings_scope': 'unknown', 'earnings_scope_basis': 'unknown'}) if key == 'net_income' else {}), 'source': source}
            reason = None
            if not compatible or metric_provenance[key] is None or prior_source is None:
                changes[change_key] = None
                metric_provenance[change_key] = None
                kind = 'unavailable'
                reason = 'The matching source-owned prior period and compatible attribution are required for a comparison.'
            elif float(prior['val']) == 0:
                kind = 'zero_base'; reason = 'The prior value is zero; a percentage change is not meaningful.'
            else:
                current_value, prior_value = float(now['val']), float(prior['val'])
                kind = ('loss_to_profit' if prior_value < 0 < current_value else 'profit_to_loss' if current_value < 0 < prior_value
                        else 'increase' if current_value > prior_value else 'decrease' if current_value < prior_value else 'unchanged')
            comparisons[key] = {'current': observation(now, metric_provenance[key]), 'prior': observation(prior, prior_source),
                                'change_kind': kind, 'change_ratio': changes[change_key], 'reason': reason}

        margin_now = next((point for point in margins if anchor and point["end_date"] == anchor["end_date"]
                           and point["source_rows"][0].get("start_date") == anchor.get("start_date")), None)
        prior_margin_row = _year_ago_row([{"end_date": point["end_date"], "point": point} for point in margins],
                                        {"end_date": margin_now["end_date"]} if margin_now else None, identities)
        margin_then = prior_margin_row["point"] if prior_margin_row else None
        metric_provenance["gross_margin"] = (_metric_provenance(cik, "gross_margin", margin_now["source_rows"],
            period_end=margin_now["end_date"], formula=margin_now["formula"], fiscal_identities=identities) if margin_now else None)
        metric_provenance["gross_margin_pp"] = (_metric_provenance(cik, "gross_margin_pp",
            margin_now["source_rows"] + margin_then["source_rows"], period_end=margin_now["end_date"],
            formula="(current-quarter gross margin − same-quarter prior-year gross margin) × 100",
            fiscal_identities=identities, unit="pp") if margin_now and margin_then else None)
        primary_source = metric_provenance["revenue"] or next(
            (source for source in metric_provenance.values() if source), None)
        coverage = read_statement_coverage(conn, facts.normalize_ticker(ticker), cik,
            # An unavailable source period cannot acquire a coverage date from
            # an unverified anchor, even when the existing value is displayed.
            {"headline": primary_source.get("period_end") if primary_source else None})
        return {
            "ticker": facts.normalize_ticker(ticker), "primary_ticker": primary_ticker,
            "name": name, "cik": cik,
            "period": _label(anchor["end_date"], identities) if anchor else "",
            "filed_date": primary_source["filed_date"] if primary_source else "",
            "source": primary_source["source"] if primary_source else "SEC XBRL",
            "metric_provenance": metric_provenance,
            "metric_comparisons": comparisons,
            "statement_coverage": coverage,
            "metric_unavailable_reasons": ({"gross_margin": margin_reasons[anchor["end_date"]]}
                                          if anchor and anchor["end_date"] in margin_reasons else {}),
            "revenue_b": float(current["revenue"]["val"]) / 1e9 if current["revenue"] else None,
            "net_income_b": float(current["net_income"]["val"]) / 1e9 if current["net_income"] else None,
            "eps": float(current["eps"]["val"]) if current["eps"] else None,
            **changes,
            "gross_margin": margin_now["value"] if margin_now else None,
            "gross_margin_pp": (analytics.OPS["pp_change"]([margin_now["value"], margin_then["value"]], {})
                                if margin_now and margin_then else None),
        }
    finally:
        conn.close()


# Three ingested years is twelve quarters; the chart shows whatever actually
# exists and the caption states the honest span.
METRIC_SERIES_QUARTERS = 12


def metric_series(ticker: str, metric: str) -> list[tuple[str, float]]:
    conn = db.connect()
    try:
        company = facts.lookup_company(conn, ticker)
        if not company:
            return []
        cik = company[0]
        identities = fiscal_identity.load_identities(conn, cik)
        if metric == "gross_margin":
            return [(_label(point["end_date"], identities), point["value"])
                    for point in _margin_series(
                        conn, cik, METRIC_SERIES_QUARTERS)]
        column = {"revenue": "revenue", "net_income": "net_income",
                  "eps": "eps_diluted"}[metric]
        scale = 1.0 if metric == "eps" else 1e9
        return [(_label(r["end_date"], identities), float(r["val"]) / scale)
                for r in _series(conn, cik, column, METRIC_SERIES_QUARTERS)]
    finally:
        conn.close()


def ingested_coverage(ticker: str) -> dict | None:
    """Honest ingested-history span for the console: real dates, not the
    ingestion window. A company public for two years reports two years."""
    conn = db.connect()
    try:
        row = conn.execute(
            """select count(*), min(f.filing_date), max(f.filing_date)
               from filings f join company_tickers ct on ct.cik = f.cik
               where ct.ticker = %s and f.status = 'ingested'""",
            (ticker.upper(),)).fetchone()
    finally:
        conn.close()
    if not row or not row[0]:
        return None
    count, oldest, newest = row
    years = max((newest - oldest).days / 365.25, 0.0)
    return {"filings": int(count), "oldest": oldest, "newest": newest,
            "years": round(years, 1)}
