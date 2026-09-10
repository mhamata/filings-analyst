"""Provider outages can be retried sooner without increasing healthy-feed traffic."""
from api.services import calendar_cache


def test_successes_are_cached_for_fifteen_minutes_and_failures_for_one(monkeypatch):
    now = [0.0]
    calls = []
    monkeypatch.setattr(calendar_cache.time, "monotonic", lambda: now[0])

    @calendar_cache.cached_calendar_read(lambda result: result["healthy"], maxsize=2)
    def read(healthy):
        calls.append(healthy)
        return {"healthy": healthy}

    read(True)
    read(False)
    now[0] = 61
    read(True)
    read(False)
    now[0] = 901
    read(True)

    assert calls == [True, False, False, True]
