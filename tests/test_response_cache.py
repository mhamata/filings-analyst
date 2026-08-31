from __future__ import annotations

import threading
from dataclasses import replace

import pytest

from fa import pipeline
from fa.config import validate_settings


_SEC_CITATION = {
    "n": 1,
    "header": "ACME 2026 10-Q",
    "snippet": "Revenue was $10 million.",
    "url": "https://www.sec.gov/Archives/edgar/data/42/report.htm",
}


class _StandaloneGraph:
    def stream(self, state, config, stream_mode):
        yield "updates", {"finish": {
            "answer": "Revenue was $10 million [1].",
            "route": "numeric",
            "tier": 1,
            "citations": [_SEC_CITATION],
        }}


def _offline_runtime(monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "_effective_key", lambda _key: "test-key")
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True),
    )
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args, **kwargs: 17)
    monkeypatch.setattr(pipeline, "_answer_slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(
        pipeline, "settings",
        replace(pipeline.settings, web_enrich=False, response_cache_enabled=True),
    )


def test_conversational_requests_are_never_cache_eligible() -> None:
    assert pipeline._response_cache_requested(
        standalone=False,
        include_context=False,
        enrichment_enabled=False,
        on_event=None,
        on_token=None,
    ) is False


def test_web_and_eval_context_requests_are_not_cache_eligible() -> None:
    assert pipeline._response_cache_requested(
        standalone=True,
        include_context=True,
        enrichment_enabled=False,
        on_event=None,
        on_token=None,
    ) is False
    assert pipeline._response_cache_requested(
        standalone=True,
        include_context=False,
        enrichment_enabled=True,
        on_event=None,
        on_token=None,
    ) is False
    assert pipeline._response_cache_requested(
        standalone=True,
        include_context=False,
        enrichment_enabled=False,
        on_event=lambda _label: None,
        on_token=lambda _delta: None,
    ) is True


def test_cache_key_changes_with_corpus_version_and_ticker() -> None:
    base = pipeline._response_cache_key("Revenue?", "ACME", 7)

    assert pipeline._response_cache_key("Revenue?", "ACME", 8) != base
    assert pipeline._response_cache_key("Revenue?", "OTHER", 7) != base


def test_only_successful_sec_cited_results_are_cacheable() -> None:
    result = {
        "answer": "Revenue was $10 million [1].",
        "route": "numeric",
        "tier": 1,
        "citations": [_SEC_CITATION],
        "source_state": "tier_1_xbrl",
        "error_code": None,
        "enrichment": None,
    }

    assert pipeline._cacheable_response(result) is not None
    assert pipeline._cacheable_response({**result, "citations": []}) is None
    assert pipeline._cacheable_response({
        **result,
        "citations": [{**_SEC_CITATION, "url": "https://example.com/report"}],
    }) is None
    assert pipeline._cacheable_response({
        **result, "source_state": "policy_refusal",
    }) is None
    assert pipeline._cacheable_response({
        **result, "error_code": "verification_failed",
    }) is None
    assert pipeline._cacheable_response({
        **result, "error_code": "evidence_unavailable",
    }) is None
    assert pipeline._cacheable_response({
        **result, "error_code": "outside_corpus_transcript",
    }) is None


def test_standalone_cache_hit_skips_every_graph_and_model_path(monkeypatch) -> None:
    _offline_runtime(monkeypatch)
    cached_response = {
        "answer": "Revenue was $10 million [1].",
        "route": "numeric",
        "tier": 1,
        "citations": [_SEC_CITATION],
        "suggestions": [],
        "enrichment": None,
        "selected_accessions": ["0000000042-26-000001"],
        "tickers": ["ACME"],
        "source_state": "tier_1_xbrl",
    }
    monkeypatch.setattr(
        pipeline, "_lookup_response_cache",
        lambda *_args: pipeline._CacheLookup("a" * 64, 7, cached_response),
    )
    monkeypatch.setattr(
        pipeline, "_get_graph",
        lambda: pytest.fail("a standalone cache hit must not load chat state"),
    )
    monkeypatch.setattr(
        pipeline, "_get_standalone_graph",
        lambda: pytest.fail("a cache hit must not initialize a graph"),
    )

    result = pipeline.answer(
        "Revenue?", session_id="session-one", enrich=False, standalone=True,
    )

    assert result["cache_hit"] is True
    assert result["usage"]["total_tokens"] == 0
    assert result["query_id"] == 17


