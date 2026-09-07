"""Explicit filing selection never widens through routing, cache or evidence."""
from types import SimpleNamespace
from dataclasses import replace

import pytest
from pydantic import ValidationError

from fa import db, filing_scope as scopes, graph, pipeline
from fa.retrievers import ContextBlock
from tests.test_response_cache import _offline_runtime

OLD = "0000320193-24-000123"
NEW = "0000320193-25-000079"


def selected(accessions=None):
    request = scopes.FilingScope(ticker="AAPL", accessions=accessions or [OLD])
    return scopes.ValidatedScope(request, 320193, tuple(scopes.ScopedFiling(accession=accession, form="10-K", filing_date="2025-01-01", report_date="2024-12-31", indexed_passages=10) for accession in request.accessions))


def citation(accession=OLD, number=1):
    text = "Tariffs may increase costs."
    return {"n": number, "ticker": "AAPL", "cik": 320193, "accession": accession, "chunk_ids": [number],
        "header": "Apple filing", "snippet": text, "url": "https://www.sec.gov/Archives/example.htm",
        "evidence_span": {"kind": "filing_text", "text": text, "chunk_ids": [number]}}


def answer(accession=OLD):
    return {"answer": "Tariffs may increase costs [1].", "citations": [citation(accession)], "route": "narrative", "source_state": "sec_filing_text"}


@pytest.mark.parametrize("value", [{"ticker": "AAPL", "accessions": []}, {"ticker": "AAPL", "accessions": [OLD, OLD]}, {"ticker": "AAPL", "accessions": [OLD, NEW, "0000320193-26-000001"]}, {"ticker": "AAPL", "accessions": [OLD], "cik": 123}, {"ticker": "AAPL", "accessions": ["latest"]}])
def test_scope_rejects_unbounded_ambiguous_or_forged_identity(value):
    with pytest.raises(ValidationError):
        scopes.FilingScope.model_validate(value)


def test_scope_identity_is_order_independent_but_changes_with_the_selected_filings():
    assert scopes.identity(selected([NEW, OLD]).request) == scopes.identity(selected([OLD, NEW]).request) != scopes.identity(selected([OLD]).request)


def test_live_validation_reads_only_the_requested_company_and_exact_accessions(monkeypatch):
    calls = []
    class Connection:
        def execute(self, sql, params=None):
            calls.append((sql, params))
            return SimpleNamespace(fetchone=lambda: (320193,), fetchall=lambda: [(OLD, "10-K", "2025-01-01", "2024-12-31", 2)])
        def close(self):
            pass
    monkeypatch.setattr(db, "connect", Connection)
    actual = scopes.validate_live(selected().request)
    assert (actual.cik, calls[0][0], calls[-1][1], "f.accession = any(%s)" in calls[-1][0]) == (320193, "set transaction read only", (320193, [OLD]), True)


def test_a_missing_requested_filing_cannot_use_another_available_filing(monkeypatch):
    class Connection:
        def execute(self, sql, params=None):
            return SimpleNamespace(fetchone=lambda: (320193,), fetchall=lambda: [(NEW, "10-K", None, None, 2)])
        def close(self):
            pass
    monkeypatch.setattr(db, "connect", Connection)
    with pytest.raises(scopes.ScopeUnavailable, match="No latest filing was substituted"):
        scopes.validate_live(selected().request)


def test_foreign_citation_withholds_prose_as_well_as_sources():
    result = scopes.guard_result({**answer(NEW), "omitted_details": [{"text": "Foreign filing text"}]}, selected().state())
    assert (result["error_code"], result["citations"], result["omitted_details"], "Tariffs" in result["answer"]) == ("filing_scope_violation", [], [], False)


def test_unknown_citation_marker_cannot_escape_the_scope_guard():
    assert scopes.guard_result({**answer(), "answer": "Unknown text [9]."}, selected().state())["error_code"] == "filing_scope_violation"


def test_malformed_evidence_span_is_withheld_instead_of_crashing():
    assert scopes.guard_result({**answer(), "citations": [{**citation(), "evidence_span": "bad"}]}, selected().state())["error_code"] == "filing_scope_violation"


