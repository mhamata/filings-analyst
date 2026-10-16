"""Shared plumbing for the public market-data windows: the bounded reader,
the last-good cache and the one-line provenance states. No network."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
import requests

from api import runtime
from api.services import public_cache, public_data, public_source
from api.services.public_cache import LastGoodCache
from api.services.public_source import SourceError

# Reader


class FakeResponse:
    def __init__(self, status_code: int = 200, chunks: list[bytes] | None = None) -> None:
        self.status_code = status_code
        self.chunks = chunks if chunks is not None else [b"ok"]
        self.headers = {"Content-Type": "text/csv"}
        self.consumed = 0

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc) -> None:
        return None

    def iter_content(self, size: int):
        for chunk in self.chunks:
            self.consumed += 1
            yield chunk


def fake_get(response: FakeResponse, calls: list[dict] | None = None):
    def get(url, **kwargs):
        if calls is not None:
            calls.append({"url": url, **kwargs})
        return response
    return get


def test_reader_refuses_a_non_200_answer_naming_the_feed_and_status(monkeypatch):
    monkeypatch.setattr(public_source.requests, "get", fake_get(FakeResponse(status_code=503)))
    with pytest.raises(SourceError) as caught:
        public_source.read("test", "Treasury feed", "https://example.test/data.csv")
    assert "Treasury feed" in str(caught.value) and "503" in str(caught.value)


def test_reader_stops_once_the_answer_passes_max_bytes(monkeypatch):
    response = FakeResponse(chunks=[b"x" * 8, b"x" * 8, b"x" * 8])
    monkeypatch.setattr(public_source.requests, "get", fake_get(response))
    with pytest.raises(SourceError, match="exceeded the download limit"):
        public_source.read("test", "Treasury feed", "https://example.test/data.csv", max_bytes=10)
    assert response.consumed == 2


def test_reader_returns_the_body_and_content_type_within_the_limits(monkeypatch):
    monkeypatch.setattr(public_source.requests, "get", fake_get(FakeResponse(chunks=[b"a,b\n", b"1,2\n"])))
    fetched = public_source.read("test", "Treasury feed", "https://example.test/data.csv")
    assert (fetched.body, fetched.content_type) == (b"a,b\n1,2\n", "text/csv")


def test_reader_never_puts_a_query_string_secret_in_its_error(monkeypatch):
    def get(url, **kwargs):
        raise requests.ConnectionError("Max retries exceeded with url: /data?api_key=SECRET (Caused by ...)")
    monkeypatch.setattr(public_source.requests, "get", get)
    with pytest.raises(SourceError) as caught:
        public_source.read("test", "BLS feed", "https://example.test/data", params={"api_key": "SECRET"})
    assert "SECRET" not in str(caught.value)


def test_reader_disables_redirects(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(public_source.requests, "get", fake_get(FakeResponse(), calls))
    public_source.read("test", "Treasury feed", "https://example.test/data.csv")
    assert calls[0]["allow_redirects"] is False


def test_reader_sets_connect_and_read_timeouts(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(public_source.requests, "get", fake_get(FakeResponse(), calls))
    public_source.read("test", "Treasury feed", "https://example.test/data.csv", deadline=5)
    assert calls[0]["timeout"] == (3, 5)


def test_reader_waits_at_most_eight_seconds_for_the_next_bytes_by_default(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(public_source.requests, "get", fake_get(FakeResponse(), calls))
    public_source.read("test", "Treasury feed", "https://example.test/data.csv", deadline=20)
    assert calls[0]["timeout"] == (3, 8.0)


def test_a_caller_may_allow_a_longer_read_timeout_within_its_deadline(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(public_source.requests, "get", fake_get(FakeResponse(), calls))
    public_source.read("test", "EIA feed", "https://example.test/page.htm", deadline=20, read_timeout=15)
    assert calls[0]["timeout"] == (3, 15)


# Last-good cache


class Clock:
    def __init__(self) -> None:
        self.moment = 1_000.0

    def __call__(self) -> float:
        return self.moment


class Loader:
    """Counts calls; returns ``value`` or raises when ``failing``."""

    def __init__(self, value: str = "v1") -> None:
        self.value, self.failing, self.calls = value, False, 0

    def __call__(self) -> str:
        self.calls += 1
        if self.failing:
            raise SourceError("feed down")
        return self.value


@pytest.fixture
def cache_parts():
    return LastGoodCache(ttl=10, max_age=100, retry_after=5), Clock(), Loader()


def test_cache_serves_a_fresh_value_within_ttl_without_reloading(cache_parts):
    cache, clock, load = cache_parts
    cache.get("k", load, now=clock)
    clock.moment += 9
    outcome = cache.get("k", load, now=clock)
    assert (outcome.value, outcome.stale, load.calls) == ("v1", False, 1)


def test_cache_serves_the_old_value_as_stale_with_the_error_after_ttl_when_the_load_fails(cache_parts):
    cache, clock, load = cache_parts
    cache.get("k", load, now=clock)
    clock.moment += 20
    load.failing = True
    outcome = cache.get("k", load, now=clock)
    assert (outcome.value, outcome.stale, outcome.error) == ("v1", True, "feed down")


def test_cache_withdraws_the_value_after_max_age_and_keeps_it_only_as_expired(cache_parts):
    cache, clock, load = cache_parts
    cache.get("k", load, now=clock)
    clock.moment += 150
    load.failing = True
    outcome = cache.get("k", load, now=clock)
    assert (outcome.value, outcome.stale, outcome.expired, outcome.error) == (None, False, "v1", "feed down")


def test_cache_does_not_retry_a_recent_failure_until_retry_after(cache_parts):
    cache, clock, load = cache_parts
    cache.get("k", load, now=clock)
    load.failing = True
    clock.moment += 20
    cache.get("k", load, now=clock)  # fails: second call
    clock.moment += 4
    cache.get("k", load, now=clock)  # within retry_after: no call
    assert load.calls == 2


def test_cache_retries_a_failure_once_retry_after_has_passed(cache_parts):
    cache, clock, load = cache_parts
    cache.get("k", load, now=clock)
    load.failing = True
    clock.moment += 20
    cache.get("k", load, now=clock)
    clock.moment += 6
    cache.get("k", load, now=clock)
    assert load.calls == 3


def test_clear_all_forgets_every_cached_value(cache_parts):
    cache, clock, load = cache_parts
    cache.get("k", load, now=clock)
    public_cache.clear_all()
    cache.get("k", load, now=clock)
    assert load.calls == 2


# Provenance


def _provenance(**kwargs):
    defaults = dict(label="Treasury feed", units="%", as_of=date(2026, 10, 15),
                    retrieved_at=datetime(2026, 10, 16, tzinfo=timezone.utc), today=date(2026, 10, 16))
    return public_data.provenance([], **{**defaults, **kwargs})


def test_demo_provenance_says_it_is_a_recorded_sample(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: True)
    block = _provenance()
    assert block.message == "DEMO · recorded 2026-10-16 sample, not current data"


def test_demo_provenance_is_marked_synthetic(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: True)
    assert _provenance().is_synthetic is True


def test_withdrawn_provenance_names_the_last_good_date(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    block = _provenance(as_of=None, withdrawn_as_of=date(2026, 10, 10))
    assert block.message == "Treasury feed unavailable · last good 2026-10-10"


def test_withdrawn_provenance_is_unavailable(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    block = _provenance(as_of=None, withdrawn_as_of=date(2026, 10, 10))
    assert block.availability is runtime.Availability.UNAVAILABLE


def test_stale_provenance_is_degraded_and_labelled_stale(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    block = _provenance(stale=True, error="Treasury feed unavailable (HTTP 503)")
    assert (block.availability, block.stale, block.message.startswith("Stale ·")) == (
        runtime.Availability.DEGRADED, True, True)


def test_a_quiet_publisher_is_degraded_with_a_no_new_data_line(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    block = _provenance(as_of=date(2026, 10, 1), quiet_after_days=6)
    assert (block.availability, block.message) == (
        runtime.Availability.DEGRADED, "No new Treasury feed data since 2026-10-01")


def test_a_publisher_within_its_quiet_window_stays_healthy(monkeypatch):
    monkeypatch.setattr(public_data, "is_demo", lambda: False)
    block = _provenance(as_of=date(2026, 10, 12), quiet_after_days=6)
    assert block.availability is runtime.Availability.HEALTHY
