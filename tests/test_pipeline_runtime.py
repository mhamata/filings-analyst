from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from eval.metrics import numeric_evidence_details
from fa import agent_graph, pipeline
from fa.operations import ServingReadinessSnapshot
from tests.provider_helpers import KEY_TAIL, provider_outage_error, rejected_key_error


class _ConcurrentGraph:
    def __init__(self, barrier: threading.Barrier):
        self.barrier = barrier
        self.active = 0
        self.maximum_active = 0
        self.lock = threading.Lock()

    def stream(self, state, config, stream_mode):
        with self.lock:
            self.active += 1
            self.maximum_active = max(self.maximum_active, self.active)
        self.barrier.wait(timeout=2)
        time.sleep(0.02)
        yield "updates", {"finish": {
            "answer": state["question"], "route": "narrative", "citations": []}}
        with self.lock:
            self.active -= 1


class _StreamingGraph:
    def stream(self, state, config, stream_mode):
        message = SimpleNamespace(
            content="Revenue",
            usage_metadata={"input_tokens": 2, "output_tokens": 1, "total_tokens": 3},
            response_metadata={"model_name": "gpt-test"},
        )
        yield "messages", (message, {"langgraph_node": "generate"})
        yield "updates", {"finish": {
            "answer": "Revenue", "route": "numeric", "citations": []}}


class _FailingGraph:
    def stream(self, state, config, stream_mode):
        raise RuntimeError("model failed")
        yield


class _VerificationFailedGraph:
    def stream(self, state, config, stream_mode):
        yield "updates", {"finish": {
            "answer": "No numeric answer passed verification.",
            "route": "numeric",
            "citations": [],
            "verification_failed": True,
        }}


class _EvidenceGapGraph:
    def __init__(self, code: str, *, as_result_code: bool = False):
        self.code = code
        self.as_result_code = as_result_code

    def stream(self, state, config, stream_mode):
        outcome = {
            "answer": "The requested evidence is not available in the filing corpus.",
            "route": "narrative",
            "citations": [],
            "analysis": {"tickers": ["AAPL"], "route": "narrative"},
        }
        if self.as_result_code:
            outcome["result_code"] = self.code
        else:
            outcome[self.code] = True
        yield "updates", {"finish": outcome}


class _EvidenceGapAgentGraph:
    def __init__(self, code: str):
        self.code = code

    def stream(self, state, stream_mode, config=None):
        yield {"finish": {
            "answer": "The requested evidence is not available in the filing corpus.",
            "route": "agent",
            "citations": [],
            "steps": 1,
            "tickers": ["MSFT"],
            "error_code": self.code,
        }}


class _ConcurrentAgentGraph:
    def __init__(self, barrier: threading.Barrier):
        self.barrier = barrier
        self.active = 0
        self.maximum_active = 0
        self.lock = threading.Lock()

    def stream(self, state, stream_mode, config=None):
        with self.lock:
            self.active += 1
            self.maximum_active = max(self.maximum_active, self.active)
        self.barrier.wait(timeout=2)
        time.sleep(0.02)
        yield {"finish": {
            "answer": "grounded", "route": "agent", "citations": [], "steps": 1}}
        with self.lock:
            self.active -= 1


class _BoundEvidenceAgentGraph:
    def __init__(self, result):
        self.result = result

    def stream(self, state, stream_mode, config=None):
        yield {"finish": self.result}


class _FailingAgentGraph:
    def stream(self, state, stream_mode, config=None):
        raise RuntimeError("agent failed")
        yield


def _allow_offline_answers(monkeypatch, graph) -> None:
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(pipeline, "_get_graph", lambda: graph)
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True))
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: None)


def test_two_answer_requests_can_execute_at_the_same_time(monkeypatch):
    graph = _ConcurrentGraph(threading.Barrier(2))
    _allow_offline_answers(monkeypatch, graph)
    monkeypatch.setattr(pipeline, "_answer_slots", threading.BoundedSemaphore(2))

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            lambda value: pipeline.answer(value, session_id=value), ["one", "two"]))

    assert graph.maximum_active == 2
    assert {result["answer"] for result in results} == {"one", "two"}


