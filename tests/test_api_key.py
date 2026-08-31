from types import SimpleNamespace

import requests

from ui import api_key


def test_validate_accepts_only_a_confirmed_openai_key(monkeypatch):
    monkeypatch.setattr(
        api_key.requests,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(status_code=200),
    )

    accepted, message = api_key.validate("sk-test-key-that-is-long-enough")

    assert accepted is True
    assert message == "Key verified with OpenAI."


def test_validate_rejects_a_key_openai_denies(monkeypatch):
    monkeypatch.setattr(
        api_key.requests,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(status_code=401),
    )

    accepted, message = api_key.validate("sk-test-key-that-is-long-enough")

    assert accepted is False
    assert "rejected" in message


def test_validate_does_not_save_an_unverified_key_after_network_failure(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(api_key.requests, "get", unavailable)

    accepted, message = api_key.validate("sk-test-key-that-is-long-enough")

    assert accepted is False
    assert "not saved" in message


def test_validate_does_not_save_a_key_after_unexpected_provider_status(monkeypatch):
    monkeypatch.setattr(
        api_key.requests,
        "get",
        lambda *_args, **_kwargs: SimpleNamespace(status_code=429),
    )

    accepted, message = api_key.validate("sk-test-key-that-is-long-enough")

    assert accepted is False
    assert "HTTP 429" in message
    assert "not saved" in message
