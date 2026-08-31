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
