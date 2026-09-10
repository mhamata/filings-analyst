"""Dated agency release snapshots, without forecasts or inferred release dates."""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Response
from pydantic import BaseModel, ConfigDict

from api.economic_release_schemas import EconomicReleasesOut, ReleaseFamily
from api.services.economic_releases import economic_releases_view
from api.economic_source_schemas import EconomicSourceCapture, EconomicSourceView
from api.services.economic_source_archive import (
    EconomicSourceArchiveError, EconomicSourceArchiveIntegrityError, EconomicSourceArchiveNotFound,
)
from api.services.economic_source_retention import economic_source_archive

router = APIRouter(prefix="/api/calendar/economic", tags=["calendar"])


@router.get("/releases", response_model=EconomicReleasesOut)
def economic_releases(family: ReleaseFamily = Query(default="gdp")) -> EconomicReleasesOut:
    return economic_releases_view(family)


class RetainedEconomicSourceOut(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    capture: EconomicSourceCapture
    view: EconomicSourceView


CaptureIdentity = Annotated[str, Path(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)]


def _retained_source(capture_id: str):
    # Only an immutable local identity is accepted. A missing archive never
    # causes a publisher request or substitutes the URL's current contents.
    try:
        return economic_source_archive().read(capture_id)
    except EconomicSourceArchiveNotFound as error:
        raise HTTPException(404, "This exact original source is not available in the local archive.") from error
    except EconomicSourceArchiveIntegrityError as error:
        raise HTTPException(409, "This original source's integrity could not be confirmed.") from error
    except EconomicSourceArchiveError as error:
        raise HTTPException(503, "The local original-source archive is unavailable. Retry this exact source later.") from error


@router.get("/sources/{capture_id}", response_model=RetainedEconomicSourceOut)
def retained_economic_source(capture_id: CaptureIdentity, response: Response) -> RetainedEconomicSourceOut:
    retained = _retained_source(capture_id)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, no-store"
    return RetainedEconomicSourceOut(capture=retained.capture, view=retained.view)


@router.get("/sources/{capture_id}/original", response_class=Response, responses={
    200: {"description": "Exact retained original file", "content": {
        "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
    }},
})
def download_economic_source(capture_id: CaptureIdentity) -> Response:
    retained = _retained_source(capture_id)
    extension = {"pdf": "pdf", "html": "html", "feed": "xml"}[retained.capture.media_type]
    # Original HTML is a download, never an executable application-origin page.
    return Response(content=retained.source_bytes, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="economic-source-{capture_id}.{extension}"',
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "X-Content-Type-Options": "nosniff",
        "X-Content-SHA256": retained.capture.body_sha256,
        "ETag": f'"{retained.capture.body_sha256}"',
        "Cache-Control": "private, no-store",
    })
