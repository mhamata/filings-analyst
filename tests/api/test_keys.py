"""POST /api/keys/validate: OpenAI's verdict relayed in words, a format
check that costs no network call, a per-session limit, and a key that
never appears in a reply or a log line."""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
import requests

from api.services import keys
from tests.api.conftest import CSRF

PATH = "/api/keys/validate"
KEY = "sk-proj-visitorsecret0123456789abcdef"


@pytest.fixture
def openai(monkeypatch):
    """Replace the one network call with a scripted response."""
    seen = []

    def install(status_code=None, error=None):
        def get(url, headers=None, timeout=None):
            seen.append((url, headers, timeout))
            logging.getLogger("urllib3").debug("GET %s with %s", url, headers)
            if error is not None:
                raise error
            return SimpleNamespace(status_code=status_code)

        monkeypatch.setattr(keys.requests, "get", get)
        return seen

    return install


@pytest.mark.parametrize(("status_code", "ok", "message"), [
    (200, True, "Key verified with OpenAI."),
    (401, False, "OpenAI rejected this key. Check it and try again."),
    (403, False, "OpenAI rejected this key. Check it and try again."),
    (500, False, "OpenAI verification returned HTTP 500, so the key was not saved."),
])
def test_openai_status_codes_become_words(demo_client, openai, status_code, ok, message):
    seen = openai(status_code=status_code)

    body = demo_client.post(PATH, json={"key": f" {KEY} "}, headers=CSRF).json()

    assert body == {"ok": ok, "masked": "sk-...cdef", "message": message}
    (call,) = seen
    assert call[0] == "https://api.openai.com/v1/models"
    assert call[1] == {"Authorization": f"Bearer {KEY}"} and call[2] == 8


def test_a_network_failure_does_not_save_the_key(demo_client, openai):
    openai(error=requests.ConnectionError("no route"))

    body = demo_client.post(PATH, json={"key": KEY}, headers=CSRF).json()

    assert body["ok"] is False
    assert body["message"] == "Could not reach OpenAI, so the key was not saved. Try again."


@pytest.mark.parametrize("candidate", ["abc", "pk-0123456789abcdefghijklmnop", "sk-short"])
def test_the_format_check_costs_no_network_call(demo_client, openai, candidate):
    seen = openai(status_code=200)

    body = demo_client.post(PATH, json={"key": candidate}, headers=CSRF).json()

    assert body["ok"] is False and body["message"] == "That does not look like an OpenAI key."
    assert body["masked"] in {"key set", f"{candidate[:3]}...{candidate[-4:]}"}
    assert seen == []


def test_the_sixth_check_within_a_minute_is_rate_limited(demo_client, openai):
    openai(status_code=401)

    statuses = [demo_client.post(PATH, json={"key": KEY}, headers=CSRF).status_code for _ in range(6)]
    sixth = demo_client.post(PATH, json={"key": KEY}, headers=CSRF)

    assert statuses == [200] * 5 + [429]
    assert sixth.status_code == 429
    assert sixth.json() == {"error": {"code": "rate_limited",
                                      "message": "Too many key checks. Wait a minute and try again."}}


def test_the_limiter_is_a_sliding_window_per_session():
    limiter = keys.RateLimiter(calls=2, window=60.0)
    assert [limiter.allow("s1", now=0.0), limiter.allow("s1", now=1.0), limiter.allow("s1", now=2.0)] == [
        True, True, False]
    assert limiter.allow("s2", now=2.0) is True
    assert limiter.allow("s1", now=61.0) is True  # the first call left the window


def test_the_key_never_appears_in_the_reply_or_the_logs(demo_client, openai, caplog):
    openai(status_code=200)

    with caplog.at_level(logging.DEBUG):
        response = demo_client.post(PATH, json={"key": KEY}, headers=CSRF)

    assert KEY not in response.text
    assert KEY not in caplog.text and "sk-***" in caplog.text


def test_key_checks_need_the_csrf_header(demo_client):
    assert demo_client.post(PATH, json={"key": KEY}).status_code == 403


def test_masked_shows_three_and_four_characters():
    assert keys.masked(KEY) == "sk-...cdef"
    assert keys.masked("sk-short") == "key set"