def test_a_valid_answer_discloses_indexed_passage_coverage():
    assert scopes.guard_result(answer(), selected().state())["filing_scope"]["coverage"] == "indexed_passages"


def test_ordinary_answer_clears_inherited_public_scope():
    assert "filing_scope" not in scopes.guard_result({**answer(), "filing_scope": selected().public()}, None)


def test_exact_scope_resolution_does_not_call_latest_filing_selection(monkeypatch):
    monkeypatch.setattr(db, "connect", lambda: pytest.fail("Resolved latest instead of exact source"))
    assert graph._resolve_filing_accessions({"filing_scope": selected().state(), "latest": True}) == [OLD]


@pytest.mark.parametrize("route", ["numeric", "comparison", "analysis", "recent"])
def test_scoped_questions_do_not_enter_unbounded_statement_or_companyfact_routes(route):
    assert graph._route_after_analyze({"filing_scope": selected().state(), "analysis": {"route": route}}) == "retrieve"


def test_two_selected_filings_are_each_read_without_latest_two_detection(monkeypatch):
    calls = []
    def sections(cik, labels, budget_tokens, accessions):
        calls.append(accessions)
        return [ContextBlock(1, accessions[0], "Item 1A", "Risk passage", [len(calls)], "https://www.sec.gov/Archives/example.htm")]
    monkeypatch.setattr(graph, "fetch_section_blocks", sections)
    monkeypatch.setattr(graph.deltas, "detect", lambda *args: pytest.fail("Reselected latest filings"))
    monkeypatch.setattr(graph, "_entity_guarantee", lambda *args, **kwargs: ([], [], []))
    monkeypatch.setattr(graph, "_auditor_guarantee", lambda *args, **kwargs: [])
    monkeypatch.setattr(graph, "_enrich_narrative_blocks", lambda blocks: [{**block, "cik": 320193} for block in blocks])
    scope = selected([OLD, NEW]).state()
    result = graph.retrieve({"filing_scope": scope, "standalone_question": "List risk headings", "analysis": {"enumerate": True, "target_sections": ["1A"], "filing_scope": scope}})
    assert (calls, {block["accession"] for block in result["blocks"]}) == ([[OLD], [NEW]], {OLD, NEW})


def test_malformed_parent_window_is_removed_before_generation(monkeypatch):
    monkeypatch.setattr(graph, "fetch_section_blocks", lambda *args, **kwargs: [ContextBlock(1, OLD, "Item", "Foreign text", [1], "https://www.sec.gov")])
    monkeypatch.setattr(graph, "_entity_guarantee", lambda *args, **kwargs: ([], [], []))
    monkeypatch.setattr(graph, "_auditor_guarantee", lambda *args, **kwargs: [])
    monkeypatch.setattr(graph, "_enrich_narrative_blocks", lambda blocks: [{**block, "cik": 320193, "accession": NEW} for block in blocks])
    result = graph.retrieve({"filing_scope": selected().state(), "standalone_question": "Risk headings", "analysis": {"enumerate": True, "target_sections": ["1A"]}})
    assert (result["blocks"], result["filing_scope_violation"]) == ([], True)


def test_invalid_source_is_rejected_before_key_or_allowance_processing(monkeypatch):
    monkeypatch.setattr(scopes, "validate_live", lambda scope: (_ for _ in ()).throw(scopes.ScopeUnavailable("Missing filing")))
    monkeypatch.setattr(pipeline, "_effective_key", lambda key: pytest.fail("Reached model key processing"))
    assert pipeline.answer("Risks?", filing_scope=selected().request.model_dump())["error_code"] == "filing_scope_unavailable"


def test_response_cache_separates_filing_scopes_and_unscoped_questions():
    assert len({pipeline._response_cache_key("Risks?", "AAPL", 1, scope) for scope in (None, selected().state(), selected([NEW]).state())}) == 3


