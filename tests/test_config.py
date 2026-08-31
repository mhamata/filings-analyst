import pytest

from fa.config import _boolean, _choice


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
