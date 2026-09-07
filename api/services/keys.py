"""Bring-your-own-key verification, ported from ``ui/api_key.validate``.

The key is sent to exactly one host, api.openai.com, over TLS, using a
call that spends no tokens. Nothing here logs, stores or returns the key;
the response carries a masked form only. A per-session rate limit keeps
the endpoint from becoming a key-checking oracle.
"""
from __future__ import annotations

import threading
import time

import requests
from cachetools import TTLCache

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


class RateLimiter:
    """At most ``calls`` checks per ``window`` seconds per session, as a
    sliding window of call times. Entries expire with the window, so the
    store stays bounded without a sweeper."""

    def __init__(self, calls: int = RATE_LIMIT_CALLS, window: float = RATE_LIMIT_WINDOW_SECONDS,
                 maxsize: int = 100_000) -> None:
        self.calls = calls
        self.window = window
        self._stamps: TTLCache[str, list[float]] = TTLCache(maxsize=maxsize, ttl=window)
        self._lock = threading.Lock()

    def allow(self, session_id: str, now: float | None = None) -> bool:
        """Record one call and say whether it is within the limit."""
        moment = time.monotonic() if now is None else now
        with self._lock:
            recent = [stamp for stamp in self._stamps.get(session_id, [])
                      if moment - stamp < self.window]
            if len(recent) >= self.calls:
                self._stamps[session_id] = recent
                return False
            recent.append(moment)
            self._stamps[session_id] = recent
            return True

    def clear(self) -> None:
        with self._lock:
            self._stamps.clear()


limiter = RateLimiter()
