"""In-memory last-good cache for public market data (no disk mirror).

A fresh read is reused for ``ttl`` seconds. When a refresh fails, the last
good value is served as *stale* (the caller labels it) until it is older than
``max_age``; after that the value is withdrawn and only the error remains.
Failures are remembered for ``retry_after`` seconds so an outage does not
send one request per page view (BLS uses a long back-off to protect its
daily quota). Concurrent misses on one key wait for a single read.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Generic, Hashable, TypeVar

from api.services.public_source import SourceError

T = TypeVar("T")
_registry: list["LastGoodCache"] = []


@dataclass(frozen=True)
class Outcome(Generic[T]):
    """``value`` is None only when nothing usable exists; ``error`` is the
    latest failure's safe message when the value is stale or missing.
    ``expired`` is a withdrawn value, kept only so the window can name the
    date of its last good read; it must never be displayed."""
    value: T | None
    stored_at: float | None
    stale: bool
    error: str | None
    expired: T | None = None


@dataclass
class _Entry:
    value: object | None = None
    stored_at: float | None = None
    failed_at: float | None = None
    error: str | None = None


class LastGoodCache:
    def __init__(self, ttl: float, max_age: float, retry_after: float = 30.0, maxsize: int = 64) -> None:
        self.ttl, self.max_age, self.retry_after, self.maxsize = ttl, max_age, retry_after, maxsize
        self._entries: dict[Hashable, _Entry] = {}
        self._locks: dict[Hashable, threading.Lock] = {}
        self._guard = threading.Lock()
        _registry.append(self)

    def get(self, key: Hashable, load: Callable[[], T], now: Callable[[], float] = time.time) -> Outcome[T]:
        """Return a fresh, stale or missing value for ``key``; ``load`` may raise SourceError."""
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            moment = now()
            entry = self._entries.get(key) or _Entry()
            if entry.stored_at is not None and moment - entry.stored_at < self.ttl:
                return Outcome(entry.value, entry.stored_at, False, None)  # type: ignore[arg-type]
            recently_failed = entry.failed_at is not None and moment - entry.failed_at < self.retry_after
            if not recently_failed:
                try:
                    value = load()
                except SourceError as error:
                    entry.failed_at, entry.error = moment, str(error)
                else:
                    entry.value, entry.stored_at, entry.failed_at, entry.error = value, moment, None, None
                    self._store(key, entry)
                    return Outcome(value, moment, False, None)
            self._store(key, entry)
            if entry.stored_at is not None and moment - entry.stored_at < self.max_age:
                return Outcome(entry.value, entry.stored_at, True, entry.error)  # type: ignore[arg-type]
            return Outcome(None, entry.stored_at, False, entry.error or "source unavailable",
                           entry.value)  # type: ignore[arg-type]

    def _store(self, key: Hashable, entry: _Entry) -> None:
        with self._guard:
            self._entries[key] = entry
            while len(self._entries) > self.maxsize:
                oldest = min(self._entries, key=lambda item: self._entries[item].stored_at or 0.0)
                self._entries.pop(oldest)
                self._locks.pop(oldest, None)

    def clear(self) -> None:
        with self._guard:
            self._entries.clear()
            self._locks.clear()


def clear_all() -> None:
    """Forget every market-data read (tests and data-mode changes)."""
    for cache in _registry:
        cache.clear()
