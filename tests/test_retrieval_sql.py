"""Retrieval SQL: thin lexical results widen to OR, filtered HNSW scans
iteratively when the server allows it, and oversized parent windows are
skipped rather than ending the expansion."""
from __future__ import annotations

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from fa import retrievers


def _row(chunk_id: int, score: float = 0.5) -> tuple:
    return (chunk_id, "0000320193-26-000020", 1, chunk_id, 0, 3, "PI-2",
            "Apple Inc. | 10-Q", f"chunk {chunk_id}", score)


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return list(self.rows)


class _FakeConnection:
    def __init__(self, and_rows, or_rows, dense_rows=(), fail_iterative=False):
        self.and_rows, self.or_rows, self.dense_rows = and_rows, or_rows, dense_rows
        self.fail_iterative = fail_iterative
        self.statements: list[str] = []

    def execute(self, sql, params=None):
        self.statements.append(" ".join(sql.split()))
        if "hnsw.iterative_scan" in sql and self.fail_iterative:
            raise RuntimeError('unrecognized configuration parameter "hnsw.iterative_scan"')
        if "plainto_tsquery" in sql:
            return _Result(self.or_rows)
        if "websearch_to_tsquery" in sql:
            return _Result(self.and_rows)
        if "embedding <=>" in sql:
            return _Result(self.dense_rows)
        return _Result([])

    def close(self):
        pass


class _Embeddings(Embeddings):
    def embed_query(self, text):
        return [0.0] * 1536

    def embed_documents(self, texts):
        return [[0.0] * 1536 for _ in texts]


def test_thin_and_results_are_topped_up_with_or_matches(monkeypatch):
    connection = _FakeConnection(and_rows=[_row(1), _row(2)],
                                 or_rows=[_row(2, 0.9), _row(3), _row(4)])
    monkeypatch.setattr(retrievers.db, "connect", lambda: connection)

    documents = retrievers.LexicalFilingRetriever(k=30).invoke(
        "How did Apple's Services business perform in the most recent quarter?")

    assert [document.metadata["chunk_id"] for document in documents] == [1, 2, 3, 4]
    assert any("plainto_tsquery" in statement for statement in connection.statements)


def test_a_full_and_result_never_runs_the_or_query(monkeypatch):
    connection = _FakeConnection(and_rows=[_row(index) for index in range(1, 8)],
                                 or_rows=[_row(99)])
    monkeypatch.setattr(retrievers.db, "connect", lambda: connection)

    documents = retrievers.LexicalFilingRetriever(k=30).invoke("Item 1A tariffs")

    assert len(documents) == 7
    assert not any("plainto_tsquery" in statement for statement in connection.statements)


def test_dense_search_enables_iterative_scan_inside_a_savepoint(monkeypatch):
    connection = _FakeConnection(and_rows=[], or_rows=[], dense_rows=[_row(5)])
    monkeypatch.setattr(retrievers.db, "connect", lambda: connection)
    monkeypatch.setattr(retrievers, "_ITERATIVE_SCAN_AVAILABLE", None)

    documents = retrievers.DenseFilingRetriever(embeddings=_Embeddings(), k=30).invoke("tariffs")

    assert [document.metadata["chunk_id"] for document in documents] == [5]
    joined = " ; ".join(connection.statements)
    assert "savepoint hnsw_scan" in joined
    assert "set local hnsw.iterative_scan = relaxed_order" in joined
    assert "release savepoint hnsw_scan" in joined
    assert retrievers._ITERATIVE_SCAN_AVAILABLE is True


def test_an_older_pgvector_degrades_gracefully_and_is_remembered(monkeypatch):
    connection = _FakeConnection(and_rows=[], or_rows=[], dense_rows=[_row(5)],
                                 fail_iterative=True)
    monkeypatch.setattr(retrievers.db, "connect", lambda: connection)
    monkeypatch.setattr(retrievers, "_ITERATIVE_SCAN_AVAILABLE", None)
    retriever = retrievers.DenseFilingRetriever(embeddings=_Embeddings(), k=30)

    first = retriever.invoke("tariffs")
    attempts_after_first = sum("hnsw.iterative_scan" in s for s in connection.statements)
    second = retriever.invoke("tariffs")
    attempts_after_second = sum("hnsw.iterative_scan" in s for s in connection.statements)

    assert [d.metadata["chunk_id"] for d in first] == [5] == [d.metadata["chunk_id"] for d in second]
    assert "rollback to savepoint hnsw_scan" in " ; ".join(connection.statements)
    assert retrievers._ITERATIVE_SCAN_AVAILABLE is False
    assert attempts_after_second == attempts_after_first == 1


def test_parent_expansion_skips_an_oversized_window_and_keeps_going(monkeypatch):
    windows = {
        (1, 0, 3): [(1, "a " * 10, 3000, "Apple Inc. | 10-Q", "https://www.sec.gov/a.htm")],
        (1, 4, 4): [(4, "b " * 10, 4000, "Apple Inc. | 10-Q", "https://www.sec.gov/a.htm")],
        (1, 5, 5): [(5, "c " * 10, 1500, "Apple Inc. | 10-Q", "https://www.sec.gov/a.htm")],
    }

    class Connection:
        def execute(self, sql, params):
            return _Result(windows[tuple(params)])

        def close(self):
            pass

    monkeypatch.setattr(retrievers.db, "connect", lambda: Connection())
    documents = [
        Document(page_content="", metadata={"document_id": 1, "parent_start": start,
                                            "parent_end": end, "accession": "x"})
        for start, end in ((0, 3), (4, 4), (5, 5))
    ]

    blocks = retrievers.expand_parents(documents, budget_tokens=5000)

    assert [block.chunk_ids for block in blocks] == [[1], [5]]
