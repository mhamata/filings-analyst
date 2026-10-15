"""Central settings, loaded once from the environment.

Every tunable that the eval harness will sweep (chunk sizes, embedding model)
lives here so an experiment is a config change, never a code edit. Values come
from .env via python-dotenv; see .env.example for the full list.
"""
from __future__ import annotations

import os
import re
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
    # Structured drafting: the generator returns sentences with citations and
    # verbatim quotes as JSON, which the graph renders to prose. Falls back to
    # plain prose parsing when the model returns anything else.
    structured_generation: bool

    # Web background enrichment is an explicit opt-in. Eval paths stay off.
    web_enrich: bool
    # Which web-source tiers the background card may cite by default:
    # "official", "press" (official + press), or "all" (adds community and
    # the open web). The sidebar lets a user narrow it per session.
    web_source_tiers: str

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
    question_max_chars: int
    model_request_timeout_seconds: float
    model_max_retries: int
    model_max_output_tokens: int
    tier2_max_output_tokens: int
    enrich_max_output_tokens: int
    enrich_timeout_seconds: float
    enrich_cache_ttl_seconds: float
    watcher_active_days: int
    public_ingest_filing_limit: int
    answer_max_input_tokens: int
    answer_max_model_calls: int

    # Response reuse is opt-in per request. The cache only accepts standalone,
    # public SEC-grounded answers and is invalidated by corpus/config changes.
    response_cache_enabled: bool
    response_cache_ttl_seconds: int
    response_cache_max_entries: int
    response_cache_cleanup_batch_size: int

    # Optional operator-budget guard. A zero limit disables it. When enabled,
    # all five token prices must be configured so reservations cover chat and
    # embedding traffic with an operator-controlled conversion rather than a
    # guessed price.
    operator_daily_spend_limit_usd: float
    gen_input_cost_per_million_tokens: float
    gen_output_cost_per_million_tokens: float
    fast_input_cost_per_million_tokens: float
    fast_output_cost_per_million_tokens: float
    embed_input_cost_per_million_tokens: float
    # Cached input tokens are billed at a fraction of the input price; zero
    # means "price them as ordinary input", never a guess.
    gen_cached_input_cost_per_million_tokens: float
    fast_cached_input_cost_per_million_tokens: float
    # The built-in web search tool bills per call on top of the tokens.
    web_search_cost_per_call_usd: float
    # The web background card's model and search depth; the card is optional
    # context, so it may run on the fast model.
    enrich_model: str
    enrich_search_context_size: str
    ingest_max_attempts: int
    ingest_retry_base_seconds: int
    ingest_max_input_tokens: int = 0
    ingest_max_usd: float = 0
    ingest_embedding_usd_per_million: float = 0
    ingest_embedding_model: str = ""
    tier2_budget_model: str = ""
    tier2_budget_max_input_tokens: int = 0
    tier2_budget_max_calls: int = 0
    tier2_budget_max_usd: float = 0
    tier2_budget_input_usd_per_million: float = 0
    tier2_budget_output_usd_per_million: float = 0
    # Durable research work (Phase 7). A separate URL keeps user work off the
    # read-only corpus locally; empty means DATABASE_URL. The store is on in
    # demo unless WORK_STORE_ENABLED=0, and in live only when it is set to 1,
    # so this code can deploy before the production migration exists.
    work_database_url: str = ""
    work_store_enabled: bool | None = None
    work_record_max_chars: int = 4_000_000
    work_owner_max_records: int = 20_000
    work_owner_max_chars: int = 200_000_000
    # Process-wide ceiling on new research accounts per hour (S3 review finding 1).
    work_owner_creations_per_hour: int = 300
    # Per client address; raised only for test servers that create many accounts from one address.
    work_owner_creations_per_address_per_hour: int = 5


def _optional_boolean(name: str) -> bool | None:
    return _boolean(name) if os.environ.get(name, "").strip() else None


