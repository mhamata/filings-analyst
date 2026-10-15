"""Public service status against the written SLOs (PHASE-8-SPEC D8.6).

``GET /api/status`` needs no session or owner and may be cached for 30 s.
Each component reports ``{state, measured_at, value, target, detail}``.
Anything that cannot be measured says ``unmeasured``; nothing is invented.
The snapshot is computed at most once per 30 s per process: one request
rebuilds it while concurrent callers wait and reuse the result, so a public
page cannot turn into a database load. The corpus and work probes borrow
pooled connections.
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Request, Response

from api import deps, runtime
from api.status_schemas import COMPONENT_ORDER, StatusComponentOut, StatusOut
from fa.alerts import slo

router = APIRouter(prefix="/api", tags=["status"])

CACHE_SECONDS = 30
CACHE_CONTROL = f"public, max-age={CACHE_SECONDS}"
_lock = threading.Lock()
# Held while one request rebuilds the snapshot (single flight).
_refresh_lock = threading.Lock()
_cached: tuple[float, StatusOut] | None = None


def reset_cache() -> None:
    global _cached
    with _lock:
        _cached = None


def _corpus_connect():
    from fa import db

    return db.connect()


def _work_connect():
    """A pooled work-database connection (the alert store's small pool), as a context manager."""
    from api.routes.alerts import _pooled_connect

    url = os.environ.get("WORK_DATABASE_URL", "").strip() or os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("no work database is configured")
    return _pooled_connect(url)()


# Tests replace these.
corpus_connect: Callable[[], Any] = _corpus_connect
work_connect: Callable[[], Any] = _work_connect


def _database(now: datetime) -> tuple[dict, bool]:
    target = {"reachable": True}
    try:
        started = time.perf_counter()
        connection = corpus_connect()
        try:
            connection.execute("select 1").fetchone()
        finally:
            connection.close()
    except Exception as error:
        return slo.component("unavailable", value="unmeasured", target=target,
                             detail=f"database ping failed: {type(error).__name__}"), False
    milliseconds = round((time.perf_counter() - started) * 1000, 1)
    return slo.component("ok", value={"ping_ms": milliseconds}, target=target, measured_at=now), True


def _watcher(now: datetime) -> dict:
    try:
        connection = corpus_connect()
        try:
            last = connection.execute("select max(finished_at) from watcher_runs").fetchone()[0]
        finally:
            connection.close()
    except Exception as error:
        return slo.component("unavailable", value="unmeasured",
                             target={"max_age_minutes": slo.WATCHER_RUN_AGE_MINUTES},
                             detail=f"watcher runs could not be read: {type(error).__name__}")
    return slo.run_age_component(last, now, slo.WATCHER_RUN_AGE_MINUTES, "watcher")


def _freshness(now: datetime) -> dict:
    from fa import operations

    return slo.freshness_components(operations.freshness_snapshot(corpus_connect), now)


def _alerts(now: datetime) -> dict:
    names = ("alert_evaluator", "alert_cursor_lag", "alert_creation", "alert_display")
    try:
        with work_connect() as connection:
            return slo.alert_components(connection, now)
    except Exception as error:
        detail = f"alert tables could not be read: {type(error).__name__}"
        return {name: slo.component("unavailable", value="unmeasured", detail=detail) for name in names}


def _answer_capacity(now: datetime) -> dict:
    backend = deps._backend
    slots = getattr(backend, "_answer_slots", None) if backend is not None else None
    settings = getattr(backend, "settings", None)
    maximum = getattr(settings, "answer_max_concurrency", None)
    available = getattr(slots, "_value", None)
    if not isinstance(available, int) or not isinstance(maximum, int):
        return slo.unmeasured({"available_slots_min": 1},
                              "the answer backend is not loaded in this process yet")
    return slo.component("ok" if available > 0 else "saturated",
                         value={"available_slots": available, "max_concurrency": maximum},
                         target={"available_slots_min": 1}, measured_at=now)


def build_status(now: datetime | None = None) -> StatusOut:
    now = now or slo.utcnow()
    status = runtime.runtime_status()
    demo = status.effective_mode is runtime.AppMode.DEMO
    components: dict[str, dict] = {
        "api": slo.component("ok", value="responding", target={"responding": True}, measured_at=now),
        "api_availability": slo.unmeasured(slo.API_AVAILABILITY_TARGET,
                                           "measured only by an external uptime probe, which is not set up (gate G10)"),
    }
    if demo:
        detail = "demo mode serves synthetic data; no database is read"
        for name in ("database", "freshness_8k", "freshness_periodic", "watcher"):
            components[name] = slo.unmeasured(None, detail)
    else:
        components["database"], reachable = _database(now)
        if reachable:
            components.update(_freshness(now))
            components["watcher"] = _watcher(now)
        else:
            for name in ("freshness_8k", "freshness_periodic", "watcher"):
                components[name] = slo.component("unavailable", value="unmeasured",
                                                 detail="the database is unavailable")
    components.update(_alerts(now))
    components["answer_capacity"] = _answer_capacity(now)
    ordered = {name: StatusComponentOut(**components[name]) for name in COMPONENT_ORDER if name in components}
    degraded = any(component.state in ("breached", "saturated", "unavailable") for component in ordered.values())
    mode = "demo" if demo else ("live" if status.live_ready else "unavailable")
    return StatusOut(generated_at=now.isoformat(), mode=mode, overall="degraded" if degraded else "ok",
                     components=ordered)


@router.get("/status", response_model=StatusOut)
def service_status(request: Request, response: Response) -> StatusOut:
    global _cached
    response.headers["Cache-Control"] = CACHE_CONTROL
    # A publicly cacheable response must not carry a Set-Cookie: the session
    # middleware mints the cookie on a visitor's next request instead.
    request.state.session_is_new = False
    fresh = _fresh_snapshot()
    if fresh is not None:
        return fresh
    with _refresh_lock:
        # A caller that waited here reuses the snapshot the previous holder built.
        fresh = _fresh_snapshot()
        if fresh is not None:
            return fresh
        snapshot = build_status()
        with _lock:
            _cached = (time.monotonic(), snapshot)
        return snapshot


def _fresh_snapshot() -> StatusOut | None:
    with _lock:
        if _cached is not None and time.monotonic() - _cached[0] < CACHE_SECONDS:
            return _cached[1]
    return None
