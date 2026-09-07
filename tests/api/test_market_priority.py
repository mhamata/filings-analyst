"""Background quotes leave market capacity and local contention can be retried."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import BoundedSemaphore, Event, Lock

import pytest

from api.services import charts, market, watchlist

CHECKED = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def clear_price_caches():
    charts._daily.clear()
    charts._intraday.clear()
    yield
    charts._daily.clear()
    charts._intraday.clear()


@pytest.mark.parametrize("reader,options", [(charts._daily, ("6M", "1d")), (charts._intraday, ("1D", "5m"))])
def test_local_admission_busy_can_retry_immediately_when_shared_slots_are_free(monkeypatch, reader, options):
    slots = BoundedSemaphore(4)
    monkeypatch.setattr(charts, "_FETCH_SLOTS", slots)
    calls = []
    monkeypatch.setattr(charts, "_download", lambda *args: (calls.append(args) or {"source": "fixture"}, CHECKED, None))
    for _ in range(4):
        slots.acquire()
    try:
        busy = reader("EX", *options)
    finally:
        for _ in range(4):
            slots.release()
    retried = reader("EX", *options)
    assert (busy[2], retried[2], len(calls)) == (charts._BUSY_MESSAGE, None, 1)


def test_upstream_failure_still_uses_the_existing_outage_cache(monkeypatch):
    calls = []
    monkeypatch.setattr(charts, "_download", lambda *args: (calls.append(args) and None, CHECKED, "Price provider unavailable (HTTP 503)."))
    first = charts._daily("EX", "6M", "1d")
    second = charts._daily("EX", "6M", "1d")
    assert first == second and len(calls) == 1


def test_selected_market_reads_fit_beside_a_background_quote_without_expanding_global_capacity(monkeypatch):
    background_started, foreground_started, release, lock = Event(), Event(), Event(), Lock()
    running = peak = foreground = 0
    slots = BoundedSemaphore(4)
    monkeypatch.setattr(charts, "_FETCH_SLOTS", slots)

    def download(ticker, _range, _interval):
        nonlocal running, peak, foreground
        with lock:
            running += 1
            peak = max(peak, running)
            if ticker.startswith("BG"):
                background_started.set()
            else:
                foreground += 1
                if foreground == 3:
                    foreground_started.set()
        try:
            release.wait(3)
            return {"chart": {"result": [{"meta": {"symbol": ticker, "currency": "USD", "regularMarketPrice": 100,
                "chartPreviousClose": 99, "regularMarketTime": int(CHECKED.timestamp())}}]}}, CHECKED, None
        finally:
            with lock:
                running -= 1

    monkeypatch.setattr(charts, "_download", download)
    with ThreadPoolExecutor(max_workers=4) as callers:
        background = callers.submit(watchlist._quotes, [f"BG{index}" for index in range(5)])
        requests = []
        try:
            assert background_started.wait(2)
            requests = [callers.submit(charts._fetch, f"FG{index}", "6M", "1d") for index in range(3)]
            assert foreground_started.wait(2)
            assert not slots.acquire(blocking=False)
        finally:
            release.set()
        result = background.result(timeout=3)
        foreground_results = [request.result(timeout=3) for request in requests]
    assert peak == 4 and all(row.availability == "available" for row in result.values())
    assert all(error is None for _payload, _checked, error in foreground_results)