def test_byok_answers_enforce_provider_limits_without_a_spend_reservation(
    monkeypatch,
):
    observations = []

    class Graph:
        def stream(self, state, config, stream_mode):
            budget = pipeline.model_budget.current_budget()
            observations.append((budget, bool(config.get("callbacks"))))
            yield "updates", {"finish": {
                "answer": "grounded", "route": "narrative", "citations": [],
            }}

    _allow_offline_answers(monkeypatch, Graph())

    result = pipeline.answer(
        "What did the filing say?", session_id="byok", api_key="sk-user-key"
    )

    assert result["answer"] == "grounded"
    assert observations[0][0] is not None
    assert observations[0][0].max_calls == pipeline.settings.answer_max_model_calls
    assert observations[0][1] is True


def test_verification_failure_survives_the_public_answer_contract(monkeypatch):
    _allow_offline_answers(monkeypatch, _VerificationFailedGraph())
    logged = []
    monkeypatch.setattr(
        pipeline, "_log_query",
        lambda session_id, question, result: logged.append(result) or 42,
    )

    result = pipeline.answer("What was revenue?", session_id="verification")

    assert result["route"] == "numeric"
    assert result["verification_failed"] is True
    assert result["error_code"] == "verification_failed"
    assert result["source_state"] == "unavailable"
    assert result["tier"] is None
    assert logged[0]["error_code"] == "verification_failed"


@pytest.mark.parametrize("code,as_result_code", [
    ("evidence_unavailable", False),
    ("outside_corpus_transcript", True),
])
def test_evidence_gap_survives_fixed_answer_contract_and_logging(
    monkeypatch, code, as_result_code,
):
    _allow_offline_answers(
        monkeypatch, _EvidenceGapGraph(code, as_result_code=as_result_code)
    )
    logged = []
    monkeypatch.setattr(
        pipeline, "_log_query",
        lambda session_id, question, result: logged.append(result) or 43,
    )

    result = pipeline.answer(
        "What does Apple disclose?", session_id="gap", context_ticker="AAPL",
        enrich=False,
    )

    assert result["error_code"] == code
    assert result["source_state"] == "unavailable"
    assert result[code] is True
    assert result["tickers"] == ["AAPL"]
    assert logged[0]["error_code"] == code
    assert pipeline._cacheable_response(result) is None


@pytest.mark.parametrize("code", [
    "evidence_unavailable",
    "outside_corpus_transcript",
])
def test_evidence_gap_survives_agent_answer_contract_and_logging(monkeypatch, code):
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(
        pipeline, "_get_agent_graph", lambda: _EvidenceGapAgentGraph(code)
    )
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True),
    )
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    logged = []
    monkeypatch.setattr(
        pipeline, "_log_query",
        lambda session_id, question, result: logged.append(result) or 44,
    )

    result = pipeline.answer_agent("What did Microsoft's call say?")

    assert result["error_code"] == code
    assert result["source_state"] == "unavailable"
    assert result[code] is True
    assert result["tickers"] == ["MSFT"]
    assert logged[0]["error_code"] == code


def test_two_agent_requests_can_execute_at_the_same_time(monkeypatch):
    graph = _ConcurrentAgentGraph(threading.Barrier(2))
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(pipeline, "_get_agent_graph", lambda: graph)
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True))
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_answer_slots", threading.BoundedSemaphore(2))

    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(
            lambda value: pipeline.answer_agent(value, session_id=value), ["one", "two"]))

    assert graph.maximum_active == 2


def test_answer_agent_returns_exact_source_bound_numeric_evidence(monkeypatch):
    fact = {
        "evidence_id": "F1",
        "metric": "revenue",
        "concept": "RevenueFromContractWithCustomerExcludingAssessedTax",
        "value": 94_036_000_000,
        "unit": "USD",
        "start": "2025-03-30",
        "end": "2025-06-28",
        "filed": "2025-08-01",
        "form": "10-Q",
        "taxonomy": "us-gaap",
        "accession": "0000320193-26-000020",
        "primary_doc": "aapl-20250628.htm",
        "cik": 320193,
        "ticker": "AAPL",
        "company": "Apple Inc.",
        "source": {
            "cik": 320193,
            "taxonomy": "us-gaap",
            "accession": "0000320193-26-000020",
            "form": "10-Q",
            "period_end": "2025-06-28",
            "primary_doc": "aapl-20250628.htm",
        },
        "derived": False,
        "tier": 1,
    }
    finished = agent_graph.finish({
        "messages": [AIMessage(content=(
            "Apple revenue for the period ended June 28, 2025 was "
            "$94.036 billion [F1]."
        ))],
        "blocks": [],
        "fact_evidence": [{
            "company": {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193},
            "result": fact,
        }],
    })
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(
        pipeline, "_get_agent_graph", lambda: _BoundEvidenceAgentGraph(finished)
    )
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True),
    )
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: None)

    result = pipeline.answer_agent("What was Apple's revenue?")
    details = numeric_evidence_details(result, {
        "expected_value": 94_036_000_000,
        "unit": "USD",
        "tickers": ["AAPL"],
        "expected_cik": 320193,
        "expected_accession": "0000320193-26-000020",
        "period_end": "2025-06-28",
        "metric": "revenue",
    })

    assert details["passed"] is True


