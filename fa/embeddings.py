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

from langchain_core.embeddings import Embeddings

from fa.config import settings


def get_embeddings(provider: str | None = None, model: str | None = None,
                   api_key: str | None = None) -> Embeddings:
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
            "max_retries": settings.model_max_retries,
        }
        if api_key:
            kwargs["api_key"] = api_key
        return OpenAIEmbeddings(**kwargs)

    if provider == "local":
        try:
            from langchain_huggingface import HuggingFaceEmbeddings
        except ImportError as error:
            raise ImportError(
                "Local embeddings need the optional heavyweight dependencies: "
                "pip install langchain-huggingface sentence-transformers"
            ) from error
        return HuggingFaceEmbeddings(model_name=model if "/" in model else "BAAI/bge-m3",
                                     encode_kwargs={"normalize_embeddings": True})

    raise ValueError(f"Unknown embedding provider: {provider!r} (use 'openai' or 'local')")
