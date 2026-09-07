"""Cookie sessions are minted once, CSRF gates writes, and the quota refunds honestly."""
from __future__ import annotations

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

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
