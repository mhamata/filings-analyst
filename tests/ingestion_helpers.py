"""Explicit test-only embedding allowances; never provider credentials."""
from dataclasses import replace

from fa.config import settings
from fa.ingestion_budget import IngestionBudget


def fake_budget():
    return IngestionBudget(100_000, "1", "1", "text-embedding-3-small")


def budget_settings(configuration=settings):
    return replace(configuration, embed_provider="openai", embed_model="text-embedding-3-small",
                   ingest_max_input_tokens=100_000, ingest_max_usd=1,
                   ingest_embedding_usd_per_million=1, ingest_embedding_model="text-embedding-3-small")
