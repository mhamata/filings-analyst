"""Dated agency release snapshots, without forecasts or inferred release dates."""
from fastapi import APIRouter, Query

from api.economic_release_schemas import EconomicReleasesOut, ReleaseFamily
from api.services.economic_releases import economic_releases_view

router = APIRouter(prefix="/api/calendar/economic", tags=["calendar"])


@router.get("/releases", response_model=EconomicReleasesOut)
def economic_releases(family: ReleaseFamily = Query(default="gdp")) -> EconomicReleasesOut:
    return economic_releases_view(family)
