"""SEC throttling and retry behavior without real network traffic."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import pytest

from fa.edgar_client import EdgarClient, validate_sec_user_agent
from fa.sec_rate_limit import TokenBucket
from api.services import edgar as edgar_live


@dataclass
class FakeClock:
    current: float = 0.0
    sleeps: list[float] = field(default_factory=list)

    def now(self) -> float:
        return self.current

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.current += seconds


class CountingLimiter:
    def __init__(self) -> None:
        self.calls = 0

    def take(self) -> None:
        self.calls += 1


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"", **headers: str) -> None:
        self.status_code = status_code
        self.content = content
        self.headers = headers

    def raise_for_status(self) -> None:
        raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.headers: dict[str, str] = {}
        self.responses = iter(responses)

    def get(self, _url: str, timeout: int) -> FakeResponse:
        assert timeout == 60
        return next(self.responses)


def test_sustained_rate_does_not_credit_wait_time_twice() -> None:
    clock = FakeClock()
    bucket = TokenBucket(
        rate=8.0, capacity=8, clock=clock.now, sleep=clock.sleep
    )

    for _ in range(16):
        bucket.take()

    assert clock.current == pytest.approx(1.0)


def test_concurrent_callers_share_the_same_sustained_budget() -> None:
    clock = FakeClock()
    bucket = TokenBucket(
        rate=8.0, capacity=8, clock=clock.now, sleep=clock.sleep
    )

    with ThreadPoolExecutor(max_workers=16) as executor:
        list(executor.map(lambda _index: bucket.take(), range(16)))

    assert clock.current == pytest.approx(1.0)


def test_clients_share_one_process_wide_limiter(tmp_path) -> None:
    first = EdgarClient(cache_dir=str(tmp_path / "one"))
    second = EdgarClient(cache_dir=str(tmp_path / "two"))

    assert first.bucket is second.bucket


def test_every_retry_acquires_a_rate_limit_token_and_honors_retry_after(tmp_path) -> None:
    limiter = CountingLimiter()
    clock = FakeClock(current=100.0)
    session = FakeSession(
        [FakeResponse(429, **{"Retry-After": "7"}), FakeResponse(200, b"ok")]
    )
    client = EdgarClient(
        cache_dir=str(tmp_path),
        limiter=limiter,
        session=session,  # type: ignore[arg-type]
        sleep=clock.sleep,
        wall_clock=clock.now,
    )

    result = client.get("https://www.sec.gov/test", retries=2)

    assert result == b"ok"
    assert limiter.calls == 2
    assert clock.sleeps == [7.0]


def test_retry_backoff_is_exponential_and_bounded(tmp_path) -> None:
    limiter = CountingLimiter()
    clock = FakeClock()
    responses = [FakeResponse(503) for _ in range(7)] + [FakeResponse(200, b"ok")]
    client = EdgarClient(
        cache_dir=str(tmp_path),
        limiter=limiter,
        session=FakeSession(responses),  # type: ignore[arg-type]
        sleep=clock.sleep,
        wall_clock=clock.now,
    )

    client.get("https://www.sec.gov/backoff", retries=8)

    assert clock.sleeps == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]


def test_user_agent_requires_application_identity_and_contact_email() -> None:
    with pytest.raises(ValueError, match="contact email"):
        validate_sec_user_agent("python-requests")


def test_user_agent_accepts_a_descriptive_contact_string() -> None:
    result = validate_sec_user_agent("Filings Analyst ops@company.test")

    assert result == "Filings Analyst ops@company.test"


def test_ui_sec_reads_delegate_to_the_shared_edgar_client(monkeypatch) -> None:
    class FakeClient:
        def ticker_map(self):
            return {"ACME": {"cik": 42, "name": "Acme Corp"}}

    edgar_live.ticker_directory.clear()
    monkeypatch.setattr(edgar_live, "EdgarClient", FakeClient)

    assert edgar_live.ticker_directory()["ACME"]["cik"] == 42
