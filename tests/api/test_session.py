"""Cookie sessions are minted once, CSRF gates writes, and the quota refunds honestly."""
from __future__ import annotations

import pytest
import anyio
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from api import session


def _app() -> FastAPI:
    app = FastAPI()
    app.middleware("http")(session.session_middleware)

    @app.get("/whoami")
    def whoami(identity: session.Identity = Depends(session.current_identity)) -> dict:
        return {"session_id": identity.session_id, "plan": identity.plan}

    @app.post("/write", dependencies=[Depends(session.require_csrf)])
    def write() -> dict:
        return {"ok": True}

    return app


def test_first_visit_sets_a_httponly_lax_cookie_and_reuses_it():
    client = TestClient(_app())
    first = client.get("/whoami")
    cookie = first.headers["set-cookie"]
    assert "fa_session=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie.replace("Lax", "lax")
    assert "Secure" not in cookie  # plain http in tests and development
    session_id = first.json()["session_id"]
    assert len(session_id) == 32

    second = client.get("/whoami")
    assert second.json()["session_id"] == session_id
    assert "set-cookie" not in second.headers


def test_forwarded_https_marks_the_cookie_secure():
    client = TestClient(_app())
    response = client.get("/whoami", headers={"x-forwarded-proto": "https"})
    assert "Secure" in response.headers["set-cookie"]


def test_a_forged_cookie_value_is_replaced_not_trusted():
    client = TestClient(_app(), cookies={"fa_session": "not-a-session; DROP TABLE"})
    response = client.get("/whoami")
    assert response.json()["session_id"] != "not-a-session; DROP TABLE"
    assert "fa_session=" in response.headers["set-cookie"]


def test_a_non_ascii_signature_is_rejected_instead_of_raising():
    session_id = "0123456789abcdef0123456789abcdef"
    assert session.parse_token(f"{session_id}.{'é' * 32}") is None


def test_writes_require_the_custom_header():
    client = TestClient(_app())
    assert client.post("/write").status_code == 403
    assert client.post("/write", headers={"X-Requested-With": "filings-analyst"}).status_code == 200


def test_quota_charges_to_the_limit_and_refunds_one_at_a_time():
    store = session.QuotaStore()
    assert store.charge("s1", 2) is True
    assert store.charge("s1", 2) is True
    assert store.charge("s1", 2) is False
    assert store.asked("s1") == 2
    store.refund("s1")
    assert store.asked("s1") == 1
    assert store.charge("s1", 2) is True
    store.refund("s2")
    assert store.asked("s2") == 0


@pytest.mark.parametrize("bad", ["", None, "abc", "g" * 32])
def test_only_well_formed_hex_ids_are_accepted(bad):
    assert session._valid_session_id(bad) is False
    assert session._valid_session_id(session.new_session_id()) is True


def _run_without_response(*, disconnected: bool, error: Exception | None = None):
    """Exercise Starlette's actual middleware boundary when a browser leaves early."""
    messages = []

    async def downstream(scope, receive, send):
        if error:
            raise error
        if disconnected:
            await receive()

    async def receive():
        return {"type": "http.disconnect"} if disconnected else {"type": "http.request", "body": b""}

    async def send(message):
        messages.append(message)

    app = BaseHTTPMiddleware(downstream, dispatch=session.session_middleware)
    scope = {"type": "http", "method": "GET", "path": "/", "headers": [], "scheme": "http", "query_string": b""}
    anyio.run(app, scope, receive, send)
    return messages


def test_a_confirmed_disconnected_reader_can_finish_without_a_response():
    messages = _run_without_response(disconnected=True)
    assert next(message for message in messages if message["type"] == "http.response.start")["status"] == 204


def test_a_connected_route_returning_no_response_still_raises():
    with pytest.raises(RuntimeError, match="No response returned"):
        _run_without_response(disconnected=False)


def test_a_real_route_error_is_not_hidden_by_a_disconnected_browser():
    with pytest.raises(ValueError, match="broken route"):
        _run_without_response(disconnected=True, error=ValueError("broken route"))