def test_agent_finish_rejects_a_number_that_does_not_match_its_fact():
    fact = {
        "evidence_id": "F1",
        "metric": "revenue",
        "concept": "Revenues",
        "value": 100_000_000,
        "unit": "USD",
        "end": "2026-06-30",
        "filed": "2026-08-01",
        "form": "10-Q",
        "taxonomy": "us-gaap",
        "accession": "0000000042-26-000001",
        "primary_doc": "acme.htm",
        "cik": 42,
        "ticker": "ACME",
        "company": "Acme Inc.",
        "tier": 1,
    }

    result = agent_graph.finish({
        "messages": [AIMessage(content=(
            "Acme revenue for the period ended June 30, 2026 was "
            "$999 billion [F1]."
        ))],
        "blocks": [],
        "fact_evidence": [{
            "company": {"company": "Acme Inc.", "ticker": "ACME", "cik": 42},
            "result": fact,
        }],
    })

    assert result["verification_failed"] is True
    assert result["citations"] == []


def test_agent_finish_keeps_a_citation_for_a_lowercase_fact_marker():
    fact = {
        "evidence_id": "F1",
        "metric": "revenue",
        "concept": "Revenues",
        "value": 100_000_000,
        "unit": "USD",
        "end": "2026-03-31",
        "filed": "2026-04-20",
        "frame": "CY2026Q1",
        "form": "10-Q",
        "taxonomy": "us-gaap",
        "accession": "0000000042-26-000001",
        "primary_doc": "acme.htm",
        "cik": 42,
        "ticker": "ACME",
        "company": "Acme Inc.",
        "tier": 1,
    }

    result = agent_graph.finish({
        "messages": [AIMessage(content=(
            "ACME revenue was $100 million in Q1 2026 [f1]."
        ))],
        "blocks": [],
        "fact_evidence": [{
            "company": {"company": "Acme Inc.", "ticker": "ACME", "cik": 42},
            "result": fact,
        }],
    })

    assert result.get("verification_failed") is not True
    assert result["tier"] == 1
    assert [citation["evidence_id"] for citation in result["citations"]] == ["F1"]


def test_agent_exhaustion_surfaces_its_final_model_usage(monkeypatch):
    response = AIMessage(
        content="The available evidence is incomplete.",
        usage_metadata={
            "input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
        },
        response_metadata={"model_name": pipeline.settings.gen_model},
    )

    class Model:
        def invoke(self, messages):
            return response

    monkeypatch.setattr(agent_graph, "_model", lambda: Model())
    pending = AIMessage(content="", tool_calls=[{
        "name": "search_filings", "args": {"query": "risk"}, "id": "call-1",
    }])

    result = agent_graph.finish({
        "messages": [pending],
        "blocks": [],
        "fact_evidence": [],
    })
    usage = {"input_tokens": 0, "output_tokens": 0,
             "total_tokens": 0, "models": {}}
    for message in result["messages"]:
        pipeline._merge_usage(usage, message, {"langgraph_node": "finish"})

    assert result["messages"] == [response]
    assert usage["total_tokens"] == 120


def test_agent_execution_failure_refunds_and_releases_its_slot(monkeypatch):
    semaphore = threading.BoundedSemaphore(1)
    refunds = []
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(pipeline, "_get_agent_graph", lambda: _FailingAgentGraph())
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True),
    )
    monkeypatch.setattr(pipeline, "_refund_question", refunds.append)
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_answer_slots", semaphore)

    result = pipeline.answer_agent("What was revenue?")

    assert result["error_code"] == "agent_execution_failed"
    assert len(refunds) == 1
    assert semaphore.acquire(blocking=False) is True
    semaphore.release()


