"""Calendar reads keep successful results longer than unavailable providers."""
from __future__ import annotations

import threading
import time
from typing import Callable

from cachetools import TLRUCache, cached

SUCCESS_TTL_SECONDS = 900
FAILURE_TTL_SECONDS = 60


def cached_calendar_read(is_healthy: Callable, *, maxsize: int):
    """Single-flight reads, 15-minute successes and one-minute failure retries."""
    def decorate(function: Callable) -> Callable:
        def expires(_key, value, now):
            return now + (SUCCESS_TTL_SECONDS if is_healthy(value) else FAILURE_TTL_SECONDS)

        condition = threading.Condition()
        cache = TLRUCache(maxsize=maxsize, ttu=expires, timer=time.monotonic)
        wrapped = cached(cache=cache, lock=condition, condition=condition)(function)
        wrapped.clear = wrapped.cache_clear
        return wrapped
    return decorate
