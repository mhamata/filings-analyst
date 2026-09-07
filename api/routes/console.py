"""The console's attention signal: the watcher refreshes only symbols
someone has viewed recently. Best effort; never an error for the page, so
an unknown symbol, a busy session or a backend failure all answer
``recorded: false``."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from api import deps, runtime, session
from api.schemas import ConsoleViewIn, ConsoleViewOut, ErrorOut
from api.services import console

router = APIRouter(prefix="/api/console", tags=["console"],
                   dependencies=[Depends(session.require_csrf)])


@router.post("/view", response_model=ConsoleViewOut, responses={403: {"model": ErrorOut}})
def view(body: ConsoleViewIn,
         identity: session.Identity = Depends(session.current_identity)) -> ConsoleViewOut:
    if not session.write_limiter.allow(identity.session_id):
        return ConsoleViewOut(recorded=False)
    backend = deps.backend()
    if not runtime.runtime_status().live_ready or backend is None:
        return ConsoleViewOut(recorded=False)
    try:
        # Only symbols the directory knows steer the watcher.
        if body.ticker not in console.directory():
            return ConsoleViewOut(recorded=False)
        backend.record_console_view(body.ticker)
    except Exception:
        return ConsoleViewOut(recorded=False)
    return ConsoleViewOut(recorded=True)
