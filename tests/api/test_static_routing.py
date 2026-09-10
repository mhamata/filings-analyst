"""The packaged app preserves API errors and confines browser files to dist."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import main


@pytest.fixture
def static_client(tmp_path, monkeypatch):
    root = tmp_path / "site"
    root.mkdir()
    (root / "index.html").write_text("<html><body>Workspace</body></html>")
    (root / "favicon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    (root / "assets").mkdir()
    (root / "assets" / "app.js").write_text("window.fixture = true;")
    (tmp_path / "outside.txt").write_text("Outside build root")
    (root / "outside.txt").symlink_to(tmp_path / "outside.txt")
    (root / "loop").symlink_to(root / "loop")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main, "STATIC_DIR", Path("site"))
    # No lifespan is needed for static routes, so no database/provider setup.
    return TestClient(main.create_app())


@pytest.mark.parametrize("path", ["/api", "/api/not-a-real-route", "/api/not-a-real-route/child"])
def test_unknown_api_paths_return_json_not_successful_application_html(static_client, path):
    response = static_client.get(path)
    assert (response.status_code, response.headers["content-type"], response.json()) == (
        404, "application/json", {"error": {"code": "not_found", "message": "API route not found."}})


def test_relative_build_roots_serve_their_real_standalone_assets(static_client):
    response = static_client.get("/favicon.svg")
    assert (response.status_code, response.headers["content-type"], response.text) == (
        200, "image/svg+xml", '<svg xmlns="http://www.w3.org/2000/svg"></svg>')


def test_browser_history_paths_still_open_the_workspace(static_client):
    assert static_client.get("/company/AAPL").text == "<html><body>Workspace</body></html>"


def test_a_symlink_cannot_serve_text_outside_the_build_root(static_client):
    assert "Outside build root" not in static_client.get("/outside.txt").text


def test_missing_bundled_assets_remain_missing_instead_of_returning_html(static_client):
    response = static_client.get("/assets/missing.js")
    assert (response.status_code, response.headers["content-type"]) == (404, "application/json")


@pytest.mark.parametrize("path", ["/%00", "/loop"])
def test_invalid_filenames_return_a_missing_resource_without_leaking_paths(static_client, path):
    response = static_client.get(path)
    assert (response.status_code, response.json()) == (
        404, {"error": {"code": "not_found", "message": "Resource not found."}})
