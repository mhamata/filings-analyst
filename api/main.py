"""FastAPI application factory.

Serves the JSON API under ``/api`` and, when ``web/dist`` exists, the built
React app from the same origin with a history-API fallback. One uvicorn
worker per machine: the checkpoint pool, the answer semaphore and the TTL
caches are per process, so capacity scales by machines, as with Streamlit.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.utils import is_body_allowed_for_status_code
from starlette.exceptions import HTTPException as StarletteHTTPException

from api import redaction, runtime, session, sse
from api.routes import (answers, companies, console, filings, health, ingest, keys, market,
                        runtime as runtime_routes, symbols)

THREAD_LIMIT = int(os.environ.get("API_THREAD_LIMIT", "32"))
STATIC_DIR = Path(os.environ.get("WEB_DIST", "web/dist"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Blocking work (Postgres, EDGAR, Yahoo, the pipeline) runs in threads;
    # eight concurrent answers plus console reads need more than the default 40
    # shared with everything else, and never less than the answer semaphore.
    anyio.to_thread.current_default_thread_limiter().total_tokens = THREAD_LIMIT
    try:
        await anyio.to_thread.run_sync(runtime.runtime_status)
    except Exception:
        pass
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Filings Analyst API", version="0.1.0", lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    # Every visitor gets the session cookie on first contact; keys never reach the logs.
    app.middleware("http")(session.session_middleware)
    redaction.install()

    @app.exception_handler(runtime.DataUnavailable)
    async def unavailable(_request: Request, error: runtime.DataUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"error": {
            "code": "unavailable", "service": error.service, "message": error.user_message}})

    @app.exception_handler(LookupError)
    async def not_found(_request: Request, error: LookupError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": str(error)}})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, error: StarletteHTTPException) -> Response:
        # FastAPI would wrap the detail as {"detail": ...}; every error here
        # wears the same {"error": {code, message}} envelope instead.
        if not is_body_allowed_for_status_code(error.status_code):
            return Response(status_code=error.status_code, headers=error.headers)
        detail = error.detail
        if isinstance(detail, dict) and isinstance(detail.get("error"), dict):
            content = {"error": detail["error"]}
        else:
            content = {"error": {"code": "http_error", "message": str(detail)}}
        return JSONResponse(status_code=error.status_code, content=content, headers=error.headers)

    for module in (health, runtime_routes, symbols, companies, filings, market,
                   answers, keys, console, ingest):
        app.include_router(module.router)

    generated_openapi = app.openapi

    def openapi_with_event_streams() -> dict:
        # FastAPI caches the document on the app; the correction is idempotent.
        spec = generated_openapi()
        sse.describe_event_streams(spec)
        return spec

    app.openapi = openapi_with_event_streams  # type: ignore[method-assign]

    index = STATIC_DIR / "index.html"
    if index.is_file():
        assets = STATIC_DIR / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            candidate = STATIC_DIR / path
            if path and candidate.is_file() and STATIC_DIR in candidate.resolve().parents:
                return FileResponse(candidate)
            return FileResponse(index)

    return app


app = create_app()