def test_pipeline_isolates_checkpoints_disables_background_and_clears_unscoped_state(monkeypatch):
    _offline_runtime(monkeypatch)
    monkeypatch.setattr(pipeline, "settings", replace(pipeline.settings, response_cache_enabled=False))
    monkeypatch.setattr(scopes, "validate_live", lambda scope: selected(scope.accessions))
    calls = []
    class Graph:
        def stream(self, state, config, stream_mode):
            calls.append((state.get("filing_scope"), config["configurable"]["thread_id"], pipeline.ENRICH_ENABLED.get()))
            yield "updates", {"finish": answer()}
    monkeypatch.setattr(pipeline, "_get_graph", Graph)
    pipeline.answer("Risks?", session_id="same-conversation", enrich=True, filing_scope=selected().request.model_dump())
    pipeline.answer("Risks?", session_id="same-conversation", enrich=False)
    assert (calls[0][1] != calls[1][1], calls[0][2], calls[1][0]) == (True, False, None)


def test_pipeline_withholds_out_of_scope_answer_first_and_final_frames(monkeypatch):
    _offline_runtime(monkeypatch)
    monkeypatch.setattr(pipeline, "settings", replace(pipeline.settings, response_cache_enabled=False))
    monkeypatch.setattr(scopes, "validate_live", lambda scope: selected())
    monkeypatch.setattr(pipeline, "_refund_question", lambda *args: None)
    class Graph:
        def stream(self, state, config, stream_mode):
            yield "updates", {"finish": answer(NEW)}
    monkeypatch.setattr(pipeline, "_get_graph", Graph)
    partial = []
    final = pipeline.answer("Risks?", session_id="source-test", filing_scope=selected().request.model_dump(), on_answer=partial.append)
    assert [(value["error_code"], value["citations"]) for value in [partial[0], final]] == [("filing_scope_violation", []), ("filing_scope_violation", [])]


def test_out_of_scope_cached_answer_is_not_replayed(monkeypatch):
    _offline_runtime(monkeypatch)
    monkeypatch.setattr(scopes, "validate_live", lambda scope: selected())
    monkeypatch.setattr(pipeline, "_lookup_response_cache", lambda *args: pipeline._CacheLookup("key", 1, answer(NEW)))
    monkeypatch.setattr(pipeline, "_store_response_cache", lambda *args: None)
    class Graph:
        def stream(self, state, config, stream_mode):
            yield "updates", {"finish": answer()}
    monkeypatch.setattr(pipeline, "_get_standalone_graph", Graph)
    replayed = []
    result = pipeline.answer("Risks?", standalone=True, filing_scope=selected().request.model_dump(), on_token=replayed.append)
    assert (result["cache_hit"], replayed, result["citations"][0]["accession"]) == (False, [], OLD)


def test_entity_helper_never_retries_against_all_filings(monkeypatch):
    calls = []
    monkeypatch.setattr(graph, "_question_subjects", lambda *args: ["virtu"])
    monkeypatch.setattr(graph.db, "connect", lambda: SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: (1,)), close=lambda: None))
    class Retriever:
        def __init__(self, **options):
            calls.append(options["accessions"])
        def invoke(self, question):
            return []
    monkeypatch.setattr(graph, "LexicalFilingRetriever", Retriever)
    monkeypatch.setattr(graph, "expand_parents", lambda *args, **kwargs: [])
    graph._entity_guarantee("Explain Virtu", {"filing_scope": selected().state()}, [320193], [OLD], [], 1)
    assert calls == [[OLD]]


def test_auditor_helper_never_retries_against_all_filings(monkeypatch):
    calls = []
    class Retriever:
        def __init__(self, **options):
            calls.append(options["accessions"])
        def invoke(self, question):
            return []
    monkeypatch.setattr(graph, "LexicalFilingRetriever", Retriever)
    graph._auditor_guarantee({"filing_scope": selected().state(), "question_type": "analytical_review"}, [320193], [OLD], [], 1)
    assert calls == [[OLD]]


def test_mismatched_span_chunk_ids_cannot_open_evidence_outside_the_top_level_source():
    source = {**citation(), "evidence_span": {**citation()["evidence_span"], "chunk_ids": [999]}}
    assert scopes.guard_result({**answer(), "citations": [source]}, selected().state())["error_code"] == "filing_scope_violation"
