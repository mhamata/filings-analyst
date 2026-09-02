import pytest

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from fa import graph, retrievers


class _RowsConnection:
    def __init__(self, rows):
        self.rows = rows
        self.query = ""
        self.params = []

    def execute(self, query, params=None):
        self.query = query
        self.params = params or []
        return self

    def fetchall(self):
        return self.rows

    def close(self):
        return None


class _RegisteredLatestConnection(_RowsConnection):
    """Simulate SQL choosing an older row only when status is pre-filtered."""

    def __init__(self, newest_status):
        super().__init__([])
        self.newest_status = newest_status

    def execute(self, query, params=None):
        self.query = query
        self.params = params or []
        if "f.status = 'ingested'" in query:
            self.rows = [("older-ingested",)]
        else:
            self.rows = [("newest-registered", self.newest_status)]
        return self


def test_latest_is_resolved_to_accessions_before_retrieval(monkeypatch):
    connection = _RowsConnection([
        ("0000320193-26-000001",), ("0000320193-26-000002",)])
    monkeypatch.setattr(graph.db, "connect", lambda: connection)

    accessions = graph._resolve_filing_accessions({
        "ciks": [320193], "forms": ["10-Q", "8-K"], "latest": True,
        "route": "recent", "fiscal_year": None,
    })

    assert accessions == ["0000320193-26-000001", "0000320193-26-000002"]


def test_latest_without_a_form_resolves_one_filing_per_company(monkeypatch):
    connection = _RowsConnection([("0000320193-26-000001",)])
    monkeypatch.setattr(graph.db, "connect", lambda: connection)

    graph._resolve_filing_accessions({
        "ciks": [320193], "forms": [], "latest": True,
        "route": "recent", "fiscal_year": None,
    })

    assert "partition by f.cik\n" in connection.query


@pytest.mark.parametrize("status", ["skipped", "pending", "failed"])
def test_latest_ranks_registered_filings_before_checking_ingestion_status(
    monkeypatch,
    status,
):
    connection = _RegisteredLatestConnection(status)
    monkeypatch.setattr(graph.db, "connect", lambda: connection)

    resolution = graph._resolve_filing_accessions({
        "ciks": [1318605], "forms": ["8-K"], "latest": True,
        "route": "narrative", "fiscal_year": None,
    })

    assert (
        list(resolution),
        resolution.unavailable_status,
        "f.status = 'ingested'" in connection.query,
    ) == (
        [],
        {"accession": "newest-registered", "status": status},
        False,
    )


def test_non_latest_resolution_still_limits_results_to_ingested_filings(
    monkeypatch,
):
    connection = _RowsConnection([("older-ingested",)])
    monkeypatch.setattr(graph.db, "connect", lambda: connection)

    resolution = graph._resolve_filing_accessions({
        "ciks": [1318605], "forms": ["8-K"], "latest": False,
        "route": "narrative", "fiscal_year": 2025,
    })

    assert (
        resolution,
        "f.status = 'ingested'" in connection.query,
    ) == (["older-ingested"], True)


class _EmptyRetriever:
    def invoke(self, query):
        return []


def test_retrieve_pushes_resolved_accessions_into_hybrid_filters(monkeypatch):
    received = []
    monkeypatch.setattr(
        graph, "_resolve_filing_accessions", lambda analysis: ["exact-accession"])
    monkeypatch.setattr(graph, "get_embeddings", lambda api_key=None: object())
    monkeypatch.setattr(
        graph, "build_hybrid_retriever",
        lambda embeddings, **kwargs: received.append(kwargs) or _EmptyRetriever())
    monkeypatch.setattr(graph, "expand_parents", lambda documents, budget_tokens: [])
    monkeypatch.setattr(graph, "_business_background", lambda *args, **kwargs: None)

    result = graph.retrieve({
        "analysis": {"ciks": [320193], "forms": ["10-Q"], "latest": True,
                     "route": "narrative", "search_queries": [],
                     "target_sections": [], "enumerate": False},
        "standalone_question": "latest filing changes",
    })

    assert (received[0]["accessions"], result["selected_accessions"]) == (
        ["exact-accession"], ["exact-accession"])


class _UnavailableLatestResolution(list):
    unavailable_status = {
        "accession": "newest-registered",
        "status": "skipped",
    }


def test_retrieve_stops_when_a_requested_scope_has_no_accessions(monkeypatch):
    monkeypatch.setattr(
        graph, "_resolve_filing_accessions", lambda analysis: []
    )
    monkeypatch.setattr(
        graph,
        "get_embeddings",
        lambda api_key=None: pytest.fail("retrieval must stay in query scope"),
    )

    result = graph.retrieve({
        "analysis": {
            "ciks": [1318605], "tickers": ["TSLA"], "forms": ["8-K"],
            "latest": True, "route": "narrative", "search_queries": [],
            "target_sections": [], "enumerate": False,
        },
        "standalone_question": "What did Tesla disclose in its latest 8-K?",
    })

    assert result == {
        "blocks": [],
        "selected_accessions": [],
        "latest_filing_status": None,
    }


