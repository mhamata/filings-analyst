"""Embedding providers behind LangChain's Embeddings interface.

The interface is the point: retrieval, ingestion, and the eval harness only
ever see `Embeddings`, so swapping text-embedding-3-small for -large or for a
local bge-m3 is one config value, and the embedding-model eval axis (PRD
addendum Section 8) is a sweep over this factory.

Two facts to internalize before sweeping (PRD Section 7.6): the vector
dimension is baked into the database index, so changing models means
re-embedding everything the index holds; and embedding is a one-time ingestion
cost, not a per-query cost, so a better model is usually worth it.
"""
from __future__ import annotations

import math
import threading
from collections.abc import Sequence

from langchain_core.embeddings import Embeddings

from fa.config import settings
from fa.model_budget import consume_provider_request, provider_max_retries


class BudgetedEmbeddings(Embeddings):
    """Charge each remote embedding batch to the current answer envelope."""

    def __init__(self, delegate: Embeddings) -> None:
        self.delegate = delegate

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        consume_provider_request(texts)
        return self.delegate.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        consume_provider_request([text])
        return self.delegate.embed_query(text)


class DimensionConformingEmbeddings(Embeddings):
    """Pad a stable local embedding width to the fixed pgvector schema.

    Appending zeros preserves dot products, Euclidean distance, and cosine
    similarity between vectors emitted by the same local model. It therefore
    adapts a narrower model without inventing signal or truncating dimensions.
    """

    def __init__(self, delegate: Embeddings, *, target_dimension: int) -> None:
        if target_dimension < 1:
            raise ValueError("target_dimension must be positive")
        self.delegate = delegate
        self.target_dimension = target_dimension
        self._source_dimension: int | None = None
        self._dimension_lock = threading.Lock()

    def _conform(self, vector: Sequence[float]) -> list[float]:
        try:
            source_dimension = len(vector)
        except TypeError as error:
            raise ValueError(
                "embedding provider returned a non-vector value"
            ) from error
        if not 1 <= source_dimension <= self.target_dimension:
            raise ValueError(
                f"local embedding dimension {source_dimension} cannot conform to "
                f"the {self.target_dimension}-dimension schema"
            )
        with self._dimension_lock:
            if self._source_dimension is None:
                self._source_dimension = source_dimension
            elif self._source_dimension != source_dimension:
                raise ValueError(
                    "local embedding provider changed dimensions within one runtime"
                )
        try:
            conformed = [float(value) for value in vector]
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("local embedding contains a non-numeric value") from error
        if not all(math.isfinite(value) for value in conformed):
            raise ValueError("local embedding contains a non-finite value")
        conformed.extend([0.0] * (self.target_dimension - source_dimension))
        return conformed

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors = self.delegate.embed_documents(texts)
        if len(vectors) != len(texts):
            raise ValueError(
                "local embedding provider returned a different number of "
                "vectors than texts"
            )
        return [self._conform(vector) for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        return self._conform(self.delegate.embed_query(text))


def get_embeddings(provider: str | None = None, model: str | None = None,
                   api_key: str | None = None, *, max_retries: int | None = None) -> Embeddings:
    """api_key optionally carries a session-scoped BYOK key; when None the
    operator key from the environment applies. Never persisted either way."""
    provider = provider or settings.embed_provider
    model = model or settings.embed_model

    if provider == "openai":
        from langchain_openai import OpenAIEmbeddings
        # text-embedding-3-* support native dimension reduction; pinning it here
        # keeps the vector width in lockstep with the database schema.
        kwargs = {
            "model": model,
            "dimensions": settings.embed_dim,
            "timeout": settings.model_request_timeout_seconds,
            "max_retries": (provider_max_retries(settings.model_max_retries)
                            if max_retries is None else max_retries),
        }
        if api_key:
            kwargs["api_key"] = api_key
        return BudgetedEmbeddings(OpenAIEmbeddings(**kwargs))

    if provider == "local":
        try:
            from langchain_huggingface import HuggingFaceEmbeddings
        except ImportError as error:
            raise ImportError(
                "Local embeddings need the optional heavyweight dependencies: "
                "pip install langchain-huggingface sentence-transformers"
            ) from error
        local = HuggingFaceEmbeddings(
            model_name=model if "/" in model else "BAAI/bge-m3",
            encode_kwargs={"normalize_embeddings": True},
        )
        return DimensionConformingEmbeddings(
            local, target_dimension=settings.embed_dim
        )

    raise ValueError(f"Unknown embedding provider: {provider!r} (use 'openai' or 'local')")
