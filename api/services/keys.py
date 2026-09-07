"""Bring-your-own-key verification, ported from ``ui/api_key.validate``.

The key is sent to exactly one host, api.openai.com, over TLS, using a
call that spends no tokens. Nothing here logs, stores or returns the key;
the response carries a masked form only. A per-session rate limit keeps
the endpoint from becoming a key-checking oracle.
"""
from __future__ import annotations

import requests

from api.limits import RateLimiter

OPENAI_MODELS_URL = "https://api.openai.com/v1/models"
VERIFY_TIMEOUT_SECONDS = 8
RATE_LIMIT_CALLS = 5
RATE_LIMIT_WINDOW_SECONDS = 60.0

FORMAT_MESSAGE = "That does not look like an OpenAI key."
VERIFIED_MESSAGE = "Key verified with OpenAI."
REJECTED_MESSAGE = "OpenAI rejected this key. Check it and try again."
UNEXPECTED_STATUS_MESSAGE = "OpenAI verification returned HTTP {status}, so the key was not saved."
NETWORK_MESSAGE = "Could not reach OpenAI, so the key was not saved. Try again."
RATE_LIMITED_MESSAGE = "Too many key checks. Wait a minute and try again."


def masked(key: str) -> str:
    """The only form of a key that is ever shown."""
    return f"{key[:3]}...{key[-4:]}" if len(key) > 10 else "key set"


def looks_like_key(key: str) -> bool:
    return key.startswith("sk-") and len(key) >= 20


def validate(key: str) -> tuple[bool, str]:
    """Accept a key only after OpenAI definitively verifies it. The format
    check comes first so a typo costs no network call."""
    if not looks_like_key(key):
        return False, FORMAT_MESSAGE
    try:
        response = requests.get(OPENAI_MODELS_URL, headers={"Authorization": f"Bearer {key}"},
                                timeout=VERIFY_TIMEOUT_SECONDS)
    except requests.RequestException:
        return False, NETWORK_MESSAGE
    if response.status_code == 200:
        return True, VERIFIED_MESSAGE
    if response.status_code in (401, 403):
        return False, REJECTED_MESSAGE
    return False, UNEXPECTED_STATUS_MESSAGE.format(status=response.status_code)


GLOBAL_LIMIT_CALLS = 60
GLOBAL_KEY = "all-sessions"

limiter = RateLimiter(RATE_LIMIT_CALLS, RATE_LIMIT_WINDOW_SECONDS)
# Across every session: a fleet of cookie-less clients still shares one ceiling.
global_limiter = RateLimiter(GLOBAL_LIMIT_CALLS, RATE_LIMIT_WINDOW_SECONDS)
