"""Explicit, cumulative embedding budgets for one authorized ingestion run.

This budget covers embedding input only. It is neither an account-wide spend
meter nor authorization for generation, Tier 2 extraction, or another run.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Iterable

from fa.chunking import count_tokens

SUPPORTED_MODELS = {"text-embedding-3-small", "text-embedding-3-large"}


class IngestionBudgetError(RuntimeError):
    """Ingestion is blocked until an explicit embedding budget is supplied."""


class IngestionBudgetExceeded(IngestionBudgetError):
    """The next embedding dispatch would exceed the approved run allowance."""


def _positive_decimal(value, name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as error:
        raise IngestionBudgetError(f"{name} must be explicitly configured.") from error
    if not result.is_finite() or result <= 0:
        raise IngestionBudgetError(f"{name} must be a finite positive amount.")
    return result


@dataclass
class IngestionBudget:
    max_input_tokens: int
    max_usd: Decimal
    input_usd_per_million: Decimal
    model: str
    provider: str = "openai"
    reserved_input_tokens: int = field(default=0, init=False)
    reserved_usd: Decimal = field(default=Decimal("0"), init=False)
    dispatches: int = field(default=0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.max_input_tokens, bool) or not isinstance(self.max_input_tokens, int) or self.max_input_tokens <= 0:
            raise IngestionBudgetError("An explicit positive ingestion token limit is required.")
        self.max_usd = _positive_decimal(self.max_usd, "Ingestion USD limit")
        self.input_usd_per_million = _positive_decimal(self.input_usd_per_million, "Embedding price per million tokens")
        if self.provider != "openai" or self.model not in SUPPORTED_MODELS:
            raise IngestionBudgetError("The embedding model has no supported exact ingestion token counter.")

    def validate_identity(self, *, model: str, provider: str) -> None:
        if (model, provider) != (self.model, self.provider):
            raise IngestionBudgetError("The configured embedding model does not match the priced ingestion budget.")

    def reserve(self, texts: Iterable[str]) -> None:
        # Reserve before dispatch and retain the allowance after an uncertain
        # failure: a timeout does not establish that the provider did no work.
        token_count = sum(count_tokens(text) for text in texts)
        cost = Decimal(token_count) * self.input_usd_per_million / Decimal(1_000_000)
        with self._lock:
            if self.reserved_input_tokens + token_count > self.max_input_tokens:
                raise IngestionBudgetExceeded("Ingestion stopped before exceeding its embedding token limit.")
            if self.reserved_usd + cost > self.max_usd:
                raise IngestionBudgetExceeded("Ingestion stopped before exceeding its embedding USD limit.")
            self.reserved_input_tokens += token_count
            self.reserved_usd += cost
            self.dispatches += 1

    def summary(self) -> dict:
        with self._lock:
            return {"model": self.model, "provider": self.provider,
                    "max_input_tokens": self.max_input_tokens, "max_usd": str(self.max_usd),
                    "input_usd_per_million": str(self.input_usd_per_million),
                    "reserved_input_tokens": self.reserved_input_tokens,
                    "reserved_usd": str(self.reserved_usd), "dispatches": self.dispatches,
                    "scope": "embedding input only; reservations are not settled provider charges"}


def require_budget(budget: IngestionBudget | None, *, model: str, provider: str) -> IngestionBudget:
    if not isinstance(budget, IngestionBudget):
        raise IngestionBudgetError("Ingestion requires an explicit embedding token limit, USD limit, and model price.")
    budget.validate_identity(model=model, provider=provider)
    return budget


def validate_dispatch_provider(embedder, budget: IngestionBudget) -> None:
    # Low-level callers may pass an embedder directly instead of using the
    # ingestion factory. Fail closed if its model/retry policy is unknown.
    provider = getattr(embedder, "delegate", embedder)
    if getattr(provider, "model", None) != budget.model:
        raise IngestionBudgetError("The embedding provider does not identify the model priced by this budget.")
    if getattr(provider, "max_retries", None) != 0:
        raise IngestionBudgetError("Ingestion requires provider SDK retries to be disabled.")


def configured_budget(configuration) -> IngestionBudget:
    budget = IngestionBudget(
        max_input_tokens=configuration.ingest_max_input_tokens,
        max_usd=configuration.ingest_max_usd,
        input_usd_per_million=configuration.ingest_embedding_usd_per_million,
        model=configuration.ingest_embedding_model,
        provider=configuration.embed_provider,
    )
    return require_budget(budget, model=configuration.embed_model, provider=configuration.embed_provider)


def configuration_reason(configuration) -> str | None:
    try:
        configured_budget(configuration)
    except IngestionBudgetError:
        return "Ingestion is unavailable until the operator configures an embedding token limit, spending limit, and price for the selected model."
    return None


def add_budget_arguments(parser) -> None:
    parser.add_argument("--max-embedding-tokens", type=int)
    parser.add_argument("--max-embedding-usd")
    parser.add_argument("--embedding-usd-per-million")
    parser.add_argument("--embedding-model", help="Exact model whose input price was approved")


def argument_budget(arguments, configuration) -> IngestionBudget:
    # Explicit command arguments are a complete alternative to operator
    # configuration; do not silently mix a new limit with a stale model price.
    values = (arguments.max_embedding_tokens, arguments.max_embedding_usd,
              arguments.embedding_usd_per_million, arguments.embedding_model)
    if all(value is None for value in values):
        return configured_budget(configuration)
    if any(value is None for value in values):
        raise IngestionBudgetError("Supply all four embedding budget arguments, including the priced model.")
    return require_budget(IngestionBudget(*values, provider=configuration.embed_provider),
                          model=configuration.embed_model, provider=configuration.embed_provider)
