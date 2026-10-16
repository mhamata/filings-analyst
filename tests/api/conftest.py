"""Shared fixtures for the write side: a demo client, a live client whose
backend is whatever the test installs, a fake pipeline that fires the
callbacks the graph fires, and a parser for the event-stream body.

Starlette's TestClient buffers a streamed body before handing it back, so
frame order is asserted on the whole text and a client disconnect is
exercised on the async generator directly.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from api import deps, runtime, session
from api.main import app
from api.services import console, documents, financials, ingest as ingest_service, keys, public_cache

# Contract mode: the same tests against a running server.
#
# FA_API_BASE_URL=http://127.0.0.1:8530 (or --base-url when this directory is
# given on the command line) runs only the tests listed in contract_base_url.txt,
# each through a real HTTP client against that server instead of in process.
# FA_API_CONTRACT_ONLY=1 selects the same list in process, so the runs compare
# like for like. scripts/run_api_contract.py drives all three (in process, uvicorn,
# gateway). Test bodies and assertions are untouched; only the client changes.
CONTRACT_LIST = Path(__file__).with_name("contract_base_url.txt")
_remote = {"url": None}


def pytest_addoption(parser):
    parser.addoption("--base-url", action="store", default=None,
                     help="run the contract subset against a running server (same as FA_API_BASE_URL)")


def pytest_configure(config):
    url = config.getoption("--base-url", default=None) or os.environ.get("FA_API_BASE_URL") or None
    if url:
        _remote["url"] = url.rstrip("/")
        # Test modules import TestClient after this conftest loads, so the
        # module fixtures that build the full demo app get a remote client too.
        import fastapi.testclient
        import starlette.testclient
        fastapi.testclient.TestClient = RemoteClient
        starlette.testclient.TestClient = RemoteClient


def contract_mode() -> bool:
    return bool(_remote["url"]) or os.environ.get("FA_API_CONTRACT_ONLY") == "1"


def contract_ids() -> set[str]:
    lines = CONTRACT_LIST.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")}


def pytest_collection_modifyitems(config, items):
    if not contract_mode():
        return
    wanted = contract_ids()
    selected = [item for item in items if item.nodeid.split("[")[0] in wanted]
    deselected = [item for item in items if item.nodeid.split("[")[0] not in wanted]
    collected_files = {item.nodeid.split("::")[0] for item in items}
    found = {item.nodeid.split("[")[0] for item in selected}
    stale = sorted(test for test in wanted if test.split("::")[0] in collected_files and test not in found)
    if stale:
        raise pytest.UsageError("contract_base_url.txt names tests that no longer exist: " + ", ".join(stale))
    if deselected:
        config.hook.pytest_deselected(items=deselected)
    items[:] = selected


class RemoteClient(httpx.Client):
    """Stands in for TestClient: the same call surface over a real socket to the
    contract server. The app argument and TestClient-only options are ignored."""

    __test__ = False  # imported into test modules under the name TestClient

    def __init__(self, app: Any = None, base_url: str = "", raise_server_exceptions: bool = True,
                 root_path: str = "", backend: str = "asyncio", backend_options: Any = None,
                 cookies: Any = None, headers: Any = None, follow_redirects: bool = True,
                 client: Any = None, **_ignored: Any) -> None:
        super().__init__(base_url=_remote["url"], cookies=cookies, headers=headers,
                         follow_redirects=follow_redirects, timeout=60.0, trust_env=False)


def _client_for(application: Any):
    return RemoteClient() if _remote["url"] else TestClient(application)


CSRF = {"X-Requested-With": "filings-analyst"}
CONVERSATION = "conv-12345678"
DIRECTORY = {
    "AAPL": {"cik": 320193, "name": "Apple Inc."},
    "HOOD": {"cik": 1783879, "name": "Robinhood Markets, Inc."},
    "MSFT": {"cik": 789019, "name": "Microsoft Corporation"},
}


def live_status() -> runtime.RuntimeStatus:
    return runtime.RuntimeStatus(
        runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY,
        "LIVE · XBRL", "ready", False)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _fresh_state():
    """The quota, the budgets, the limiters and the caches are process singletons."""
    _clear_singletons()
    yield
    _clear_singletons()


def _clear_singletons() -> None:
    session.quota.clear()
    session.free_retries.clear()
    session.query_owners.clear()
    session.write_limiter.clear()
    keys.limiter.clear()
    keys.global_limiter.clear()
    ingest_service.slots.clear()
    console.clear_caches()
    public_cache.clear_all()
    financials.clear_caches()
    documents.clear_caches()
    deps.reset()


@pytest.fixture
def demo_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.delenv("ALLOW_PUBLIC_INGEST", raising=False)
    with _client_for(app) as client:
        client.get("/api/health/live")  # the SPA's first request mints the session cookie
        yield client


@pytest.fixture
def live(monkeypatch):
    """Live mode with an operator key and no network: the directory is a
    small dict and the backend is installed by the test. Returns the
    installer so a test can hand over its fake."""
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-operator-key-for-tests-000000")
    monkeypatch.delenv("REQUIRE_USER_KEY", raising=False)
    monkeypatch.delenv("SESSION_QUESTION_LIMIT", raising=False)
    monkeypatch.setenv("WEB_ENRICH", "0")
    monkeypatch.setattr(runtime, "runtime_status", live_status)
    monkeypatch.setattr(console, "directory", lambda: dict(DIRECTORY))

    def install(backend: Any) -> Any:
        monkeypatch.setattr(deps, "_backend", backend)
        monkeypatch.setattr(deps, "_loaded", True)
        return backend

    return install


@pytest.fixture
def live_client(live):
    with TestClient(app) as client:
        client.get("/api/health/live")  # the SPA's first request mints the session cookie
        yield client


class FakeAnswerBackend:
    """Stands in for ``fa.pipeline.answer``: replays a script of callbacks
    on the thread it runs on, waits for ``release`` (set by default), then
    returns ``final`` or raises ``error``."""

    def __init__(self, final: dict, *, script: list[tuple[str, Any]] | None = None,
                 error: Exception | None = None) -> None:
        self.final = final
        self.script = script or []
        self.error = error
        self.calls: list[dict] = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.completed = threading.Event()

    def answer(self, question: str, **kwargs: Any) -> dict:
        self.started.set()
        self.calls.append({"question": question, **kwargs})
        for kind, payload in self.script:
            if kind == "sleep":
                time.sleep(payload)
                continue
            kwargs[f"on_{kind}"](payload)
        self.release.wait(5)
        self.completed.set()
        if self.error is not None:
            raise self.error
        return dict(self.final)


def parse_frames(text: str) -> list[tuple[str, Any]]:
    """``(event, data)`` per frame, ``("keepalive", None)`` for a comment."""
    frames: list[tuple[str, Any]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        if block.startswith(":"):
            frames.append(("keepalive", None))
            continue
        event, data = None, None
        for line in block.split("\n"):
            if line.startswith("event: "):
                event = line[len("event: "):]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: "):])
        frames.append((event, data))
    return frames


def stream_text(client: TestClient, path: str, body: Any = None,
                headers: dict[str, str] | None = None) -> tuple[int, str]:
    """POST and read the whole event stream."""
    with client.stream("POST", path, json=body, headers={**CSRF, **(headers or {})}) as response:
        return response.status_code, "".join(response.iter_text())


def ask(client: TestClient, question: str = "What was Apple's revenue last quarter?",
        headers: dict[str, str] | None = None, **fields: Any) -> list[tuple[str, Any]]:
    body = {"question": question, "conversation_id": CONVERSATION, **fields}
    status, text = stream_text(client, "/api/answers", body, headers)
    assert status == 200, text
    return parse_frames(text)


def session_id_of(client: TestClient) -> str:
    """The session the client's cookie names; a GET mints it when absent."""
    token = client.cookies.get(session.SESSION_COOKIE)
    if not token:
        client.get("/api/runtime")
        token = client.cookies.get(session.SESSION_COOKIE)
    session_id = session.parse_token(token)
    assert session_id, "the client holds no valid session cookie"
    return session_id


def own_query(client: TestClient, query_id: int) -> None:
    """Register ``query_id`` as asked by the client's session."""
    session.query_owners.remember(session_id_of(client), query_id)


def events_of(frames: list[tuple[str, Any]]) -> list[str]:
    return [event for event, _data in frames if event != "keepalive"]


def only(frames: list[tuple[str, Any]], event: str) -> list[Any]:
    return [data for name, data in frames if name == event]
