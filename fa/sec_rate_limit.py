"""Process-wide SEC request throttling.

The SEC asks automated clients to keep traffic below its published ceiling.
This module deliberately owns the limiter outside ``EdgarClient`` so every
client created in a process shares the same request budget.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

from fa.config import settings


class TokenBucket:
    """Thread-safe token bucket with an initial burst and exact refill rate.

    ``clock`` and ``sleep`` are injectable so sustained-rate behavior can be
    verified without making tests wait in real time.
    """

    def __init__(
        self,
        rate: float = 8.0,
        capacity: int = 8,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate must be greater than zero")
        if capacity < 1:
            raise ValueError("capacity must be at least one")

        self.rate = float(rate)
        self.capacity = int(capacity)
        self.tokens = float(capacity)
        self._clock = clock
        self._sleep = sleep
        self.updated = clock()
        self.lock = threading.Lock()

    def take(self) -> None:
        """Wait until one request token is available, then consume it."""
        with self.lock:
            while True:
                now = self._clock()
                elapsed = max(0.0, now - self.updated)
                self.tokens = min(
                    float(self.capacity), self.tokens + elapsed * self.rate
                )
                self.updated = now

                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return

                wait_seconds = (1.0 - self.tokens) / self.rate
                self._sleep(wait_seconds)
                # Re-read the clock and refill on the next iteration. Advancing
                # ``updated`` only from the clock prevents double-crediting the
                # interval spent asleep.


_GLOBAL_LIMITER = TokenBucket(
    rate=settings.sec_rate_per_second,
    capacity=settings.sec_burst_capacity,
)


def get_global_sec_limiter() -> TokenBucket:
    """Return the single SEC limiter shared by all clients in this process."""
    return _GLOBAL_LIMITER
