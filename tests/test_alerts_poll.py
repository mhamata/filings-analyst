"""The alert poller survives a lost database: back off, reconnect, continue."""
from __future__ import annotations

import psycopg
import pytest

from fa.alerts import __main__ as cli
from fa.alerts import evaluator
from fa.alerts.evaluator import RunResult
from fa.alerts.settings import AlertSettings

SETTINGS = AlertSettings(enabled=True, work_database_url="postgresql://unused", corpus_database_url="",
                         poll_seconds=60, submissions_seconds=900, feed_forms=("8-K",), cache_dir="/nonexistent")


class Stop:
    """A stop event that records each wait instead of sleeping."""

    def __init__(self):
        self.waits: list[float] = []

    def is_set(self):
        return False

    def wait(self, seconds):
        self.waits.append(seconds)


class Connection:
    closed = broken = False

    def close(self):
        self.closed = True


def test_failed_connects_back_off_doubling_then_recover(monkeypatch):
    attempts = iter([psycopg.OperationalError("down"), psycopg.OperationalError("down"), Connection()])

    def connect():
        value = next(attempts)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(evaluator, "run_once", lambda *a, **k: RunResult(run_id=1))
    monkeypatch.setattr(evaluator, "record_failed_run", lambda work, failure: None)
    stop = Stop()
    assert cli.poll_loop(SETTINGS, client=None, corpus=None, hook=None, stop=stop, max_runs=3, connect=connect) == 3
    assert stop.waits == [5.0, 10.0]


def test_backoff_is_capped_at_sixty_seconds(monkeypatch):
    def connect():
        raise psycopg.OperationalError("down")

    stop = Stop()
    cli.poll_loop(SETTINGS, client=None, corpus=None, hook=None, stop=stop, max_runs=7, connect=connect)
    assert stop.waits == [5.0, 10.0, 20.0, 40.0, 60.0, 60.0]


def test_failures_are_recorded_once_a_connection_is_back(monkeypatch):
    attempts = iter([psycopg.OperationalError("down"), Connection(), Connection()])
    recorded: list[dict] = []

    def connect():
        value = next(attempts)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(evaluator, "run_once", lambda *a, **k: RunResult(run_id=2))
    monkeypatch.setattr(evaluator, "record_failed_run", lambda work, failure: recorded.append(failure))
    cli.poll_loop(SETTINGS, client=None, corpus=None, hook=None, stop=Stop(), max_runs=2, connect=connect)
    assert [(f["error"], f["run_id"]) for f in recorded] == [("OperationalError", None)]


def test_a_lost_connection_inside_a_run_keeps_the_run_id(monkeypatch):
    def lost(*args, **kwargs):
        error = psycopg.OperationalError("the connection is lost")
        error.alert_run_id = 41
        raise error

    recorded: list[dict] = []
    monkeypatch.setattr(evaluator, "run_once", lost)
    monkeypatch.setattr(evaluator, "record_failed_run", lambda work, failure: recorded.append(failure))
    cli.poll_loop(SETTINGS, client=None, corpus=None, hook=None, stop=Stop(), max_runs=2, connect=Connection)
    assert recorded[0]["run_id"] == 41


def test_other_errors_still_stop_the_poller(monkeypatch):
    monkeypatch.setattr(evaluator, "run_once", lambda *a, **k: (_ for _ in ()).throw(ValueError("bug")))
    with pytest.raises(ValueError):
        cli.poll_loop(SETTINGS, client=None, corpus=None, hook=None, stop=Stop(), max_runs=2, connect=Connection)
