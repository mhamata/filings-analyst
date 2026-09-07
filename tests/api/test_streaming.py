"""The thread-to-async bridge frames events in order and keeps the socket warm."""
from __future__ import annotations

import asyncio
import json
import threading

import pytest

from api import streaming


def test_frame_is_one_event_line_and_one_json_data_line():
    text = streaming.frame("status", {"label": "Reading the filings\nnow", "node": "retrieve"})
    assert text.startswith("event: status\ndata: ")
    assert text.endswith("\n\n")
    assert text.count("\n") == 3  # event line, data line, blank terminator
    assert json.loads(text.split("data: ", 1)[1]) == {"label": "Reading the filings\nnow", "node": "retrieve"}


def test_frame_serialises_values_json_cannot_by_default():
    from decimal import Decimal

    text = streaming.frame("done", {"cost_usd": Decimal("0.0125")})
    assert '"cost_usd":"0.0125"' in text


@pytest.mark.anyio
async def test_events_from_a_worker_thread_arrive_in_order_then_stop():
    queue = streaming.EventQueue()

    def worker() -> None:
        for n in range(5):
            queue.put("progress", {"words": n})
        queue.put("done", {"final": True})
        queue.close()
        queue.put("late", {})  # after close: dropped

    threading.Thread(target=worker).start()
    frames = [text async for text in streaming.sse_frames(queue, keepalive=5.0)]
    events = [line.split(": ", 1)[1] for text in frames for line in text.splitlines() if line.startswith("event: ")]
    assert events == ["progress"] * 5 + ["done"]
    assert json.loads(frames[0].split("data: ", 1)[1]) == {"words": 0}


@pytest.mark.anyio
async def test_keepalive_comment_when_the_pipeline_is_quiet():
    queue = streaming.EventQueue()
    loop = asyncio.get_running_loop()
    loop.call_later(0.12, queue.put, "status", {"label": "Done"})
    loop.call_later(0.13, queue.close)
    frames = [text async for text in streaming.sse_frames(queue, keepalive=0.03)]
    assert streaming.KEEPALIVE_FRAME in frames
    assert frames[-1].startswith("event: status")
    assert frames.index(streaming.KEEPALIVE_FRAME) < frames.index(frames[-1])


@pytest.fixture
def anyio_backend():
    return "asyncio"