settings = Settings(
    app_mode=_choice("APP_MODE", "auto", {"auto", "demo", "live"}),
    sec_user_agent=os.environ.get("SEC_USER_AGENT", "").strip(),
    cache_dir=os.environ.get("CACHE_DIR", ".cache/edgar"),
    sec_rate_per_second=float(os.environ.get("SEC_RATE_PER_SECOND", "8")),
    sec_burst_capacity=int(os.environ.get("SEC_BURST_CAPACITY", "8")),
    database_url=os.environ.get("DATABASE_URL", ""),
    openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
    embed_provider=_choice("EMBED_PROVIDER", "openai", {"local", "openai"}),
    embed_model=os.environ.get("EMBED_MODEL", "text-embedding-3-small").strip(),
    embed_dim=int(os.environ.get("EMBED_DIM", "1536")),
    gen_model=os.environ.get("GEN_MODEL", "gpt-5.4").strip(),
    fast_model=os.environ.get("FAST_MODEL", "gpt-5.4-mini").strip(),
    child_chunk_tokens=int(os.environ.get("CHILD_CHUNK_TOKENS", "350")),
    child_overlap_tokens=int(os.environ.get("CHILD_OVERLAP_TOKENS", "50")),
    parent_window_tokens=int(os.environ.get("PARENT_WINDOW_TOKENS", "1500")),
    context_budget_tokens=int(os.environ.get("CONTEXT_BUDGET_TOKENS", "6000")),
    use_rerank=_boolean("USE_RERANK"),
    structured_generation=_boolean("STRUCTURED_GENERATION", True),
    web_enrich=_boolean("WEB_ENRICH"),
    web_source_tiers=os.environ.get("WEB_SOURCE_TIERS", "all").strip().lower() or "all",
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
    question_max_chars=int(os.environ.get("QUESTION_MAX_CHARS", "2000")),
    model_request_timeout_seconds=float(
        os.environ.get("MODEL_REQUEST_TIMEOUT_SECONDS", "60")),
    model_max_retries=int(os.environ.get("MODEL_MAX_RETRIES", "2")),
    model_max_output_tokens=int(os.environ.get("MODEL_MAX_OUTPUT_TOKENS", "1800")),
    tier2_max_output_tokens=int(os.environ.get("TIER2_MAX_OUTPUT_TOKENS", "8000")),
    enrich_max_output_tokens=int(os.environ.get("ENRICH_MAX_OUTPUT_TOKENS", "8000")),
    enrich_timeout_seconds=float(os.environ.get("ENRICH_TIMEOUT_SECONDS", "120")),
    enrich_cache_ttl_seconds=float(os.environ.get("ENRICH_CACHE_TTL_SECONDS", "21600")),
    watcher_active_days=int(os.environ.get("WATCHER_ACTIVE_DAYS", "7")),
    public_ingest_filing_limit=int(os.environ.get("PUBLIC_INGEST_FILING_LIMIT", "0")),
    # A three-statement report sends about 16k to 28k prompt tokens per
    # generation and may draft, fall back to prose, and repair once; the
    # budget still stops a runaway loop.
    answer_max_input_tokens=int(os.environ.get("ANSWER_MAX_INPUT_TOKENS", "250000")),
    answer_max_model_calls=int(os.environ.get("ANSWER_MAX_MODEL_CALLS", "16")),
    response_cache_enabled=_boolean("RESPONSE_CACHE_ENABLED", True),
    response_cache_ttl_seconds=int(
        os.environ.get("RESPONSE_CACHE_TTL_SECONDS", "3600")),
    response_cache_max_entries=int(
        os.environ.get("RESPONSE_CACHE_MAX_ENTRIES", "1000")),
    response_cache_cleanup_batch_size=int(
        os.environ.get("RESPONSE_CACHE_CLEANUP_BATCH_SIZE", "100")),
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
    embed_input_cost_per_million_tokens=float(
        os.environ.get("EMBED_INPUT_COST_PER_MILLION_TOKENS", "0")),
    gen_cached_input_cost_per_million_tokens=float(
        os.environ.get("GEN_CACHED_INPUT_COST_PER_MILLION_TOKENS", "0")),
    fast_cached_input_cost_per_million_tokens=float(
        os.environ.get("FAST_CACHED_INPUT_COST_PER_MILLION_TOKENS", "0")),
    web_search_cost_per_call_usd=float(os.environ.get("WEB_SEARCH_COST_PER_CALL_USD", "0")),
    enrich_model=(os.environ.get("ENRICH_MODEL") or os.environ.get("GEN_MODEL", "gpt-5.4")).strip(),
    enrich_search_context_size=os.environ.get("ENRICH_SEARCH_CONTEXT_SIZE", "medium").strip().lower(),
    ingest_max_attempts=int(os.environ.get("INGEST_MAX_ATTEMPTS", "3")),
    ingest_retry_base_seconds=int(
        os.environ.get("INGEST_RETRY_BASE_SECONDS", "60")),
    ingest_max_input_tokens=int(os.environ.get("INGEST_MAX_INPUT_TOKENS", "0")),
    ingest_max_usd=float(os.environ.get("INGEST_MAX_USD", "0")),
    ingest_embedding_usd_per_million=float(os.environ.get("INGEST_EMBEDDING_USD_PER_MILLION", "0")),
    ingest_embedding_model=os.environ.get("INGEST_EMBEDDING_MODEL", "").strip(),
    tier2_budget_model=os.environ.get("TIER2_BUDGET_MODEL", "").strip(),
    tier2_budget_max_input_tokens=int(os.environ.get("TIER2_BUDGET_MAX_INPUT_TOKENS", "0")),
    tier2_budget_max_calls=int(os.environ.get("TIER2_BUDGET_MAX_CALLS", "0")),
    tier2_budget_max_usd=float(os.environ.get("TIER2_BUDGET_MAX_USD", "0")),
    tier2_budget_input_usd_per_million=float(os.environ.get("TIER2_BUDGET_INPUT_USD_PER_MILLION", "0")),
    tier2_budget_output_usd_per_million=float(os.environ.get("TIER2_BUDGET_OUTPUT_USD_PER_MILLION", "0")),
    work_database_url=os.environ.get("WORK_DATABASE_URL", "").strip(),
    work_store_enabled=_optional_boolean("WORK_STORE_ENABLED"),
    work_record_max_chars=int(os.environ.get("WORK_RECORD_MAX_CHARS", "4000000")),
    work_owner_max_records=int(os.environ.get("WORK_OWNER_MAX_RECORDS", "20000")),
    work_owner_max_chars=int(os.environ.get("WORK_OWNER_MAX_CHARS", "200000000")),
    work_owner_creations_per_hour=int(os.environ.get("WORK_OWNER_CREATIONS_PER_HOUR", "300")),
    work_owner_creations_per_address_per_hour=int(
        os.environ.get("WORK_OWNER_CREATIONS_PER_ADDRESS_PER_HOUR", "5")),
)