def test_retrieve_stops_when_the_newest_registered_filing_is_not_ingested(
    monkeypatch,
):
    monkeypatch.setattr(
        graph,
        "_resolve_filing_accessions",
        lambda analysis: _UnavailableLatestResolution(),
    )
    monkeypatch.setattr(
        graph,
        "get_embeddings",
        lambda api_key=None: pytest.fail("retrieval must not fall back"),
    )
    state = {
        "analysis": {
            "ciks": [1318605], "tickers": ["TSLA"], "forms": ["8-K"],
            "latest": True, "route": "narrative", "search_queries": [],
            "target_sections": [], "enumerate": False,
        },
        "standalone_question": (
            "what did elon musk say about tsla deliveries for cyber truck in "
            "thelast earnings"
        ),
        "facts_payload": None,
        "retries": 0,
    }

    retrieved = graph.retrieve(state)
    generated = graph.generate(state | retrieved)
    result = graph.verify(state | retrieved | generated)

    assert (
        retrieved["selected_accessions"],
        result["evidence_unavailable"],
        "newest-registered" in result["answer"],
        "skipped" in result["answer"],
        "older-ingested" not in result["answer"],
    ) == ([], True, True, True, True)


@pytest.mark.parametrize("question", [
    "What did Tesla disclose in its latest 8-K?",
    "what Elon Musk said about Cybertruck deliveries in the latest earnings",
])
def test_no_ingested_latest_8k_returns_a_query_scoped_evidence_gap(question):
    state = {
        "analysis": {
            "tickers": ["TSLA"], "forms": ["8-K"], "latest": True,
            "route": "narrative",
        },
        "standalone_question": question,
        "selected_accessions": [],
        "facts_payload": None,
        "blocks": [],
        "retries": 0,
    }

    generated = graph.generate(state)
    result = graph.verify(state | generated)

    assert (
        result["evidence_unavailable"],
        "TSLA" in result["answer"],
        "latest 8-K" in result["answer"],
        "No requested company/form filing accession is indexed" in result["answer"],
    ) == (True, True, True, True)


def test_empty_top_k_for_a_selected_accession_does_not_deny_full_disclosure():
    state = {
        "analysis": {
            "tickers": ["TSLA"], "forms": ["10-Q"], "latest": True,
            "route": "narrative",
        },
        "standalone_question": "What does Tesla disclose about Cybertruck?",
        "selected_accessions": ["0001628280-26-049270"],
        "facts_payload": None,
        "blocks": [],
        "retries": 0,
    }

    generated = graph.generate(state)
    result = graph.verify(state | generated)

    assert (
        result["evidence_unavailable"],
        "retrieved excerpts" in result["answer"],
        "does not establish that the complete filing lacks" in result["answer"],
    ) == (True, True, True)


class _StaticRetriever(BaseRetriever):
    documents: list[Document]

    def _get_relevant_documents(self, query, *, run_manager):
        return self.documents


def test_optional_reranker_falls_back_without_optional_dependency(monkeypatch):
    documents = [Document(page_content="one", metadata={"chunk_id": 1}),
                 Document(page_content="two", metadata={"chunk_id": 2})]
    base = _StaticRetriever(documents=documents)
    wrapper = retrievers.OptionalRerankingRetriever(retriever=base, top_n=1)
    monkeypatch.setattr(retrievers, "_configured_reranker", lambda: None)

    selected = wrapper.invoke("query")

    assert [document.metadata["chunk_id"] for document in selected] == [1]


def test_an_explicit_period_end_settles_the_filing_before_year_labels(monkeypatch):
    connection = _RowsConnection([("0001045810-26-000075",), ("0001045810-26-000073",)])
    monkeypatch.setattr(graph.db, "connect", lambda: connection)

    resolution = graph._resolve_filing_accessions({
        "ciks": [1045810], "forms": ["10-Q", "8-K"], "latest": True, "route": "narrative",
        "fiscal_year": 2027, "fiscal_year_is_fiscal": False, "period_end": "2026-07-26",
    })

    assert list(resolution) == ["0001045810-26-000075", "0001045810-26-000073"]
    assert "f.report_date between" in connection.query and "extract(year" not in connection.query


def test_period_end_with_no_matching_filing_falls_back_to_date_language(monkeypatch):
    class _Empty(_RowsConnection):
        def execute(self, query, params=None):
            self.query = query
            self.rows = [] if "report_date between" in query else [("latest-ingested", "ingested")]
            return self
    connection = _Empty([])
    monkeypatch.setattr(graph.db, "connect", lambda: connection)

    resolution = graph._resolve_filing_accessions({
        "ciks": [1045810], "forms": ["10-Q"], "latest": True, "route": "narrative",
        "fiscal_year": None, "period_end": "2019-01-27",
    })

    assert list(resolution) == ["latest-ingested"]
