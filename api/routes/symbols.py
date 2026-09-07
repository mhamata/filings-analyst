"""The ticker directory for the client-side symbol search.

About 10,000 rows in live mode, so the response is cacheable for a day and
answers ``If-None-Match`` with 304; the client fetches it once per session.
"""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from api.services import console

router = APIRouter(prefix="/api", tags=["symbols"])


@router.get("/symbols", response_model=list[list[str]])
def symbols(request: Request) -> Response:
    rows = console.symbol_rows()
    body = json.dumps(rows, separators=(",", ":")).encode("utf-8")
    etag = '"' + hashlib.sha1(body).hexdigest()[:16] + '"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=86400"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return JSONResponse(content=rows, headers=headers)
