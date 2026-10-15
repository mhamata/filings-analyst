"""The answer's owner-to-payer link is bounded best effort (S3 security review finding 2).

It runs only for a validated answer request, dedupes before starting a thread,
drops the link when both writers are busy, and caps new links per owner per day.
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import deps
from api.main import create_app
from api.routes import alerts, answers, work

CSRF = {"X-Requested-With": "filings-analyst"}
OWNER = uuid.UUID("11111111-2222-4333-8444-555555555555")


class FakeBackend:
    @staticmethod
    def _effective_key(api_key):
        return api_key or "operator-key"

    @staticmethod
    def _operator_key_is_in_use(api_key):
        return not api_key

    @staticmethod
    def _usage_identity(key, *, operator_funded, session_id):
        return f"operator-session:{abs(hash(session_id)):064d}"[:81]


@pytest.fixture(autouse=True)
def durable_looking_store(monkeypatch):
    """A work store that is not the memory store, so the link path is live; writes are recorded, not run."""
    work.configure_store(SimpleNamespace(durable=True))
    monkeypatch.setattr(deps, "_backend", FakeBackend())
    monkeypatch.setattr(deps, "_loaded", True)
    alerts._linked.clear()
    alerts._links_today.clear()
    started: list[tuple] = []

    def record(*args):
        started.append(args[-1])  # the marker (or, before the fix, the conversation id)
        try:
            alerts._link_slots.release()
        except ValueError:
            pass

    monkeypatch.setattr(alerts, "_record_payer", record)
    yield started
    work.configure_store(None)
    alerts._linked.clear()
    alerts._links_today.clear()


def request_with_owner() -> SimpleNamespace:
    return SimpleNamespace(cookies={"fa_owner": work._signer().token(OWNER, 1)})


def wait_for_threads() -> None:
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and thread.daemon:
            thread.join(timeout=1)


def test_a_rejected_answer_request_never_links_a_payer(durable_looking_store, monkeypatch):
    called: list[tuple] = []
    monkeypatch.setattr(answers, "link_answer_payer", lambda *args: called.append(args))
    browser = TestClient(create_app())
    browser.cookies.set("fa_owner", work._signer().token(OWNER, 1))
    response = browser.post("/api/answers", json={"question": "", "conversation_id": "conv-attacker-1"}, headers=CSRF)
    wait_for_threads()
    assert (response.status_code, called, durable_looking_store) == (422, [], [])


def test_one_link_starts_one_writer(durable_looking_store):
    alerts.link_answer_payer(request_with_owner(), "s" * 32, None, "conv-12345678")
    wait_for_threads()
    assert [marker[0] for marker in durable_looking_store] == [str(OWNER)]


def test_a_link_already_recorded_today_starts_no_thread(durable_looking_store, monkeypatch):
    payer = FakeBackend._usage_identity("k", operator_funded=True, session_id=f"{'s' * 32}:conv-12345678")
    alerts._linked.add((str(OWNER), payer, datetime.now(timezone.utc).date().isoformat()))
    monkeypatch.setattr(alerts.threading, "Thread", lambda *a, **k: pytest.fail("a thread was started"))
    alerts.link_answer_payer(request_with_owner(), "s" * 32, None, "conv-12345678")
    assert durable_looking_store == []


def test_a_busy_link_writer_drops_the_link(durable_looking_store):
    for _ in range(alerts.MAX_LINK_WRITERS):
        assert alerts._link_slots.acquire(blocking=False)
    try:
        alerts.link_answer_payer(request_with_owner(), "s" * 32, None, "conv-12345678")
    finally:
        for _ in range(alerts.MAX_LINK_WRITERS):
            alerts._link_slots.release()
    wait_for_threads()
    assert durable_looking_store == []


def test_new_links_are_capped_per_owner_per_day(durable_looking_store, monkeypatch):
    monkeypatch.setattr(alerts, "MAX_LINKS_PER_OWNER_PER_DAY", 3)
    for n in range(5):
        alerts.link_answer_payer(request_with_owner(), "s" * 32, None, f"conv-{n:08d}")
        wait_for_threads()
    assert len(durable_looking_store) == 3


def test_no_owner_cookie_links_nothing(durable_looking_store):
    alerts.link_answer_payer(SimpleNamespace(cookies={}), "s" * 32, None, "conv-12345678")
    assert durable_looking_store == []