def test_streaming_answer_records_first_token_latency(monkeypatch):
    _allow_offline_answers(monkeypatch, _StreamingGraph())

    result = pipeline.answer("Revenue?", session_id="stream")

    assert result["timings"]["first_token_ms"] is not None


def test_graph_initialization_is_published_once_under_a_race(monkeypatch):
    compiled = object()
    pool = object()
    calls = 0
    calls_lock = threading.Lock()

    def build_once():
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.02)
        return compiled, pool

    monkeypatch.setattr(pipeline, "_graph", None)
    monkeypatch.setattr(pipeline, "_checkpoint_pool", None)
    monkeypatch.setattr(pipeline, "_build_pooled_graph", build_once)

    with ThreadPoolExecutor(max_workers=8) as executor:
        graphs = list(executor.map(lambda _value: pipeline._get_graph(), range(8)))

    assert calls == 1
    assert all(graph is compiled for graph in graphs)
    assert pipeline._checkpoint_pool is pool


def test_pooled_graph_passes_the_pool_directly_to_postgres_saver(monkeypatch):
    class Pool:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    class Saver:
        received = None
        setup_called = False

        def __init__(self, connection):
            Saver.received = connection

        def setup(self):
            Saver.setup_called = True

    pool = Pool()
    monkeypatch.setattr(pipeline, "_create_checkpoint_pool", lambda: pool)
    monkeypatch.setattr(pipeline, "build_graph", lambda checkpointer: ("graph", checkpointer))
    monkeypatch.setattr("langgraph.checkpoint.postgres.PostgresSaver", Saver)

    graph, returned_pool = pipeline._build_pooled_graph()

    assert Saver.received is pool
    assert Saver.setup_called is True
    assert graph[0] == "graph"
    assert isinstance(graph[1], Saver)
    assert returned_pool is pool


def test_busy_answer_is_typed_and_does_not_reserve_quota(monkeypatch):
    semaphore = threading.BoundedSemaphore(1)
    semaphore.acquire()
    monkeypatch.setattr(pipeline, "_answer_slots", semaphore)
    monkeypatch.setattr(
        pipeline, "settings",
        replace(pipeline.settings, answer_queue_timeout_seconds=0))
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pytest.fail("busy requests must not consume quota"))

    result = pipeline.answer("What changed?", session_id="busy")

    assert (result["route"], result["error_code"], result["can_rate"]) == (
        "service_busy", "concurrency_limit", False)


def test_missing_key_is_setup_required_without_quota_or_logging(monkeypatch):
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: None)
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pytest.fail("setup failures must not consume quota"))
    monkeypatch.setattr(
        pipeline, "_log_query",
        lambda *args, **kwargs: pytest.fail("setup failures must not be logged"))

    result = pipeline.answer("What changed?", session_id="no-key")

    assert (result["route"], result["error_code"], result["can_rate"]) == (
        "setup_required", "api_key_required", False)


def test_oversized_question_is_rejected_before_quota_or_graph_work(monkeypatch):
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(
        pipeline,
        "settings",
        replace(pipeline.settings, question_max_chars=10),
    )
    monkeypatch.setattr(
        pipeline, "_get_graph",
        lambda: pytest.fail("invalid requests must not initialize the graph"))
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pytest.fail("invalid requests must not consume quota"))

    result = pipeline.answer("This question is too long", session_id="oversized")

    assert (result["route"], result["error_code"], result["can_rate"]) == (
        "invalid_request", "question_too_long", False)


def test_session_quota_response_is_typed_and_does_not_run_the_graph(monkeypatch):
    class Graph:
        def stream(self, *args, **kwargs):
            pytest.fail("quota-exceeded requests must not invoke a model")
            yield

    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(pipeline, "_get_graph", lambda: Graph())
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(
            False, "session_question_limit", "Limit reached."))

    result = pipeline.answer("What changed?", session_id="full")

    assert (result["route"], result["error_code"], result["can_rate"]) == (
        "quota_exceeded", "session_question_limit", False)


