"""The /api/macro routes in demo mode: recorded samples, labelled as such."""
from __future__ import annotations

import pytest

from api.main import app

DEMO_MESSAGE = "DEMO · recorded 2026-10-16 sample, not current data"
ROUTES = [
    "/api/macro/treasury/curve",
    "/api/macro/treasury/auctions",
    "/api/macro/treasury/history/10Y?range=1Y",
    "/api/macro/treasury/history/2s10s?range=MAX",
    "/api/macro/rates",
    "/api/macro/rates/effr/history?range=1Y",
    "/api/macro/rates/cpi/history?range=5Y",
    "/api/macro/fx",
    "/api/macro/fx/history?base=USD&quote=JPY&range=1Y",
    "/api/macro/fx/history?base=EUR&quote=GBP&range=MAX",
    "/api/macro/cot?group=rates",
    "/api/macro/cot?group=grains",
    "/api/macro/cot/history?contract=043602&range=1Y",
    "/api/macro/cot/history?contract=067651&range=MAX",
    "/api/macro/energy",
    "/api/macro/energy/history?series=crude&range=1Y",
    "/api/macro/energy/history?series=production&range=MAX",
]


@pytest.mark.parametrize("path", ROUTES)
def test_every_macro_route_serves_the_recorded_sample_in_demo(demo_client, path):
    response = demo_client.get(path)
    assert response.status_code == 200, response.text
    provenance = response.json()["provenance"]
    assert (provenance["is_synthetic"], provenance["message"]) == (True, DEMO_MESSAGE)


@pytest.mark.parametrize("path", [
    "/api/macro/treasury/history/BAD",
    "/api/macro/fx/history?base=USD&quote=USD",
    "/api/macro/cot?group=crypto",
    "/api/macro/cot/history?contract=999999",
    "/api/macro/energy/history?series=wti",
])
def test_a_refused_series_returns_422_in_the_error_envelope(demo_client, path):
    response = demo_client.get(path)
    assert response.status_code == 422
    assert set(response.json()) == {"error"} and isinstance(response.json()["error"], dict)


def test_the_published_api_has_the_eleven_macro_routes():
    # This FastAPI version nests included routers in app.routes, so the
    # published OpenAPI paths are the complete list.
    assert len([path for path in app.openapi()["paths"] if path.startswith("/api/macro")]) == 11


def test_no_macro_route_names_fred_or_the_fed():
    paths = [path for path in app.openapi()["paths"] if path.startswith("/api/macro")]
    assert [path for path in paths if "fred" in path.lower() or "fed" in path.lower()] == []
