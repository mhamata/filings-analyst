"""POST /api/console/view: an attention signal that is recorded live,
skipped in demo mode, and never an error for the page."""
from __future__ import annotations

from types import SimpleNamespace

from tests.api.conftest import CSRF

PATH = "/api/console/view"


def test_demo_mode_records_nothing(demo_client):
    assert demo_client.post(PATH, json={"ticker": "AAPL"}, headers=CSRF).json() == {"recorded": False}


def test_live_views_are_recorded_upper_cased(live, live_client):
    seen = []
    live(SimpleNamespace(record_console_view=seen.append))

    body = live_client.post(PATH, json={"ticker": " aapl "}, headers=CSRF).json()

    assert body == {"recorded": True} and seen == ["AAPL"]


def test_a_backend_failure_is_shrugged_off(live, live_client):
    def failing(ticker):
        raise RuntimeError("database down")

    live(SimpleNamespace(record_console_view=failing))

    assert live_client.post(PATH, json={"ticker": "AAPL"}, headers=CSRF).json() == {"recorded": False}


def test_a_malformed_ticker_is_rejected(demo_client):
    assert demo_client.post(PATH, json={"ticker": ""}, headers=CSRF).status_code == 422
    assert demo_client.post(PATH, json={"ticker": "A" * 13}, headers=CSRF).status_code == 422
    assert demo_client.post(PATH, json={"ticker": "AAPL; drop"}, headers=CSRF).status_code == 422


def test_console_views_need_the_csrf_header(demo_client):
    assert demo_client.post(PATH, json={"ticker": "AAPL"}).status_code == 403