def test_readiness_serves_a_usable_corpus_with_nonfatal_failures(monkeypatch):
    snapshot = ServingReadinessSnapshot(
        status="ready_with_warnings", database="available", migrations="current",
        has_companies=True, has_ingested_filings=True, has_chunks=True,
        has_tier1_facts=True, has_ingestion_failures=True,
        reasons=("filing ingestion failures need attention",))
    monkeypatch.setattr(
        pipeline.operations, "serving_readiness_snapshot", lambda: snapshot
    )

    report = pipeline.readiness()

    assert (report["ready"], report["code"]) == (True, "ready_with_warnings")


def test_readiness_surfaces_pending_and_skipped_corpus_warnings(monkeypatch):
    snapshot = ServingReadinessSnapshot(
        status="ready_with_warnings", database="available", migrations="current",
        has_companies=True, has_ingested_filings=True, has_chunks=True,
        has_tier1_facts=True, has_pending_filings=True, has_skipped_filings=True,
        reasons=(
            pipeline.operations.PENDING_FILINGS_WARNING,
            pipeline.operations.SKIPPED_FILINGS_WARNING,
        ),
    )
    monkeypatch.setattr(
        pipeline.operations, "serving_readiness_snapshot", lambda: snapshot
    )

    report = pipeline.readiness()

    assert report["ready"] is True
    assert report["warnings"] == [
        pipeline.operations.PENDING_FILINGS_WARNING,
        pipeline.operations.SKIPPED_FILINGS_WARNING,
    ]
    assert all(warning in report["message"] for warning in report["warnings"])


def test_readiness_fails_closed_when_migrations_are_pending(monkeypatch):
    snapshot = ServingReadinessSnapshot(
        status="degraded", database="available", migrations="pending",
        has_companies=True, has_ingested_filings=True, has_chunks=True,
        has_tier1_facts=True,
        reasons=("missing migrations: 005_answer_runtime_limits.sql",))
    monkeypatch.setattr(
        pipeline.operations, "serving_readiness_snapshot", lambda: snapshot
    )

    assert pipeline.readiness()["ready"] is False


def test_readiness_fails_closed_when_the_corpus_is_empty(monkeypatch):
    snapshot = ServingReadinessSnapshot(
        status="degraded", database="available", migrations="current",
        reasons=("no ingested filing chunks are available",))
    monkeypatch.setattr(
        pipeline.operations, "serving_readiness_snapshot", lambda: snapshot
    )

    assert pipeline.readiness()["ready"] is False


class _Result:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class _UsageConnection:
    def __init__(self, reservation_row=(1,), spend=0, fail=False):
        self.reservation_row = reservation_row
        self.spend = spend
        self.fail = fail
        self.statements: list[str] = []
        self.params: list[object] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def execute(self, statement, params=None):
        self.statements.append(str(statement))
        self.params.append(params)
        if self.fail:
            raise RuntimeError("database unavailable")
        normalized = " ".join(str(statement).split()).lower()
        if "sum(cost_usd)" in normalized:
            return _Result((self.spend,))
        if "returning question_count" in normalized:
            return _Result(self.reservation_row)
        if "select max(id)" in normalized:
            return _Result((7,))
        if "returning id" in normalized:
            return _Result((42,))
        return _Result()

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def test_question_reservation_uses_one_atomic_upsert(monkeypatch):
    connection = _UsageConnection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    reservation = pipeline._reserve_question("session", operator_funded=False)

    reservation_sql = next(sql for sql in connection.statements
                           if "returning question_count" in sql)
    assert reservation.accepted is True
    assert "on conflict (session_id, window_start) do update" in reservation_sql
    assert connection.commits == 1
    assert connection.closed is True


def test_question_reservation_rolls_back_when_the_limit_wins(monkeypatch):
    connection = _UsageConnection(reservation_row=None)
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    reservation = pipeline._reserve_question("session", operator_funded=False)

    assert reservation.error_code == "session_question_limit"
    assert connection.rollbacks == 1


def test_question_reservation_fails_closed_when_accounting_is_unavailable(monkeypatch):
    connection = _UsageConnection(fail=True)
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    reservation = pipeline._reserve_question("session", operator_funded=False)

    assert reservation.error_code == "usage_service_unavailable"
    assert connection.rollbacks == 1


