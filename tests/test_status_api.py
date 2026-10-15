"""GET /api/status: public, cacheable, and unmeasured stays unmeasured (M5)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import deps, runtime
from api.routes import status as status_route
from api.status_schemas import COMPONENT_ORDER
from fa.alerts import slo

NOW = datetime(2026, 10, 15, 18, 0, tzinfo=timezone.utc)


def live_status() -> runtime.RuntimeStatus:
    return runtime.RuntimeStatus(runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY,
                                 "LIVE · XBRL", "ready", False)


class FakeResult:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.row


class FakeCorpus:
    """Answers the ping, the watcher query and the freshness query."""

    def __init__(self, watcher_finished=None, freshness_rows=()):
        self.watcher_finished = watcher_finished
        self.freshness_rows = list(freshness_rows)

    def execute(self, sql, params=None):
        if "watcher_runs" in sql:
            return FakeResult((self.watcher_finished,))
        if "from filings" in sql:
            return FakeResult(self.freshness_rows)
        return FakeResult((1,))

    def close(self):
        pass


def failing():
    raise RuntimeError("no database")


@pytest.fixture
def client(monkeypatch):
    status_route.reset_cache()
    app = FastAPI()
    app.include_router(status_route.router)
    monkeypatch.setattr(deps, "_backend", None)
    monkeypatch.setattr(deps, "_loaded", True)
    with TestClient(app) as test_client:
        yield test_client
    status_route.reset_cache()


@pytest.fixture
def demo(monkeypatch, client):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setattr(status_route, "work_connect", failing)
    return client


@pytest.fixture
def live(monkeypatch, client):
    monkeypatch.setattr(runtime, "runtime_status", live_status)
    monkeypatch.setattr(status_route, "work_connect", failing)
    return client


def test_status_needs_no_session(demo):
    assert demo.get("/api/status").status_code == 200


def test_status_is_cacheable_for_thirty_seconds(demo):
    assert demo.get("/api/status").headers["cache-control"] == "public, max-age=30"


def test_status_sets_no_session_cookie(demo):
    assert "set-cookie" not in demo.get("/api/status").headers


def test_every_component_is_reported_in_order(demo):
    assert list(demo.get("/api/status").json()["components"]) == list(COMPONENT_ORDER)


def test_every_component_has_the_contract_fields(demo):
    components = demo.get("/api/status").json()["components"].values()
    assert all(set(c) == {"state", "measured_at", "value", "target", "detail"} for c in components)


def test_api_availability_stays_unmeasured_without_an_external_probe(demo):
    availability = demo.get("/api/status").json()["components"]["api_availability"]
    assert (availability["state"], availability["value"], availability["target"]) == (
        "unmeasured", "unmeasured", "99.5% monthly")


def test_unmeasured_components_never_carry_a_number(demo):
    components = demo.get("/api/status").json()["components"].values()
    assert all(c["value"] == "unmeasured" and c["measured_at"] is None
               for c in components if c["state"] in ("unmeasured", "unavailable"))


def test_demo_mode_reads_no_database(demo, monkeypatch):
    monkeypatch.setattr(status_route, "corpus_connect", failing)
    assert demo.get("/api/status").json()["components"]["database"]["state"] == "unmeasured"


def test_an_unreadable_alert_store_is_unavailable_not_ok(demo):
    assert demo.get("/api/status").json()["components"]["alert_evaluator"]["state"] == "unavailable"


def test_unavailable_parts_make_the_overall_state_degraded(demo):
    assert demo.get("/api/status").json()["overall"] == "degraded"


def test_a_failed_database_ping_is_unavailable(live, monkeypatch):
    monkeypatch.setattr(status_route, "corpus_connect", failing)
    assert live.get("/api/status").json()["components"]["database"]["state"] == "unavailable"


def test_a_reachable_database_reports_its_ping(live, monkeypatch):
    monkeypatch.setattr(status_route, "corpus_connect", lambda: FakeCorpus())
    database = live.get("/api/status").json()["components"]["database"]
    assert (database["state"], "ping_ms" in database["value"]) == ("ok", True)


def test_no_measured_ingestion_leaves_freshness_unmeasured(live, monkeypatch):
    monkeypatch.setattr(status_route, "corpus_connect", lambda: FakeCorpus())
    assert live.get("/api/status").json()["components"]["freshness_8k"]["value"] == "unmeasured"


def test_freshness_reports_p95_against_the_8k_target(live, monkeypatch):
    accepted = datetime.now(timezone.utc) - timedelta(hours=2)
    rows = [("8-K", accepted, accepted + timedelta(minutes=minutes)) for minutes in (10, 20, 90)]
    monkeypatch.setattr(status_route, "corpus_connect", lambda: FakeCorpus(freshness_rows=rows))
    freshness = live.get("/api/status").json()["components"]["freshness_8k"]
    assert (freshness["state"], freshness["value"]["p95_minutes"], freshness["target"]["p95_minutes"]) == (
        "breached", 90.0, 60)


def test_a_watcher_that_never_finished_is_unmeasured(live, monkeypatch):
    monkeypatch.setattr(status_route, "corpus_connect", lambda: FakeCorpus())
    assert live.get("/api/status").json()["components"]["watcher"]["state"] == "unmeasured"


def test_a_stale_watcher_is_breached(live, monkeypatch):
    stale = datetime.now(timezone.utc) - timedelta(hours=3)
    monkeypatch.setattr(status_route, "corpus_connect", lambda: FakeCorpus(watcher_finished=stale))
    assert live.get("/api/status").json()["components"]["watcher"]["state"] == "breached"


def test_answer_capacity_is_unmeasured_until_the_backend_loads(demo):
    assert demo.get("/api/status").json()["components"]["answer_capacity"]["state"] == "unmeasured"


def test_answer_capacity_reports_free_slots(demo, monkeypatch):
    backend = SimpleNamespace(_answer_slots=SimpleNamespace(_value=3),
                              settings=SimpleNamespace(answer_max_concurrency=4))
    monkeypatch.setattr(deps, "_backend", backend)
    capacity = demo.get("/api/status").json()["components"]["answer_capacity"]
    assert capacity["value"] == {"available_slots": 3, "max_concurrency": 4}


def test_no_free_answer_slot_is_saturated(demo, monkeypatch):
    backend = SimpleNamespace(_answer_slots=SimpleNamespace(_value=0),
                              settings=SimpleNamespace(answer_max_concurrency=4))
    monkeypatch.setattr(deps, "_backend", backend)
    assert demo.get("/api/status").json()["components"]["answer_capacity"]["state"] == "saturated"


def test_the_snapshot_is_reused_within_thirty_seconds(demo, monkeypatch):
    first = demo.get("/api/status").json()["generated_at"]
    monkeypatch.setenv("APP_MODE", "live")
    assert demo.get("/api/status").json()["generated_at"] == first


def test_delivery_p95_without_shown_events_is_unmeasured():
    summary = slo.summarize([])
    assert slo.p95_component(summary, 2.0, NOW, "created to shown")["state"] == "unmeasured"


def test_delivery_p95_over_target_is_breached():
    summary = slo.summarize([(NOW, NOW + timedelta(minutes=m)) for m in (1, 1, 15)])
    assert slo.p95_component(summary, 10.0, NOW, "accepted to created")["state"] == "breached"


def test_a_negative_duration_is_unmeasured():
    assert slo.summarize([(NOW, NOW - timedelta(minutes=1))]).unmeasured == 1


def test_a_timezone_free_time_is_unmeasured():
    assert slo.summarize([(NOW.replace(tzinfo=None), NOW)]).unmeasured == 1


def test_concurrent_requests_after_expiry_build_the_snapshot_once(monkeypatch):
    """S3 security review finding 3: one rebuild at a time; the others reuse it."""
    import threading
    import time as clock

    status_route.reset_cache()
    builds: list[int] = []

    def slow_build(now=None):
        builds.append(1)
        clock.sleep(0.05)
        return status_route.StatusOut(generated_at=NOW.isoformat(), mode="demo", overall="ok", components={})

    monkeypatch.setattr(status_route, "build_status", slow_build)
    barrier = threading.Barrier(8)
    results: list[object] = []

    def call():
        barrier.wait()
        results.append(status_route.service_status(SimpleNamespace(state=SimpleNamespace()),
                                                   SimpleNamespace(headers={})))

    threads = [threading.Thread(target=call) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    status_route.reset_cache()
    assert (len(builds), len(results)) == (1, 8)


def test_the_alert_probe_returns_its_pooled_connection(demo, monkeypatch):
    returned: list[bool] = []

    class PooledWork:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            returned.append(True)
            return False

        def execute(self, sql, params=None):
            raise RuntimeError("no alert tables")

    monkeypatch.setattr(status_route, "work_connect", PooledWork)
    demo.get("/api/status")
    assert returned == [True]
