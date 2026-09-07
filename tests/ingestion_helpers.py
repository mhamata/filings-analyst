"""Explicit test-only embedding/generation allowances; never credentials."""
from dataclasses import replace

from fa.config import settings
from fa.ingestion_budget import IngestionBudget
from fa.tier2_budget import Tier2GenerationBudget


def fake_budget():
    return IngestionBudget(100_000, "1", "1", "text-embedding-3-small")


def fake_generation_budget(**overrides):
    values = dict(model="gpt-5.4-mini", max_input_tokens=100_000,
                  max_calls=10, max_output_tokens=8_000, max_usd="1",
                  input_usd_per_million="1", output_usd_per_million="2")
    return Tier2GenerationBudget(**(values | overrides))


def budget_settings(configuration=settings):
    return replace(configuration, embed_provider="openai", embed_model="text-embedding-3-small",
                   ingest_max_input_tokens=100_000, ingest_max_usd=1,
                   ingest_embedding_usd_per_million=1, ingest_embedding_model="text-embedding-3-small")
