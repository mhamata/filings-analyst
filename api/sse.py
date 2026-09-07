"""What the two stream routes share: the response class that tells OpenAPI
the body is an event stream, and a worker that outlives the response.

A client that disconnects stops the response, not the work: the question
is already reserved, billed and logged, and an ingestion already holds its
filing claims. So the blocking call runs as a task the response does not
own, and the generator simply stops being consumed.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from typing import Any

import anyio
from fastapi.responses import StreamingResponse

from api.streaming import EventQueue

log = logging.getLogger(__name__)

# Detached workers get their own thread budget so a burst of long ingestions
# or answers never starves the request pool every sync route (and the
# platform health check) runs on. The pipeline's own answer semaphore is 8.
WORKER_LIMIT = int(os.environ.get("API_WORKER_LIMIT", "12"))
_worker_limiter: anyio.CapacityLimiter | None = None


def worker_limiter() -> anyio.CapacityLimiter:
    """Created lazily: a CapacityLimiter binds to the running event loop."""
    global _worker_limiter
    if _worker_limiter is None:
        _worker_limiter = anyio.CapacityLimiter(WORKER_LIMIT)
    return _worker_limiter


class EventStreamResponse(StreamingResponse):
    """A ``text/event-stream`` body. The media type is a class attribute so
    FastAPI documents the route's 200 response under that content type."""

    media_type = "text/event-stream"


# asyncio keeps only weak references to tasks; a detached task would be
# garbage-collected mid-run without a strong one here.
_detached: set[asyncio.Task] = set()


def _settle(task: asyncio.Task) -> None:
    _detached.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        # The workers catch everything themselves; this is a last resort so a
        # bug never surfaces as "Task exception was never retrieved" at exit.
        # Redaction is installed, so the traceback is safe to keep.
        log.error("detached worker raised %s", type(error).__name__, exc_info=error)


def run_detached(function: Callable[..., Any], *args: Any) -> asyncio.Task:
    """Run ``function(*args)`` in a worker thread as a task the caller does
    not await. Closing the stream generator leaves it running."""
    task = asyncio.create_task(anyio.to_thread.run_sync(function, *args, limiter=worker_limiter()))
    _detached.add(task)
    task.add_done_callback(_settle)
    return task


async def drain_detached() -> None:
    """Wait for every detached worker (tests and orderly shutdown)."""
    pending = list(_detached)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


def safe_close(queue: EventQueue) -> None:
    """``queue.close`` from a worker thread after the loop may have gone."""
    try:
        queue.close()
    except RuntimeError:
        return


def safe_put(queue: EventQueue, event: str, data: Any) -> None:
    """``queue.put`` from a worker thread that must never raise into the
    pipeline: once the event loop has closed (process shutdown) there is
    nobody left to deliver to, and the work still finishes."""
    try:
        queue.put(event, data)
    except RuntimeError:
        return


EVENT_STREAM = "text/event-stream"
JSON = "application/json"


def describe_event_streams(spec: dict) -> None:
    """Correct FastAPI's documentation of an event-stream route, in place.

    FastAPI types a non-JSON body as a string and files every declared
    response under the route's media type. The frames are JSON objects (the
    frame model says which), and the failures before a stream opens (403,
    409, 404, 503) are JSON responses, so the generated types should say so.
    """
    for path_item in spec.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            responses = operation.get("responses", {})
            stream = responses.get("200", {}).get("content", {}).get(EVENT_STREAM)
            if not stream:
                continue
            schema = stream.get("schema", {})
            if "$ref" in schema:
                schema.pop("type", None)
            for code, response in responses.items():
                content = response.get("content", {})
                if code != "200" and EVENT_STREAM in content:
                    content[JSON] = content.pop(EVENT_STREAM)
