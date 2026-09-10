"""Peer reads share bounded work while retaining exact source and mode identity."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
import time
from types import SimpleNamespace

import pytest

from api import runtime
from api.financial_schemas import FinancialsOut
from api.services import metric_snapshots as snapshots


def statement(ticker, *, synthetic=False, value=10):
    return FinancialsOut(ticker=ticker, company=f"{ticker} fixture", cik=123, source="fixture",
        is_synthetic=synthetic, availability=runtime.Availability.HEALTHY, message="fixture",
        statements=[{"statement": "income", "label": "Income", "cik": 123, "year_end_month": 12,
            "periods": [{"key": "Q:2026-06-30", "kind": "quarter", "end": "2026-06-30", "label": "Q2 2026"}],
            "lines": [{"key": "revenue", "label": "Revenue", "unit": "USD", "kind": "duration", "flow": "revenue",
                "tagged": True, "cells": {"Q:2026-06-30": {"concept": "Revenue", "value": value, "unit": "USD",
                    "start": "2026-04-01", "end": "2026-06-30", "evidence_id": "F1"}}}], "flags": {}}],
        calculations=[], citations=[], notes=["original"])


@pytest.fixture(autouse=True)
def isolated_loader(monkeypatch):
    executor = ThreadPoolExecutor(max_workers=3)
    monkeypatch.setattr(snapshots, "_executor", executor)
    monkeypatch.setattr(snapshots, "_pending", {})
    monkeypatch.setattr(snapshots, "_cache", snapshots.OrderedDict())
    monkeypatch.setattr(snapshots, "_observed_readiness", None)
    monkeypatch.setattr(snapshots.db, "settings", SimpleNamespace(database_url="postgresql://fixture-a"))
    monkeypatch.setenv("APP_MODE", "auto")
    state = SimpleNamespace(effective=runtime.AppMode.LIVE, availability=runtime.Availability.HEALTHY, calls=Counter())

    def status():
        return runtime.RuntimeStatus(runtime.configured_mode(), state.effective, state.availability,
            "fixture", "fixture", state.effective is runtime.AppMode.DEMO)

    def load(ticker):
        state.calls[ticker] += 1
        return statement(ticker, synthetic=state.effective is runtime.AppMode.DEMO)

    monkeypatch.setattr(runtime, "runtime_status", status)
    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    yield state
    executor.shutdown(wait=True, cancel_futures=True)


def finish_pending():
    deadline = time.monotonic() + 2
    with snapshots._condition:
        while snapshots._pending and time.monotonic() < deadline:
            snapshots._condition.wait(deadline - time.monotonic())
        assert not snapshots._pending


def test_normalizes_deduplicates_and_preserves_selected_issuer_order(isolated_loader):
    result = snapshots.load_snapshots([" aapl ", "BRK.B", "aapl", "MSFT"])
    assert [(key, item.data.ticker) for key, item in result.items()] == [("AAPL", "AAPL"), ("BRK.B", "BRK.B"), ("MSFT", "MSFT")]


def test_an_empty_selection_never_probes_or_loads_a_company(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: pytest.fail("unexpected readiness read"))
    assert snapshots.load_snapshots([]) == {}


@pytest.mark.parametrize("symbols", [["A"] * 22, [""], ["A;DROP"], ["A" * 13], [None], "AAPL"])
def test_rejects_invalid_or_oversized_batches_before_reading(symbols, isolated_loader):
    with pytest.raises(ValueError):
        snapshots.load_snapshots(symbols)
    assert not isolated_loader.calls


@pytest.mark.parametrize("timeout", [-1, 13, float("inf"), float("nan"), True, "1"])
def test_rejects_unbounded_or_invalid_deadlines(timeout):
    with pytest.raises(ValueError):
        snapshots.load_snapshots(["AAPL"], timeout_seconds=timeout)


def test_a_zero_budget_does_not_start_background_work(isolated_loader):
    result = snapshots.load_snapshots(["AAPL"], timeout_seconds=0)["AAPL"]
    assert (result.data, result.retrieved_at, result.retryable, len(snapshots._pending), isolated_loader.calls) == (None, None, True, 0, Counter())


def test_rolling_admission_assesses_all_twenty_peers_with_three_workers(monkeypatch):
    lock = Lock()
    active = peak = 0

    def load(ticker):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.005)
            return statement(ticker)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    result = snapshots.load_snapshots([f"P{index}" for index in range(21)], timeout_seconds=2)
    assert peak == 3 and len(result) == 21 and all(item.data is not None for item in result.values())


def test_concurrent_overlapping_requests_share_one_company_read(monkeypatch):
    started, release, lock = Event(), Event(), Lock()
    calls = Counter()

    def load(ticker):
        with lock:
            calls[ticker] += 1
        if ticker == "AAPL":
            started.set()
            release.wait(2)
        return statement(ticker)

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    with ThreadPoolExecutor(max_workers=2) as callers:
        first = callers.submit(snapshots.load_snapshots, ["AAPL", "MSFT"])
        try:
            assert started.wait(1)
            second = callers.submit(snapshots.load_snapshots, ["AAPL", "NVDA"])
            time.sleep(0.02)
        finally:
            release.set()
        left, right = first.result(2), second.result(2)
    assert calls == Counter(AAPL=1, MSFT=1, NVDA=1) and left["AAPL"].data is not right["AAPL"].data


def test_multiple_timed_out_requests_never_exceed_six_registered_jobs(monkeypatch):
    release, lock = Event(), Lock()
    calls = Counter()

    def load(ticker):
        with lock:
            calls[ticker] += 1
        release.wait(2)
        return statement(ticker)

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    try:
        with ThreadPoolExecutor(max_workers=4) as callers:
            pending = [callers.submit(snapshots.load_snapshots, [f"G{group}P{index}" for index in range(21)], timeout_seconds=0.07)
                       for group in range(4)]
            results = [future.result(1) for future in pending]
        with snapshots._condition:
            registered = len(snapshots._pending)
        assert registered == 6 and sum(calls.values()) <= 3 and all(item.retryable for batch in results for item in batch.values())
    finally:
        release.set()
        finish_pending()


def test_a_retry_reuses_timed_out_work_and_its_successful_completion_cache(monkeypatch):
    release = Event()
    calls = []

    def load(ticker):
        calls.append(ticker)
        release.wait(2)
        return statement(ticker)

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    try:
        first = snapshots.load_snapshots(["AAPL"], timeout_seconds=0.025)["AAPL"]
        second = snapshots.load_snapshots(["AAPL"], timeout_seconds=0.025)["AAPL"]
    finally:
        release.set()
        finish_pending()
    third = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert first.retryable and second.retryable and third.data is not None and calls == ["AAPL"]


def test_the_deadline_keeps_completed_companies_and_marks_only_unfinished_reads(monkeypatch):
    release = Event()

    def load(ticker):
        if ticker != "AAPL":
            release.wait(2)
        return statement(ticker)

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    before = time.monotonic()
    try:
        result = snapshots.load_snapshots(["AAPL", "MSFT", "NVDA"], timeout_seconds=0.04)
        elapsed = time.monotonic() - before
        assert elapsed < 0.3 and result["AAPL"].data is not None and all(result[ticker].retryable for ticker in ("MSFT", "NVDA"))
    finally:
        release.set()
        finish_pending()


def test_cold_readiness_is_also_bounded_and_stays_registered_until_completion(monkeypatch):
    release = Event()
    original = runtime.runtime_status

    def blocked():
        release.wait(2)
        return original()

    monkeypatch.setattr(runtime, "runtime_status", blocked)
    before = time.monotonic()
    try:
        result = snapshots.load_snapshots(["AAPL"], timeout_seconds=0.03)["AAPL"]
        assert time.monotonic() - before < 0.3 and result.retryable and len(snapshots._pending) == 1
    finally:
        release.set()
        finish_pending()


def test_success_cache_preserves_the_original_retrieval_time(isolated_loader):
    first = snapshots.load_snapshots(["AAPL"])["AAPL"]
    second = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert first.retrieved_at == second.retrieved_at and first.retrieved_at.utcoffset().total_seconds() == 0 and isolated_loader.calls["AAPL"] == 1


def test_success_cache_expires_after_sixty_seconds(monkeypatch, isolated_loader):
    clock = [0.0]
    monkeypatch.setattr(snapshots, "_cache_timer", lambda: clock[0])
    snapshots.load_snapshots(["AAPL"])
    clock[0] = 59.9
    snapshots.load_snapshots(["AAPL"])
    clock[0] = 60
    snapshots.load_snapshots(["AAPL"])
    assert isolated_loader.calls["AAPL"] == 2


def test_cache_retains_at_most_sixty_four_company_snapshots(isolated_loader):
    for start in range(0, 84, 21):
        snapshots.load_snapshots([f"P{index}" for index in range(start, start + 21)])
    snapshots.load_snapshots(["P0"])
    assert len(snapshots._cache) == 64 and isolated_loader.calls["P0"] == 2


def test_returned_nested_cells_and_notes_do_not_mutate_cached_or_loader_sources(monkeypatch):
    original = statement("AAPL")
    monkeypatch.setattr(snapshots.financials, "statement_snapshot", lambda _: original)
    first = snapshots.load_snapshots(["AAPL"])["AAPL"]
    first.data.statements[0].lines[0].cells["Q:2026-06-30"].value = 999
    first.data.notes.append("changed")
    second = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert original.statements[0].lines[0].cells["Q:2026-06-30"].value == 10 and second.data == original


def test_missing_source_failures_are_sanitized_nonretryable_and_not_cached(monkeypatch):
    calls = []

    def missing(ticker):
        calls.append(ticker)
        raise LookupError("postgresql://secret-credential@private-host hidden driver detail")

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", missing)
    results = [snapshots.load_snapshots(["AAPL"])["AAPL"] for _ in range(2)]
    assert len(calls) == 2 and all(item.data is None and not item.retryable and "secret" not in item.reason for item in results)


@pytest.mark.parametrize("changes", [{"ticker": "MSFT"}, {"cik": 0}, {"cik": None}, {"cik": True},
    {"is_synthetic": True}, {"availability": runtime.Availability.UNAVAILABLE}, {"statements": []}])
def test_untrusted_company_mode_or_source_results_are_never_cached(monkeypatch, changes):
    monkeypatch.setattr(snapshots.financials, "statement_snapshot", lambda _: statement("AAPL").model_copy(update=changes))
    result = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert result.data is None and not result.retryable and not snapshots._cache


def test_revalidates_model_copies_that_contain_nonfinite_financial_cells(monkeypatch):
    malformed = statement("AAPL")
    malformed.statements[0].lines[0].cells["Q:2026-06-30"].value = float("nan")
    monkeypatch.setattr(snapshots.financials, "statement_snapshot", lambda _: malformed)
    assert snapshots.load_snapshots(["AAPL"])["AAPL"].data is None


def test_a_statement_for_a_foreign_issuer_cannot_enter_the_company_cache(monkeypatch):
    malformed = statement("AAPL")
    malformed.statements[0].cik = 999
    monkeypatch.setattr(snapshots.financials, "statement_snapshot", lambda _: malformed)
    assert snapshots.load_snapshots(["AAPL"])["AAPL"].data is None and not snapshots._cache


def test_a_live_cache_is_not_reused_when_auto_switches_to_demo(isolated_loader):
    live = snapshots.load_snapshots(["AAPL"])["AAPL"]
    isolated_loader.effective = runtime.AppMode.DEMO
    isolated_loader.availability = runtime.Availability.DEGRADED
    demo = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert not live.data.is_synthetic and demo.data.is_synthetic and isolated_loader.calls["AAPL"] == 2


def test_a_cached_source_is_not_returned_when_live_readiness_fails(isolated_loader):
    snapshots.load_snapshots(["AAPL"])
    isolated_loader.availability = runtime.Availability.UNAVAILABLE
    result = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert result.data is None and not result.retryable and isolated_loader.calls["AAPL"] == 1


def test_requested_mode_and_database_source_each_partition_the_cache(monkeypatch, isolated_loader):
    snapshots.load_snapshots(["AAPL"])
    monkeypatch.setenv("APP_MODE", "live")
    snapshots.load_snapshots(["AAPL"])
    monkeypatch.setattr(snapshots.db, "settings", SimpleNamespace(database_url="postgresql://fixture-b"))
    snapshots.load_snapshots(["AAPL"])
    assert isolated_loader.calls["AAPL"] == 3 and all("postgresql" not in repr(key) for key in snapshots._cache)


def test_a_stale_runtime_cache_cannot_override_the_new_requested_mode(monkeypatch):
    old = runtime.runtime_status()
    monkeypatch.setattr(runtime, "runtime_status", lambda: old)
    monkeypatch.setenv("APP_MODE", "demo")
    result = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert result.data is None and result.retryable


@pytest.mark.parametrize("change", ["mode", "source", "effective", "unavailable"])
def test_changed_runtime_during_a_read_withholds_the_snapshot_and_its_cache(monkeypatch, isolated_loader, change):
    def load(ticker):
        data = statement(ticker)
        if change == "mode":
            monkeypatch.setenv("APP_MODE", "demo")
        elif change == "source":
            monkeypatch.setattr(snapshots.db, "settings", SimpleNamespace(database_url="postgresql://fixture-b"))
        elif change == "effective":
            isolated_loader.effective = runtime.AppMode.DEMO
        else:
            isolated_loader.availability = runtime.Availability.UNAVAILABLE
        return data

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    result = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert result.data is None and not snapshots._cache


def test_a_worker_observing_a_mode_change_also_withholds_already_completed_companies(monkeypatch, isolated_loader):
    completed = Event()

    def load(ticker):
        if ticker == "AAPL":
            return statement(ticker)
        completed.wait(1)
        isolated_loader.effective = runtime.AppMode.DEMO
        return statement(ticker)

    original_completed = snapshots._completed

    def callback(key, future):
        original_completed(key, future)
        if key[:2] == ("snapshot", "AAPL"):
            completed.set()

    monkeypatch.setattr(snapshots, "_completed", callback)
    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    result = snapshots.load_snapshots(["AAPL", "MSFT"])
    assert all(item.data is None and item.retryable for item in result.values())


def test_a_source_failure_during_loading_remains_distinct_from_a_queue_timeout(monkeypatch, isolated_loader):
    def load(ticker):
        isolated_loader.availability = runtime.Availability.UNAVAILABLE
        return statement(ticker)

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    result = snapshots.load_snapshots(["AAPL"])["AAPL"]
    assert result.data is None and not result.retryable and "source is unavailable" in result.reason


def test_clearing_resolved_cache_does_not_forget_a_running_read(monkeypatch):
    release = Event()
    calls = []

    def load(ticker):
        calls.append(ticker)
        release.wait(2)
        return statement(ticker)

    monkeypatch.setattr(snapshots.financials, "statement_snapshot", load)
    try:
        snapshots.load_snapshots(["AAPL"], timeout_seconds=0.02)
        snapshots.clear_cache()
        snapshots.load_snapshots(["AAPL"], timeout_seconds=0.02)
    finally:
        release.set()
        finish_pending()
    assert calls == ["AAPL"]
