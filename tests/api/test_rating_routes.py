"""Ratings: validation with the pipeline's own words, nothing saved in demo
mode, and the backend's answer relayed as ``{saved}``."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.api.conftest import CSRF, own_query

RATING = "/api/answers/77/rating"
BACKGROUND = "/api/answers/77/background-rating"


def test_a_rating_value_must_be_one_or_minus_one(demo_client):
    assert demo_client.post(RATING, json={"value": 0}, headers=CSRF).status_code == 422
    assert demo_client.post(RATING, json={"value": 2}, headers=CSRF).status_code == 422
    assert demo_client.post(BACKGROUND, json={"value": 0}, headers=CSRF).status_code == 422


def test_an_unknown_reason_is_a_400_with_the_pipeline_message(demo_client):
    response = demo_client.post(RATING, json={"value": -1, "reason": "vibes"}, headers=CSRF)

    assert response.status_code == 400
    assert response.json() == {"error": {"code": "invalid_rating", "message": "unsupported rating reason"}}


def test_a_comment_over_the_cap_is_a_400_naming_the_cap(demo_client):
    response = demo_client.post(RATING, json={"value": -1, "reason": "unclear", "comment": "x" * 1001},
                                headers=CSRF)

    assert response.status_code == 400
    assert response.json()["error"]["message"] == "rating comments are limited to 1,000 characters"


def test_demo_mode_saves_nothing(demo_client):
    own_query(demo_client, 77)
    assert demo_client.post(RATING, json={"value": -1, "reason": "unclear"}, headers=CSRF).json() == {"saved": False}
    assert demo_client.post(RATING, json={"value": 1}, headers=CSRF).json() == {"saved": False}
    assert demo_client.post(BACKGROUND, json={"value": 1}, headers=CSRF).json() == {"saved": False}


def test_live_ratings_reach_the_backend_normalized(live, live_client):
    own_query(live_client, 77)
    calls = []

    def rate(query_id, value, *, reason=None, comment=None):
        calls.append((query_id, value, reason, comment))
        return True

    live(SimpleNamespace(rate=rate))

    negative = live_client.post(RATING, json={"value": -1, "reason": " Unclear ", "comment": "  too terse "},
                                headers=CSRF)
    positive = live_client.post(RATING, json={"value": 1, "reason": "unclear", "comment": "ignored"},
                                headers=CSRF)

    assert negative.json() == {"saved": True} and positive.json() == {"saved": True}
    assert calls == [(77, -1, "unclear", "too terse"), (77, 1, None, None)]


def test_a_backend_value_error_is_a_400_carrying_its_message(live, live_client):
    own_query(live_client, 77)
    def rate(query_id, value, *, reason=None, comment=None):
        raise ValueError("rating value must be -1 or 1")

    live(SimpleNamespace(rate=rate))

    response = live_client.post(RATING, json={"value": -1}, headers=CSRF)

    assert response.status_code == 400
    assert response.json()["error"] == {"code": "invalid_rating", "message": "rating value must be -1 or 1"}


def test_a_backend_failure_is_not_saved_and_not_an_error(live, live_client):
    own_query(live_client, 77)
    def rate(query_id, value, *, reason=None, comment=None):
        raise RuntimeError("database down")

    live(SimpleNamespace(rate=rate))

    assert live_client.post(RATING, json={"value": 1}, headers=CSRF).json() == {"saved": False}


def test_background_ratings_are_recorded_live_and_shrugged_off_on_failure(live, live_client):
    own_query(live_client, 77)
    recorded = []
    live(SimpleNamespace(record_background_rating=lambda query_id, value: recorded.append((query_id, value))))
    assert live_client.post(BACKGROUND, json={"value": -1}, headers=CSRF).json() == {"saved": True}
    assert recorded == [(77, -1)]

    def failing(query_id, value):
        raise RuntimeError("database down")

    live(SimpleNamespace(record_background_rating=failing))
    assert live_client.post(BACKGROUND, json={"value": 1}, headers=CSRF).json() == {"saved": False}


@pytest.mark.parametrize("path", [RATING, BACKGROUND])
def test_ratings_need_the_csrf_header(demo_client, path):
    response = demo_client.post(path, json={"value": 1})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf"
