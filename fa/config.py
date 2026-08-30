"""Central settings, loaded once from the environment.

Every tunable that the eval harness will sweep (chunk sizes, embedding model)
lives here so an experiment is a config change, never a code edit. Values come
from .env via python-dotenv; see .env.example for the full list.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    # The SEC requires a descriptive User-Agent with a contact email.
    sec_user_agent: str
    cache_dir: str

    # Postgres with pgvector: local container in dev, Supabase at deploy.
    database_url: str

    # LLM + embeddings (OpenAI is the project default; see PRD addendum v1.1).
    openai_api_key: str
    embed_provider: str          # "openai" | "local"
    embed_model: str
    embed_dim: int

    # Generation models (verified against GET /v1/models at build time).
    gen_model: str               # answers
    fast_model: str              # analyzer, rewriter, judge

    # Chunking knobs (eval axis: chunking). Tokens, not characters.
    child_chunk_tokens: int
    child_overlap_tokens: int
    parent_window_tokens: int

    # Retrieval knobs (eval axis: retrieval config).
    context_budget_tokens: int
    use_rerank: bool

    # Web background enrichment (UI default; eval paths always run without).
    web_enrich: bool

    # Sharing hardening: when true, answers and ingestion run only on a
    # user-provided key, never the operator's, so a shared URL cannot spend
    # the operator's OpenAI budget. Dashboards stay free (no LLM involved).
    require_user_key: bool


settings = Settings(
    sec_user_agent=os.environ.get(
        "SEC_USER_AGENT", "FilingsAnalyst class project hamata.mike@gmail.com"),
    cache_dir=os.environ.get("CACHE_DIR", ".cache/edgar"),
    database_url=os.environ.get("DATABASE_URL", ""),
    openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
    embed_provider=os.environ.get("EMBED_PROVIDER", "openai"),
    embed_model=os.environ.get("EMBED_MODEL", "text-embedding-3-small"),
    embed_dim=int(os.environ.get("EMBED_DIM", "1536")),
    gen_model=os.environ.get("GEN_MODEL", "gpt-5.4"),
    fast_model=os.environ.get("FAST_MODEL", "gpt-5.4-mini"),
    child_chunk_tokens=int(os.environ.get("CHILD_CHUNK_TOKENS", "350")),
    child_overlap_tokens=int(os.environ.get("CHILD_OVERLAP_TOKENS", "50")),
    parent_window_tokens=int(os.environ.get("PARENT_WINDOW_TOKENS", "1500")),
    context_budget_tokens=int(os.environ.get("CONTEXT_BUDGET_TOKENS", "6000")),
    use_rerank=os.environ.get("USE_RERANK", "0") == "1",
    web_enrich=os.environ.get("WEB_ENRICH", "1") == "1",
    require_user_key=os.environ.get("REQUIRE_USER_KEY", "0") == "1",
)
