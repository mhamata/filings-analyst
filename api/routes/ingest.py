"""Public ingestion of one company, streamed (contract section 6)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header

from api import runtime, session
from api.schemas import ErrorOut, IngestStreamFrame
from api.services import ingest as ingest_service
from api.sse import EventStreamResponse
from api.streaming import SSE_HEADERS

router = APIRouter(prefix="/api/companies", tags=["ingest"],
                   dependencies=[Depends(session.require_csrf)])

STREAM_DESCRIPTION = ("Server-sent events: one status frame, keepalives while the filings are "
                      "fetched and embedded, then done or error.")


@router.post("/{ticker}/ingest", response_class=EventStreamResponse,
             responses={200: {"model": IngestStreamFrame, "description": STREAM_DESCRIPTION},
                        403: {"model": ErrorOut}, 404: {"model": ErrorOut},
                        503: {"model": ErrorOut}})
def ingest(ticker: str,
           api_key: str | None = Header(default=None, alias="X-OpenAI-Key")) -> EventStreamResponse:
    """A plain ``def`` so the directory read (EDGAR on a cold cache) runs
    off the event loop; the stream itself runs on the loop afterwards."""
    symbol = ingest_service.check_gates(ticker)
    backend = runtime.require_live_backend("ingestion")
    key = (api_key or "").strip() or None
    return EventStreamResponse(
        ingest_service.stream(symbol, backend=backend, api_key=key), headers=SSE_HEADERS)
