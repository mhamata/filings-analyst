"""Embedding providers must honor the fixed pgvector width without data loss."""
from __future__ import annotations

import sys
from types import ModuleType

import pytest

from fa import embeddings
from fa.embeddings import DimensionConformingEmbeddings


class _LocalEmbeddings:
    def __init__(self):
        self.document_vectors = [[1.0, 2.0], [3.0, 4.0]]
        self.query_vector = [5.0, 6.0]

    def embed_documents(self, _texts):
        return self.document_vectors

    def embed_query(self, _text):
        return self.query_vector


def test_local_embeddings_zero_pad_to_the_schema_dimension():
    adapter = DimensionConformingEmbeddings(
        _LocalEmbeddings(), target_dimension=4
    )

    documents = adapter.embed_documents(["one", "two"])
    query = adapter.embed_query("question")

    assert documents == [[1.0, 2.0, 0.0, 0.0], [3.0, 4.0, 0.0, 0.0]]
    assert query == [5.0, 6.0, 0.0, 0.0]


def test_local_embedding_adapter_rejects_a_dimension_change():
    provider = _LocalEmbeddings()
    adapter = DimensionConformingEmbeddings(provider, target_dimension=4)
    adapter.embed_query("first")
    provider.query_vector = [1.0, 2.0, 3.0]

    with pytest.raises(ValueError, match="changed dimensions"):
        adapter.embed_query("second")


def test_local_embedding_adapter_never_truncates_a_wider_vector():
    provider = _LocalEmbeddings()
    provider.query_vector = [1.0, 2.0, 3.0, 4.0, 5.0]
    adapter = DimensionConformingEmbeddings(provider, target_dimension=4)

    with pytest.raises(ValueError, match="cannot conform"):
        adapter.embed_query("question")


def test_local_embedding_factory_wraps_the_provider_to_match_pgvector(
    monkeypatch,
):
    fake_module = ModuleType("langchain_huggingface")

    class FakeHuggingFaceEmbeddings(_LocalEmbeddings):
        def __init__(self, **_kwargs):
            super().__init__()

    fake_module.HuggingFaceEmbeddings = FakeHuggingFaceEmbeddings
    monkeypatch.setitem(sys.modules, "langchain_huggingface", fake_module)

    provider = embeddings.get_embeddings(provider="local", model="BAAI/bge-m3")

    assert isinstance(provider, DimensionConformingEmbeddings)
    assert len(provider.embed_query("question")) == embeddings.settings.embed_dim


def test_ingestion_factory_disables_sdk_retries_before_any_call(monkeypatch):
    captured = {}
    import langchain_openai

    class FakeOpenAIEmbeddings:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(langchain_openai, "OpenAIEmbeddings", FakeOpenAIEmbeddings)
    embeddings.get_embeddings(provider="openai", model="text-embedding-3-small", max_retries=0)

    assert captured["max_retries"] == 0