def test_operator_spend_guard_fails_closed_without_configured_prices(monkeypatch):
    guarded = replace(
        pipeline.settings, operator_daily_spend_limit_usd=10,
        gen_input_cost_per_million_tokens=0,
        gen_output_cost_per_million_tokens=0,
        fast_input_cost_per_million_tokens=0,
        fast_output_cost_per_million_tokens=0,
        embed_input_cost_per_million_tokens=0,
    )
    monkeypatch.setattr(pipeline, "settings", guarded)
    monkeypatch.setattr(
        pipeline.db, "connect",
        lambda: pytest.fail("invalid pricing must fail before database or model work"))

    reservation = pipeline._reserve_question("session", operator_funded=True)

    assert reservation.error_code == "spend_pricing_not_configured"


def test_operator_spend_guard_blocks_at_the_recorded_daily_limit(monkeypatch):
    guarded = replace(
        pipeline.settings, operator_daily_spend_limit_usd=5,
        gen_input_cost_per_million_tokens=1,
        gen_output_cost_per_million_tokens=2,
        fast_input_cost_per_million_tokens=1,
        fast_output_cost_per_million_tokens=2,
        embed_input_cost_per_million_tokens=1,
    )
    connection = _UsageConnection(spend=5)
    monkeypatch.setattr(pipeline, "settings", guarded)
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    reservation = pipeline._reserve_question("session", operator_funded=True)

    assert reservation.error_code == "operator_daily_spend_limit"
    assert connection.rollbacks == 1


def test_operator_spend_guard_reserves_the_bounded_maximum_before_model_work(
    monkeypatch,
):
    guarded = replace(
        pipeline.settings,
        operator_daily_spend_limit_usd=5,
        answer_max_input_tokens=1_000,
        answer_max_model_calls=1,
        model_max_output_tokens=100,
        gen_input_cost_per_million_tokens=1,
        gen_output_cost_per_million_tokens=2,
        fast_input_cost_per_million_tokens=1,
        fast_output_cost_per_million_tokens=2,
        embed_input_cost_per_million_tokens=1,
    )
    connection = _UsageConnection(spend=0)
    monkeypatch.setattr(pipeline, "settings", guarded)
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    reservation = pipeline._reserve_question("session", operator_funded=True)

    upsert_params = next(
        params
        for statement, params in zip(connection.statements, connection.params)
        if "returning question_count" in statement.lower()
    )
    assert reservation.reserved_cost_usd == pytest.approx(
        pipeline._maximum_answer_cost_usd()
    )
    assert upsert_params[1] == pytest.approx(reservation.reserved_cost_usd)
    assert upsert_params[2] == pytest.approx(reservation.reserved_cost_usd)


def test_concurrent_near_limit_reservations_cannot_both_cross_the_ceiling(
    monkeypatch,
):
    guarded = replace(
        pipeline.settings,
        operator_daily_spend_limit_usd=1,
        answer_max_input_tokens=1_000,
        answer_max_model_calls=1,
        model_max_output_tokens=100,
        gen_input_cost_per_million_tokens=1,
        gen_output_cost_per_million_tokens=2,
        fast_input_cost_per_million_tokens=1,
        fast_output_cost_per_million_tokens=2,
        embed_input_cost_per_million_tokens=1,
    )
    monkeypatch.setattr(pipeline, "settings", guarded)
    reservation_cost = pipeline._maximum_answer_cost_usd()

    class Ledger:
        def __init__(self):
            self.lock = threading.Lock()
            self.spend = guarded.operator_daily_spend_limit_usd - 1.5 * reservation_cost

        def connect(self):
            ledger = self

            class Connection:
                held = False

                def execute(self, statement, params=None):
                    normalized = " ".join(str(statement).lower().split())
                    if "pg_advisory_xact_lock" in normalized:
                        ledger.lock.acquire()
                        self.held = True
                        return _Result()
                    if "sum(cost_usd)" in normalized:
                        return _Result((ledger.spend,))
                    if "returning question_count" in normalized:
                        ledger.spend += float(params[1])
                        return _Result((1,))
                    return _Result()

                def _release(self):
                    if self.held:
                        self.held = False
                        ledger.lock.release()

                def commit(self):
                    self._release()

                def rollback(self):
                    self._release()

                def close(self):
                    self._release()

            return Connection()

    ledger = Ledger()
    monkeypatch.setattr(pipeline.db, "connect", ledger.connect)

    with ThreadPoolExecutor(max_workers=2) as executor:
        reservations = list(executor.map(
            lambda identity: pipeline._reserve_question(
                identity, operator_funded=True
            ),
            ("first", "second"),
        ))

    assert sum(item.accepted for item in reservations) == 1
    assert ledger.spend <= guarded.operator_daily_spend_limit_usd