def test_standalone_cache_hit_replays_progress_and_answer_callbacks(monkeypatch) -> None:
    _offline_runtime(monkeypatch)
    cached_response = {
        "answer": "Revenue was $10 million [1].",
        "route": "numeric",
        "tier": 1,
        "citations": [_SEC_CITATION],
        "suggestions": [],
        "enrichment": None,
        "selected_accessions": [],
        "tickers": ["ACME"],
        "source_state": "tier_1_xbrl",
    }
    monkeypatch.setattr(
        pipeline, "_lookup_response_cache",
        lambda *_args: pipeline._CacheLookup("a" * 64, 7, cached_response),
    )
    events: list[str] = []
    tokens: list[str] = []

    result = pipeline.answer(
        "Revenue?",
        enrich=False,
        standalone=True,
        on_event=events.append,
        on_token=tokens.append,
    )

    assert result["cache_hit"] is True
    assert events == ["Using a verified cached filing answer"]
    assert tokens == [cached_response["answer"]]


def test_cache_hit_ignores_callback_failures(monkeypatch) -> None:
    _offline_runtime(monkeypatch)
    cached_response = {
        "answer": "Revenue was $10 million [1].",
        "route": "numeric",
        "tier": 1,
        "citations": [_SEC_CITATION],
        "suggestions": [],
        "enrichment": None,
        "selected_accessions": [],
        "tickers": ["ACME"],
        "source_state": "tier_1_xbrl",
    }
    monkeypatch.setattr(
        pipeline, "_lookup_response_cache",
        lambda *_args: pipeline._CacheLookup("a" * 64, 7, cached_response),
    )

    def fail(_value: str) -> None:
        raise RuntimeError("detached browser")

    result = pipeline.answer(
        "Revenue?", enrich=False, standalone=True,
        on_event=fail, on_token=fail,
    )

    assert result["cache_hit"] is True


def test_ordinary_chat_never_reads_or_writes_the_response_cache(monkeypatch) -> None:
    _offline_runtime(monkeypatch)
    monkeypatch.setattr(pipeline, "_get_graph", lambda: _StandaloneGraph())
    monkeypatch.setattr(
        pipeline, "_lookup_response_cache",
        lambda *_args: pytest.fail("chat must not read the shared response cache"),
    )
    monkeypatch.setattr(
        pipeline, "_store_response_cache",
        lambda *_args: pytest.fail("chat must not write the shared response cache"),
    )

    result = pipeline.answer("Revenue?", session_id="conversation", enrich=False)

    assert result["cache_hit"] is False


def test_standalone_miss_uses_no_checkpoint_and_stores_verified_result(monkeypatch) -> None:
    _offline_runtime(monkeypatch)
    lookup = pipeline._CacheLookup("b" * 64, 9)
    stored: list[tuple[pipeline._CacheLookup, dict]] = []
    monkeypatch.setattr(pipeline, "_lookup_response_cache", lambda *_args: lookup)
    monkeypatch.setattr(pipeline, "_get_standalone_graph", lambda: _StandaloneGraph())
    monkeypatch.setattr(
        pipeline, "_get_graph",
        lambda: pytest.fail("standalone requests must not load checkpoints"),
    )
    monkeypatch.setattr(
        pipeline, "_store_response_cache",
        lambda cache_lookup, result: stored.append((cache_lookup, result)),
    )

    result = pipeline.answer(
        "Revenue?", session_id="existing-chat", enrich=False, standalone=True,
    )

    assert result["cache_hit"] is False
    assert stored[0][0] == lookup
    assert stored[0][1]["source_state"] == "tier_1_xbrl"
    assert result["conversation_continuable"] is False


def test_cache_configuration_is_positive_and_cleanup_is_bounded() -> None:
    invalid = replace(
        pipeline.settings,
        response_cache_max_entries=10,
        response_cache_cleanup_batch_size=11,
    )

    with pytest.raises(ValueError, match="CLEANUP_BATCH_SIZE"):
        validate_settings(invalid)


def test_cache_migration_stores_no_session_or_raw_question() -> None:
    migration = (
        pipeline.db.SQL_DIR / "009_standalone_response_cache.sql"
    ).read_text(encoding="utf-8").lower()

    assert "create table if not exists response_cache" in migration
    assert "corpus_version_id" in migration
    assert "expires_at" in migration
    assert "last_accessed_at" in migration
    table_body = migration.split("create table if not exists response_cache", 1)[1]
    assert "session_id" not in table_body
    assert "question" not in table_body
