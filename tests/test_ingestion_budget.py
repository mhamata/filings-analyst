"""Budgets block dispatch before spending, including across a shared batch."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from types import SimpleNamespace

import pytest

from fa import ingest
from fa.ingestion_budget import IngestionBudget, IngestionBudgetError, IngestionBudgetExceeded, require_budget, validate_dispatch_provider
from tests.ingestion_helpers import fake_budget


@pytest.mark.parametrize("price", [None, "", "0", "-1", "nan", "Infinity"])
def test_missing_or_nonfinite_prices_never_authorize_embedding(price):
    with pytest.raises(IngestionBudgetError):
        IngestionBudget(100, "1", price, "text-embedding-3-small")


def test_unknown_models_fail_closed_instead_of_guessing_their_tokenizer():
    with pytest.raises(IngestionBudgetError, match="token counter"):
        IngestionBudget(100, "1", "1", "unknown-model")


def test_a_price_for_another_model_cannot_be_reused():
    with pytest.raises(IngestionBudgetError, match="does not match"):
        require_budget(fake_budget(), model="text-embedding-3-large", provider="openai")


def test_token_limit_blocks_the_next_dispatch_without_consuming_the_rejected_allowance():
    budget = IngestionBudget(1, "1", "1", "text-embedding-3-small")
    budget.reserve(["hello"])

    with pytest.raises(IngestionBudgetExceeded, match="token limit"):
        budget.reserve(["world"])

    assert (budget.reserved_input_tokens, budget.dispatches) == (1, 1)


def test_usd_limit_uses_exact_decimal_arithmetic_and_allows_the_boundary():
    budget = IngestionBudget(100, "0.000001", "1", "text-embedding-3-small")
    budget.reserve(["hello"])

    with pytest.raises(IngestionBudgetExceeded, match="USD limit"):
        budget.reserve(["world"])

    assert budget.reserved_usd == Decimal("0.000001")


def test_shared_budget_serializes_concurrent_reservations():
    budget = IngestionBudget(1, "1", "1", "text-embedding-3-small")

    def reserve(_index):
        try:
            budget.reserve(["hello"])
            return True
        except IngestionBudgetExceeded:
            return False

    with ThreadPoolExecutor(max_workers=4) as executor:
        outcomes = list(executor.map(reserve, range(4)))

    assert outcomes.count(True) == 1


def test_direct_ingestion_without_a_budget_stops_before_external_or_database_access(monkeypatch):
    monkeypatch.setattr(ingest, "EdgarClient", lambda: pytest.fail("SEC access is forbidden"))
    monkeypatch.setattr(ingest, "connect", lambda: pytest.fail("database access is forbidden"))
    monkeypatch.setattr(ingest, "get_embeddings", lambda **_kwargs: pytest.fail("provider construction is forbidden"))

    with pytest.raises(IngestionBudgetError, match="explicit"):
        ingest.ingest_ticker("ACME")


def test_low_level_dispatch_refuses_hidden_sdk_retries():
    with pytest.raises(IngestionBudgetError, match="retries"):
        validate_dispatch_provider(SimpleNamespace(model="text-embedding-3-small", max_retries=2), fake_budget())


def test_low_level_dispatch_refuses_an_unknown_provider_model():
    with pytest.raises(IngestionBudgetError, match="identify"):
        validate_dispatch_provider(SimpleNamespace(max_retries=0), fake_budget())