def test_usage_cost_uses_configured_prices_for_each_model(monkeypatch):
    priced = replace(
        pipeline.settings,
        gen_input_cost_per_million_tokens=1,
        gen_output_cost_per_million_tokens=2,
        fast_input_cost_per_million_tokens=0.5,
        fast_output_cost_per_million_tokens=1,
    )
    monkeypatch.setattr(pipeline, "settings", priced)
    usage = {"total_tokens": 4000, "models": {
        priced.gen_model: {"input_tokens": 1000, "output_tokens": 1000},
        priced.fast_model: {"input_tokens": 1000, "output_tokens": 1000},
    }}

    cost, complete = pipeline._usage_cost(usage)

    assert complete is True
    assert cost == pytest.approx(0.0045)


def test_more_specific_fast_model_prefix_uses_fast_price(monkeypatch):
    priced = replace(
        pipeline.settings, gen_model="gpt-5.4", fast_model="gpt-5.4-mini",
        gen_input_cost_per_million_tokens=10,
        gen_output_cost_per_million_tokens=20,
        fast_input_cost_per_million_tokens=1,
        fast_output_cost_per_million_tokens=2,
    )
    monkeypatch.setattr(pipeline, "settings", priced)

    prices = pipeline._model_prices("gpt-5.4-mini-2026-08-30")

    assert prices[:2] == (1, 2)


def test_internal_execution_failure_refunds_the_reserved_question(monkeypatch):
    _allow_offline_answers(monkeypatch, _FailingGraph())
    refunded = []
    monkeypatch.setattr(pipeline, "_refund_question", refunded.append)

    result = pipeline.answer("Revenue?", session_id="failed")

    assert result["error_code"] == "answer_execution_failed"
    assert refunded == [pipeline._usage_identity(
        "test-key",
        operator_funded=pipeline._operator_key_is_in_use(None),
        session_id="failed",
    )]


class _RejectedKeyGraph:
    """The first embeddings call fails as OpenAI fails a revoked key."""

    def stream(self, state, config, stream_mode):
        raise rejected_key_error()
        yield


def _answer_with_a_rejected_key(monkeypatch, *, visitor_key: str | None = None) -> dict:
    _allow_offline_answers(monkeypatch, _RejectedKeyGraph())
    # The server holds a key and does not require visitors to bring one, so
    # only a visitor key in the request makes the key the visitor's.
    monkeypatch.setattr(pipeline, "settings", replace(
        pipeline.settings, require_user_key=False, openai_api_key="sk-operator-test-key-0000"))
    return pipeline.answer("Revenue?", session_id="rejected", api_key=visitor_key)


def test_a_rejected_server_key_tells_the_reader_the_operator_must_act(monkeypatch):
    result = _answer_with_a_rejected_key(monkeypatch)

    assert (result["route"], result["error_code"], result["answer"]) == (
        "service_error", "provider_auth",
        "The answer service's model key was rejected; the operator needs to update it.")


def test_a_rejected_server_key_offers_no_retry(monkeypatch):
    result = _answer_with_a_rejected_key(monkeypatch)

    assert result["next_actions"] == []


def test_a_rejected_visitor_key_asks_the_visitor_to_check_it(monkeypatch):
    result = _answer_with_a_rejected_key(monkeypatch, visitor_key="sk-visitor-test-key-0000")

    assert (result["route"], result["error_code"], result["answer"]) == (
        "setup_required", "provider_auth", "Your API key was rejected; check it and try again.")


def test_a_rejected_visitor_key_keeps_the_retry_for_after_the_fix(monkeypatch):
    result = _answer_with_a_rejected_key(monkeypatch, visitor_key="sk-visitor-test-key-0000")

    assert result["next_actions"] == [{"kind": "retry"}]


def test_a_rejected_key_gives_the_reserved_question_back(monkeypatch):
    refunded = []
    monkeypatch.setattr(pipeline, "_refund_question", refunded.append)

    _answer_with_a_rejected_key(monkeypatch)

    assert len(refunded) == 1


