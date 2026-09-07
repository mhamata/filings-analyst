"""The console's attention signal: the watcher refreshes only symbols
someone has viewed recently. Best effort; never an error for the page."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from api import deps, runtime, session
from api.schemas import ConsoleViewIn, ConsoleViewOut, ErrorOut

router = APIRouter(prefix="/api/console", tags=["console"],
                   dependencies=[Depends(session.require_csrf)])


@router.post("/view", response_model=ConsoleViewOut, responses={403: {"model": ErrorOut}})
def view(body: ConsoleViewIn) -> ConsoleViewOut:
    backend = deps.backend()
    if not runtime.runtime_status().live_ready or backend is None:
        return ConsoleViewOut(recorded=False)
    try:
        backend.record_console_view(body.ticker)
    except Exception:
        return ConsoleViewOut(recorded=False)
    return ConsoleViewOut(recorded=True)