_CONTACT_EMAIL_RE = re.compile(r"\b[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+\b")


def validate_settings(value: Settings) -> None:
    """Reject unsafe or internally inconsistent startup configuration."""
    errors: list[str] = []

    def positive(name: str, number: int | float) -> None:
        if number <= 0:
            errors.append(f"{name} must be greater than zero")

    positive("SEC_RATE_PER_SECOND", value.sec_rate_per_second)
    positive("SEC_BURST_CAPACITY", value.sec_burst_capacity)
    if value.sec_rate_per_second > 10 or value.sec_burst_capacity > 10:
        errors.append("SEC rate and burst settings must not exceed 10 requests")

    sec_access_enabled = (
        value.app_mode == "live"
        or value.watcher_enabled
        or value.allow_public_ingest
    )
    if sec_access_enabled and (
        not _CONTACT_EMAIL_RE.search(value.sec_user_agent)
        or "@example." in value.sec_user_agent.casefold()
    ):
        errors.append(
            "SEC_USER_AGENT must identify the application and include a real "
            "monitored contact email when SEC access is enabled"
        )
    if value.app_mode == "live" and not value.database_url.strip():
        errors.append("DATABASE_URL is required when APP_MODE=live")

    if not value.embed_model:
        errors.append("EMBED_MODEL must not be blank")
    if value.embed_dim != 1536:
        errors.append(
            "EMBED_DIM must be 1536 for the checked-in vector schema; changing "
            "it requires a migration and full re-embedding. Narrower local "
            "embeddings are zero-padded by the provider adapter"
        )
    if not value.gen_model or not value.fast_model:
        errors.append("GEN_MODEL and FAST_MODEL must not be blank")

    positive("CHILD_CHUNK_TOKENS", value.child_chunk_tokens)
    if not 0 <= value.child_overlap_tokens < value.child_chunk_tokens:
        errors.append(
            "CHILD_OVERLAP_TOKENS must be non-negative and smaller than "
            "CHILD_CHUNK_TOKENS"
        )
    if value.parent_window_tokens < value.child_chunk_tokens:
        errors.append("PARENT_WINDOW_TOKENS must be at least CHILD_CHUNK_TOKENS")
    if value.context_budget_tokens < value.child_chunk_tokens:
        errors.append("CONTEXT_BUDGET_TOKENS must be at least CHILD_CHUNK_TOKENS")

    positive("SESSION_QUESTION_LIMIT", value.session_question_limit)
    positive("ANSWER_MAX_CONCURRENCY", value.answer_max_concurrency)
    if value.answer_queue_timeout_seconds < 0:
        errors.append("ANSWER_QUEUE_TIMEOUT_SECONDS must not be negative")
    positive("CHECKPOINT_POOL_SIZE", value.checkpoint_pool_size)
    positive(
        "CHECKPOINT_POOL_TIMEOUT_SECONDS", value.checkpoint_pool_timeout_seconds
    )
    positive("QUESTION_MAX_CHARS", value.question_max_chars)
    positive(
        "MODEL_REQUEST_TIMEOUT_SECONDS", value.model_request_timeout_seconds
    )
    if value.model_max_retries < 0:
        errors.append("MODEL_MAX_RETRIES must not be negative")
    positive("MODEL_MAX_OUTPUT_TOKENS", value.model_max_output_tokens)
    positive("TIER2_MAX_OUTPUT_TOKENS", value.tier2_max_output_tokens)
    positive("ENRICH_MAX_OUTPUT_TOKENS", value.enrich_max_output_tokens)
    if value.web_source_tiers not in {"official", "press", "all"}:
        raise ValueError("WEB_SOURCE_TIERS must be one of: official, press, all")
    positive("ENRICH_TIMEOUT_SECONDS", value.enrich_timeout_seconds)
    positive("ENRICH_CACHE_TTL_SECONDS", value.enrich_cache_ttl_seconds)
    positive("WATCHER_ACTIVE_DAYS", value.watcher_active_days)
    if value.public_ingest_filing_limit < 0:
        raise ValueError(
            "PUBLIC_INGEST_FILING_LIMIT must be zero (complete ingestion) "
            "or a positive per-click filing cap")
    positive("ANSWER_MAX_INPUT_TOKENS", value.answer_max_input_tokens)
    positive("ANSWER_MAX_MODEL_CALLS", value.answer_max_model_calls)
    positive("RESPONSE_CACHE_TTL_SECONDS", value.response_cache_ttl_seconds)
    positive("RESPONSE_CACHE_MAX_ENTRIES", value.response_cache_max_entries)
    positive(
        "RESPONSE_CACHE_CLEANUP_BATCH_SIZE",
        value.response_cache_cleanup_batch_size,
    )
    if value.response_cache_cleanup_batch_size > value.response_cache_max_entries:
        errors.append(
            "RESPONSE_CACHE_CLEANUP_BATCH_SIZE must not exceed "
            "RESPONSE_CACHE_MAX_ENTRIES"
        )

    prices = (
        value.gen_input_cost_per_million_tokens,
        value.gen_output_cost_per_million_tokens,
        value.fast_input_cost_per_million_tokens,
        value.fast_output_cost_per_million_tokens,
        value.embed_input_cost_per_million_tokens,
    )
    if value.operator_daily_spend_limit_usd < 0 or any(price < 0 for price in prices):
        errors.append("operator spend and token-price settings must not be negative")
    if value.operator_daily_spend_limit_usd > 0 and any(price <= 0 for price in prices):
        errors.append(
            "all five token prices are required when the operator spend limit is enabled"
        )

    positive("WORK_RECORD_MAX_CHARS", value.work_record_max_chars)
    positive("WORK_OWNER_MAX_RECORDS", value.work_owner_max_records)
    positive("WORK_OWNER_MAX_CHARS", value.work_owner_max_chars)
    positive("WORK_OWNER_CREATIONS_PER_HOUR", value.work_owner_creations_per_hour)
    positive("WORK_OWNER_CREATIONS_PER_ADDRESS_PER_HOUR", value.work_owner_creations_per_address_per_hour)
    if value.work_record_max_chars > value.work_owner_max_chars:
        errors.append("WORK_RECORD_MAX_CHARS must not exceed WORK_OWNER_MAX_CHARS")

    positive("INGEST_MAX_ATTEMPTS", value.ingest_max_attempts)
    positive("INGEST_RETRY_BASE_SECONDS", value.ingest_retry_base_seconds)

    if errors:
        raise ValueError("Invalid configuration: " + "; ".join(errors))


validate_settings(settings)
