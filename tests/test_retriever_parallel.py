from __future__ import annotations

import threading
from typing import Any

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from fa.retrievers import RrfFusionRetriever


class _BarrierRetriever(BaseRetriever):
    model_config = {"arbitrary_types_allowed": True}

    barrier: Any
    documents: list[Document]

    def _get_relevant_documents(self, query: str, *, run_manager):
        self.barrier.wait(timeout=1)
        return self.documents


def _document(chunk_id: int) -> Document:
    return Document(
        page_content=f"chunk {chunk_id}",
        metadata={"chunk_id": chunk_id, "header": f"Chunk {chunk_id}"},
    )


def test_rrf_runs_independent_retrievers_concurrently_and_keeps_order() -> None:
    barrier = threading.Barrier(2)
    dense = _BarrierRetriever(
        barrier=barrier, documents=[_document(1), _document(2)],
    )
    lexical = _BarrierRetriever(
        barrier=barrier, documents=[_document(2), _document(3)],
    )
    retriever = RrfFusionRetriever(
        retrievers=[dense, lexical], rrf_k=60, top_n=3,
    )

    result = retriever.invoke("revenue")

    assert [document.metadata["chunk_id"] for document in result] == [2, 1, 3]
