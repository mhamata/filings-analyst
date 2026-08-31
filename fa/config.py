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


def _boolean(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be one of 1/0, true/false, yes/no, or on/off")


def _choice(name: str, default: str, allowed: set[str]) -> str:
    value = os.environ.get(name, default).strip().lower()
    if value not in allowed:
        choices = ", ".join(sorted(allowed))
        raise ValueError(f"{name} must be one of: {choices}")
    return value


@dataclass(frozen=True)
class Settings:
    # Runtime trust boundary. Demo is synthetic-only, live is backend-only, and
    # auto selects live only when its prerequisites are actually available.
    app_mode: str                 # "demo" | "live" | "auto"

    # The SEC requires a descriptive User-Agent with a contact email.
    sec_user_agent: str
    cache_dir: str
    sec_rate_per_second: float
    sec_burst_capacity: int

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

    # Web background enrichment is an explicit opt-in. Eval paths stay off.
    web_enrich: bool

    # Sharing hardening: when true, answers and ingestion run only on a
    # user-provided key, never the operator's, so a shared URL cannot spend
    # the operator's OpenAI budget. Dashboards stay free (no LLM involved).
    require_user_key: bool

    # Public ingestion and the watcher are operator capabilities. Both stay
    # disabled unless an operator intentionally enables them.
    allow_public_ingest: bool
    watcher_enabled: bool
    session_question_limit: int
    answer_max_concurrency: int
    answer_queue_timeout_seconds: float
    checkpoint_pool_size: int
    checkpoint_pool_timeout_seconds: float

    # Optional operator-budget guard. A zero limit disables it. When enabled,
    # all four token prices must be configured so recorded usage has an exact,
    # operator-controlled dollar conversion instead of a guessed price.
    operator_daily_spend_limit_usd: float
    gen_input_cost_per_million_tokens: float
    gen_output_cost_per_million_tokens: float
    fast_input_cost_per_million_tokens: float
    fast_output_cost_per_million_tokens: float
    ingest_max_attempts: int
    ingest_retry_base_seconds: int


settings = Settings(
    app_mode=_choice("APP_MODE", "auto", {"auto", "demo", "live"}),
    sec_user_agent=os.environ.get(
        "SEC_USER_AGENT", "FilingsAnalyst class project hamata.mike@gmail.com"),
    cache_dir=os.environ.get("CACHE_DIR", ".cache/edgar"),
    sec_rate_per_second=float(os.environ.get("SEC_RATE_PER_SECOND", "8")),
    sec_burst_capacity=int(os.environ.get("SEC_BURST_CAPACITY", "8")),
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
    use_rerank=_boolean("USE_RERANK"),
    web_enrich=_boolean("WEB_ENRICH"),
    require_user_key=_boolean("REQUIRE_USER_KEY"),
    allow_public_ingest=_boolean("ALLOW_PUBLIC_INGEST"),
    watcher_enabled=_boolean("WATCHER_ENABLED"),
    session_question_limit=int(os.environ.get("SESSION_QUESTION_LIMIT", "40")),
    answer_max_concurrency=int(os.environ.get("ANSWER_MAX_CONCURRENCY", "8")),
    answer_queue_timeout_seconds=float(
        os.environ.get("ANSWER_QUEUE_TIMEOUT_SECONDS", "0.25")),
    checkpoint_pool_size=int(os.environ.get("CHECKPOINT_POOL_SIZE", "8")),
    checkpoint_pool_timeout_seconds=float(
        os.environ.get("CHECKPOINT_POOL_TIMEOUT_SECONDS", "10")),
    operator_daily_spend_limit_usd=float(
        os.environ.get("OPERATOR_DAILY_SPEND_LIMIT_USD", "0")),
    gen_input_cost_per_million_tokens=float(
        os.environ.get("GEN_INPUT_COST_PER_MILLION_TOKENS", "0")),
    gen_output_cost_per_million_tokens=float(
        os.environ.get("GEN_OUTPUT_COST_PER_MILLION_TOKENS", "0")),
    fast_input_cost_per_million_tokens=float(
        os.environ.get("FAST_INPUT_COST_PER_MILLION_TOKENS", "0")),
    fast_output_cost_per_million_tokens=float(
        os.environ.get("FAST_OUTPUT_COST_PER_MILLION_TOKENS", "0")),
    ingest_max_attempts=int(os.environ.get("INGEST_MAX_ATTEMPTS", "3")),
    ingest_retry_base_seconds=int(
        os.environ.get("INGEST_RETRY_BASE_SECONDS", "60")),
)
