"""Sliding-window rate limits shared by the write routes.

Each limiter is per process, like the quota: enough to stop a loop from a
browser, not a billing ledger. Entries expire with the window, so the store
stays bounded without a sweeper.
"""
from __future__ import annotations

import threading
import time

from cachetools import TTLCache


class RateLimiter:
    """At most ``calls`` events per ``window`` seconds per key."""

    def __init__(self, calls: int, window: float, maxsize: int = 100_000) -> None:
        self.calls = calls
        self.window = window
        self._stamps: TTLCache[str, list[float]] = TTLCache(maxsize=maxsize, ttl=window)
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        """Record one event and say whether it is within the limit."""
        moment = time.monotonic() if now is None else now
        with self._lock:
            recent = [stamp for stamp in self._stamps.get(key, []) if moment - stamp < self.window]
            if len(recent) >= self.calls:
                self._stamps[key] = recent
                return False
            recent.append(moment)
            self._stamps[key] = recent
            return True

    def clear(self) -> None:
        with self._lock:
            self._stamps.clear()
