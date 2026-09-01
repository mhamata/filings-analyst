from dataclasses import replace

import pytest

from fa.config import _boolean, _choice, settings, validate_settings


def test_boolean_uses_the_declared_default_when_variable_is_missing(monkeypatch):
    monkeypatch.delenv("TEST_FEATURE_FLAG", raising=False)

    assert _boolean("TEST_FEATURE_FLAG", default=True) is True


def test_boolean_rejects_an_ambiguous_value(monkeypatch):
    monkeypatch.setenv("TEST_FEATURE_FLAG", "sometimes")

    with pytest.raises(ValueError, match="TEST_FEATURE_FLAG must be"):
        _boolean("TEST_FEATURE_FLAG")


def test_choice_rejects_an_unknown_runtime_mode(monkeypatch):
    monkeypatch.setenv("TEST_APP_MODE", "production-ish")

    with pytest.raises(ValueError, match="auto, demo, live"):
        _choice("TEST_APP_MODE", "auto", {"auto", "demo", "live"})


def test_chunk_overlap_must_be_smaller_than_the_child_chunk() -> None:
    invalid = replace(
        settings,
        child_chunk_tokens=350,
        child_overlap_tokens=350,
    )

    with pytest.raises(ValueError, match="CHILD_OVERLAP_TOKENS"):
        validate_settings(invalid)


def test_live_sec_access_requires_a_real_contact_and_database() -> None:
    invalid = replace(
        settings,
        app_mode="live",
        database_url="",
        sec_user_agent="Filings Analyst contact@example.com",
    )

    with pytest.raises(ValueError) as error:
        validate_settings(invalid)

    assert "DATABASE_URL" in str(error.value)
    assert "SEC_USER_AGENT" in str(error.value)


def test_operator_spend_limit_requires_complete_nonzero_pricing() -> None:
    invalid = replace(
        settings,
        operator_daily_spend_limit_usd=5,
        gen_input_cost_per_million_tokens=1,
        gen_output_cost_per_million_tokens=2,
        fast_input_cost_per_million_tokens=0,
        fast_output_cost_per_million_tokens=1,
    )

    with pytest.raises(ValueError, match="all five token prices"):
        validate_settings(invalid)


def test_public_ingest_cap_cannot_be_negative() -> None:
    invalid = replace(settings, public_ingest_filing_limit=-1)

    with pytest.raises(ValueError, match="PUBLIC_INGEST_FILING_LIMIT"):
        validate_settings(invalid)


def test_tier2_output_budget_must_be_positive() -> None:
    invalid = replace(settings, tier2_max_output_tokens=0)

    with pytest.raises(ValueError, match="TIER2_MAX_OUTPUT_TOKENS"):
        validate_settings(invalid)


def test_checked_in_schema_rejects_an_incompatible_embedding_width() -> None:
    invalid = replace(settings, embed_dim=3072)

    with pytest.raises(ValueError, match="EMBED_DIM must be 1536"):
        validate_settings(invalid)
