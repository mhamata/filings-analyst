"""One research-account journey through the API on the disposable Postgres (W1, W2)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import session
from api.main import create_app
from api.routes import work
from fa.user_work.postgres import PostgresWorkStore
from fa.user_work.schema import apply_work_schema

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.integration
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "user_work"
CSRF = {"X-Requested-With": "filings-analyst"}


@pytest.fixture
def app():
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    if urlparse(TEST_DATABASE_URL).path.removeprefix("/") != "filings_analyst_test":
        pytest.fail("Work-store integration tests require a database named filings_analyst_test")
    with psycopg.connect(TEST_DATABASE_URL) as connection:
        apply_work_schema(connection)
    work.configure_store(PostgresWorkStore(TEST_DATABASE_URL, pooled=False))
    for limiter in (session.write_limiter, work.link_session_limiter, work.link_address_limiter):
        limiter.clear()
    yield create_app()
    work.configure_store(None)


def _version(name: str) -> dict:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    value = json.loads(text)
    return {"record_id": value["id"], "kind": "investigation_version", "subject": value["ticker"],
            "lineage_id": value["investigationId"], "parent_ids": value["parentVersionIds"],
            "schema_version": value["schemaVersion"], "client_created_at": value["createdAt"], "body": text}


def test_save_link_restore_export_and_delete_on_postgres(app):
    first = TestClient(app)
    key = first.post("/api/work/owner", headers=CSRF).json()["recovery_key"]
    saved = [first.post("/api/work/records", json=_version(name), headers=CSRF).json()
             for name in ("investigation-v1.json", "investigation-v2.json")]
    second = TestClient(app)
    assert second.post("/api/work/owner/link", json={"recovery_key": key}, headers=CSRF).status_code == 204
    envelope = second.get("/api/work/export/investigations", params={"ids": _version("investigation-v1.json")["lineage_id"]})
    restored = {item["record"]["id"]: hashlib.sha256(json.dumps(item["record"], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
                for item in envelope.json()["records"]}
    assert restored == {item["record_id"]: item["sha256"] for item in saved}
    memo = second.get(f"/api/work/records/{saved[1]['record_id']}/export", params={"format": "md", "audience": "client"})
    assert memo.headers["x-export-lint"].startswith("pass")
    deleted = second.request("DELETE", "/api/work/owner", json={"confirm": "delete all my saved research"}, headers=CSRF)
    assert (deleted.json(), first.get("/api/work/records").status_code) == ({"deleted_records": 2}, 401)
