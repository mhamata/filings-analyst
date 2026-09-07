"""Per-process TTL caching with single-flight misses.

Replaces Streamlit's ``st.cache_data`` for the read side. Each decorated
function keeps its own ``TTLCache``; concurrent callers that miss the same key
wait for one fetch instead of all hitting EDGAR or Yahoo at once.
"""
from __future__ import annotations

import functools
import threading
from typing import Any, Callable

from cachetools import TTLCache


def cached(ttl: float, maxsize: int = 512) -> Callable:
    """Cache a pure-ish function's result for ``ttl`` seconds per argument set."""

    def decorate(function: Callable) -> Callable:
        store: TTLCache = TTLCache(maxsize=maxsize, ttl=ttl)
        guard = threading.Lock()
        in_flight: dict[Any, threading.Lock] = {}

        @functools.wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = (args, tuple(sorted(kwargs.items())))
            with guard:
                if key in store:
                    return store[key]
                key_lock = in_flight.setdefault(key, threading.Lock())
            with key_lock:
                with guard:
                    if key in store:
                        return store[key]
                value = function(*args, **kwargs)
                with guard:
                    store[key] = value
                    in_flight.pop(key, None)
                return value

        wrapper.cache = store  # type: ignore[attr-defined]
        wrapper.clear = store.clear  # type: ignore[attr-defined]
        return wrapper

    return decorate
