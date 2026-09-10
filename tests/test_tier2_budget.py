"""Generation allowance tests use no model, credentials, or database writes."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal

import pytest

from fa.config import settings
from fa.tier2_budget import (
    FRAMING_ALLOWANCE_TOKENS,
    Tier2BudgetError,
    Tier2BudgetExceeded,
    optional_configured_budget,
    require_tier2_budget,
)
from tests.ingestion_helpers import fake_generation_budget

MESSAGES = [{"role": "user", "content": "Revenue was $4 billion."}]
SCHEMA = {"type": "function", "function": {"name": "ExtractionBatch", "parameters": {"type": "object"}}}


@pytest.mark.parametrize("field,value", [
    ("max_usd", "nan"), ("max_usd", "0"),
    ("input_usd_per_million", None), ("input_usd_per_million", "0"),
    ("output_usd_per_million", "Infinity"), ("output_usd_per_million", "-1"),
    ("max_input_tokens", 0), ("max_calls", True), ("max_output_tokens", 0),
])
def test_missing_prices_and_nonpositive_limits_cannot_authorize_generation(field, value):
    with pytest.raises(Tier2BudgetError):
        fake_generation_budget(**{field: value})


def test_models_outside_the_supported_text_extraction_class_fail_closed():
    with pytest.raises(Tier2BudgetError, match="text-only OpenAI"):
        fake_generation_budget(model="unknown-model")


def test_a_different_extraction_model_cannot_reuse_the_priced_allowance():
    with pytest.raises(Tier2BudgetError, match="does not match"):
        require_tier2_budget(fake_generation_budget(), "gpt-5.4")


def test_an_unconfigured_generation_budget_stays_disabled():
    configuration = replace(settings, tier2_budget_model="", tier2_budget_max_input_tokens=0,
                            tier2_budget_max_calls=0, tier2_budget_max_usd=0,
                            tier2_budget_input_usd_per_million=0, tier2_budget_output_usd_per_million=0)
    assert optional_configured_budget(configuration) is None


def test_partial_configuration_does_not_guess_a_price_or_allowance():
    configuration = replace(settings, tier2_budget_model="gpt-5.4-mini", tier2_budget_max_input_tokens=0)
    with pytest.raises(Tier2BudgetError):
        optional_configured_budget(configuration)


def test_complete_configuration_enables_only_its_exact_priced_model():
    configuration = replace(settings, fast_model="gpt-5.4-mini", tier2_budget_model="gpt-5.4-mini",
                            tier2_budget_max_input_tokens=100_000, tier2_budget_max_calls=4,
                            tier2_budget_max_usd=1, tier2_budget_input_usd_per_million=1,
                            tier2_budget_output_usd_per_million=2, tier2_max_output_tokens=8_000)
    assert optional_configured_budget(configuration).max_output_tokens == 8_000
    with pytest.raises(Tier2BudgetError, match="does not match"):
        optional_configured_budget(replace(configuration, fast_model="gpt-5.4"))


def test_reservations_include_schema_bytes_utf8_content_and_framing_headroom():
    ordinary = fake_generation_budget()
    expanded = fake_generation_budget()
    ordinary.reserve(MESSAGES, SCHEMA)
    expanded.reserve([{"role": "user", "content": MESSAGES[0]["content"] + "界"}],
                     {"type": "function", "function": SCHEMA["function"] | {"description": "x" * 2_000}})
    before = ordinary.summary()["reserved_input_allowance_tokens"]
    after = expanded.summary()["reserved_input_allowance_tokens"]
    assert before > FRAMING_ALLOWANCE_TOKENS
    assert after - before >= 2_003


@pytest.mark.parametrize("messages,schema", [
    ([{"role": "user", "content": [{"type": "image_url"}]}], SCHEMA),
    ([{"role": "tool", "content": "result"}], SCHEMA),
    (MESSAGES, {"type": "function"}),
])
def test_unsupported_payloads_stop_without_consuming_the_allowance(messages, schema):
    budget = fake_generation_budget()
    with pytest.raises(Tier2BudgetError):
        budget.reserve(messages, schema)
    assert budget.summary()["calls"] == 0


def test_full_output_cap_is_reserved_including_reasoning_tokens():
    budget = fake_generation_budget()
    budget.reserve(MESSAGES, SCHEMA)
    summary = budget.summary()
    expected = (Decimal(summary["reserved_input_allowance_tokens"]) + Decimal(8_000) * 2) / 1_000_000
    assert (budget.reserved_output_tokens, budget.reserved_usd) == (8_000, expected)


def test_exact_usd_boundary_permits_one_call_and_rejects_the_next_before_dispatch():
    probe = fake_generation_budget()
    probe.reserve(MESSAGES, SCHEMA)
    budget = fake_generation_budget(max_usd=probe.reserved_usd)
    budget.reserve(MESSAGES, SCHEMA)
    with pytest.raises(Tier2BudgetExceeded, match="USD"):
        budget.reserve(MESSAGES, SCHEMA)
    assert budget.summary()["calls"] == 1


def test_input_limit_rejects_the_next_call_without_a_partial_reservation():
    probe = fake_generation_budget()
    probe.reserve(MESSAGES, SCHEMA)
    budget = fake_generation_budget(max_input_tokens=probe.summary()["reserved_input_allowance_tokens"])
    budget.reserve(MESSAGES, SCHEMA)
    with pytest.raises(Tier2BudgetExceeded, match="input-token limit"):
        budget.reserve(MESSAGES, SCHEMA)
    assert budget.reserved_usd == probe.reserved_usd


def test_shared_generation_allowance_serializes_concurrent_reservations():
    budget = fake_generation_budget(max_calls=1)

    def reserve(_index):
        try:
            budget.reserve(MESSAGES, SCHEMA)
            return True
        except Tier2BudgetExceeded:
            return False

    with ThreadPoolExecutor(max_workers=4) as executor:
        outcomes = list(executor.map(reserve, range(4)))
    assert outcomes.count(True) == 1