def test_a_rejected_key_is_logged_by_owner_without_the_key_or_a_traceback(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger="fa.pipeline"):
        _answer_with_a_rejected_key(monkeypatch)

    (record,) = [r for r in caplog.records if "rejected" in r.getMessage()]
    assert "rejected the operator key" in record.getMessage()
    assert record.exc_info is None and KEY_TAIL not in caplog.text


def test_a_provider_outage_is_still_the_generic_retryable_failure(monkeypatch):
    class OutageGraph:
        def stream(self, state, config, stream_mode):
            raise provider_outage_error()
            yield

    _allow_offline_answers(monkeypatch, OutageGraph())

    result = pipeline.answer("Revenue?", session_id="outage")

    assert (result["error_code"], result["next_actions"]) == (
        "answer_execution_failed", [{"kind": "retry"}])


def test_same_byok_key_shares_quota_across_conversation_sessions(monkeypatch):
    class Graph:
        def __init__(self):
            self.thread_ids = []

        def stream(self, state, config, stream_mode):
            self.thread_ids.append(config["configurable"]["thread_id"])
            yield "updates", {"finish": {
                "answer": "grounded", "route": "narrative", "citations": []}}

    graph = Graph()
    identities = []
    raw_key = "sk-user-refresh-proof"
    monkeypatch.setattr(pipeline, "_get_graph", lambda: graph)
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda identity, **kwargs: identities.append(identity) or pipeline._Reservation(True))
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: None)

    pipeline.answer("First?", session_id="before-refresh", api_key=raw_key)
    pipeline.answer("Second?", session_id="after-refresh", api_key=raw_key)

    assert identities[0] == identities[1]
    assert raw_key not in identities[0]
    assert graph.thread_ids == [
        pipeline.privacy.stable_session_identifier("before-refresh"),
        pipeline.privacy.stable_session_identifier("after-refresh"),
    ]
    assert "before-refresh" not in graph.thread_ids
    assert "after-refresh" not in graph.thread_ids


def test_operator_funded_quota_is_isolated_per_browser_session():
    first = pipeline._usage_identity(
        "same-operator-key", operator_funded=True, session_id="browser-one"
    )
    second = pipeline._usage_identity(
        "same-operator-key", operator_funded=True, session_id="browser-two"
    )

    assert first != second
    assert "browser-one" not in first
    assert "browser-two" not in second


def test_quota_sql_receives_only_a_one_way_key_identity(monkeypatch):
    connection = _UsageConnection()
    raw_key = "sk-never-enters-sql"
    identity = pipeline._usage_identity(raw_key, operator_funded=False)
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    reservation = pipeline._reserve_question(identity, operator_funded=False)

    assert reservation.accepted is True
    assert raw_key not in repr(connection.params)
    assert identity in repr(connection.params)


def test_query_telemetry_records_provenance_without_a_key(monkeypatch):
    connection = _UsageConnection()
    secret = "sk-secret-must-not-appear"
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)
    monkeypatch.setattr(
        pipeline, "settings", replace(pipeline.settings, openai_api_key=secret))
    result = {
        "route": "numeric", "answer": "Revenue was reported [F1].",
        "citations": [{"n": "F1"}], "tickers": ["aapl"], "latency_ms": 25,
        "cost_usd": 0.001, "source_state": "tier_1_xbrl", "error_code": None,
        "timings": {"nodes_ms": {"facts": 4}, "total_ms": 25},
        "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
                  "models": {}},
    }

    query_id = pipeline._log_query("session", "What was revenue?", result)

    all_params = repr(connection.params)
    assert query_id == 42
    assert secret not in all_params
    assert "'session'" not in all_params
    assert pipeline.privacy.stable_session_identifier("session") in all_params
    assert "tier_1_xbrl" in all_params


def test_usage_metadata_is_grouped_by_reported_model():
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "models": {}}
    message = SimpleNamespace(
        usage_metadata={"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
        response_metadata={"model_name": "gpt-test"},
    )

    pipeline._merge_usage(usage, message)

    assert usage == {
        "input_tokens": 10, "output_tokens": 4, "total_tokens": 14, "cached_tokens": 0,
        "models": {"gpt-test": {
            "input_tokens": 10, "output_tokens": 4, "total_tokens": 14, "cached_tokens": 0}},
    }
