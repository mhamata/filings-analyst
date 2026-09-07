"""Thread-to-async bridge and server-sent-event framing for the answer stream.

``pipeline.answer`` is synchronous and reports progress through callbacks
from a worker thread. The handler creates an :class:`EventQueue` on the event
loop, hands its thread-safe ``put`` to those callbacks, and streams frames
from :func:`sse_frames` until the queue is closed. A client that disconnects
stops the response, not the pipeline: the question is already reserved,
billed and logged, so the work runs to completion in its thread.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

KEEPALIVE_SECONDS = 15.0
_CLOSED = object()


def frame(event: str, data: Any) -> str:
    """One SSE frame. JSON escapes newlines, so ``data`` is always one line."""
    payload = json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


KEEPALIVE_FRAME = ": keepalive\n\n"


class EventQueue:
    """Events produced on any thread, consumed by one async generator."""

    def __init__(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._loop = loop or asyncio.get_running_loop()
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._closed = False

    def put(self, event: str, data: Any) -> None:
        """Thread-safe: schedule the item on the loop that owns the queue."""
        if self._closed:
            return
        self._loop.call_soon_threadsafe(self._queue.put_nowait, (event, data))

    def close(self) -> None:
        """Thread-safe. Nothing put after this is delivered."""
        if self._closed:
            return
        self._closed = True
        self._loop.call_soon_threadsafe(self._queue.put_nowait, _CLOSED)

    @property
    def closed(self) -> bool:
        return self._closed

    async def events(self, keepalive: float = KEEPALIVE_SECONDS) -> AsyncIterator[tuple[str, Any] | None]:
        """Yield ``(event, data)`` pairs, or ``None`` when ``keepalive``
        seconds pass without one, until the queue is closed."""
        while True:
            try:
                item = await asyncio.wait_for(self._queue.get(), timeout=keepalive)
            except asyncio.TimeoutError:
                yield None
                continue
            if item is _CLOSED:
                return
            yield item


async def sse_frames(queue: EventQueue, keepalive: float = KEEPALIVE_SECONDS) -> AsyncIterator[str]:
    """Frames for a ``text/event-stream`` response, with keepalive comments."""
    async for item in queue.events(keepalive):
        if item is None:
            yield KEEPALIVE_FRAME
            continue
        event, data = item
        yield frame(event, data)


SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}
