"""FastAPI application factory.

Serves the JSON API under ``/api`` and, when ``web/dist`` exists, the built
React app from the same origin with a history-API fallback. One uvicorn
worker per machine: the checkpoint pool, the answer semaphore and the TTL
caches are per process, so capacity scales by machines, as with Streamlit.
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.utils import is_body_allowed_for_status_code
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from api import redaction, runtime, session, sse
from api.routes import (activity, alerts, answers, calendar, changes, charts, companies, company_disclosures, company_metrics, console, documents, economic_mentions, economic_releases, filings, financials, grid, health, ingest, keys, macro, market, ownership, reported_earnings,
                        runtime as runtime_routes, spaces, status, symbols, watchlist, work)

log = logging.getLogger(__name__)

THREAD_LIMIT = int(os.environ.get("API_THREAD_LIMIT", "32"))
# A question is at most 2,000 characters and a rating comment 1,000; nothing legitimate is larger.
MAX_BODY_BYTES = 64 * 1024
# How long a stopping process waits for in-flight answers and ingestions.
DRAIN_TIMEOUT_SECONDS = float(os.environ.get("API_DRAIN_TIMEOUT", "90"))
INTERNAL_ERROR_MESSAGE = "Something went wrong on the server. Please retry."
INVALID_REQUEST_MESSAGE = "The request could not be accepted."
# Research-account and alert responses are never cached, errors included (PHASE-9-SPEC D9.8, S9 F9).
# Errors raised before a route's own headers apply (the CSRF check, request validation) get it here.
NO_STORE_PREFIXES = ("/api/work", "/api/alerts")


def no_store_headers(request: Request, headers: dict[str, str] | None = None) -> dict[str, str] | None:
    """``headers`` plus ``Cache-Control: no-store`` on the research-account and alert paths only."""
    path = request.url.path
    if any(path == prefix or path.startswith(prefix + "/") for prefix in NO_STORE_PREFIXES):
        return {**(headers or {}), "Cache-Control": "no-store"}
    return headers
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
    # A reserved, billed question or an ingestion holding filing claims
    # finishes before the loop goes away; uvicorn's graceful timeout and
    # the platform's kill timeout must allow for it.
    try:
        await asyncio.wait_for(sse.drain_detached(), timeout=DRAIN_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        log.warning("detached workers still running after %.0fs; shutting down anyway",
                    DRAIN_TIMEOUT_SECONDS)


def create_app() -> FastAPI:
    app = FastAPI(title="Filings Analyst API", version="0.1.0", lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    # Level 6 compresses the 3.6 MB financials body about 40% faster than the
    # default 9 for roughly 9% more bytes (143 KB versus 131 KB).
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
    app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_BODY_BYTES)
    # Every visitor gets the session cookie on first contact; keys never reach the logs.
    app.middleware("http")(session.session_middleware)
    redaction.install()

    @app.exception_handler(runtime.DataUnavailable)
    async def unavailable(request: Request, error: runtime.DataUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"error": {
            "code": "unavailable", "service": error.service, "message": error.user_message}},
            headers=no_store_headers(request))

    @app.exception_handler(LookupError)
    async def not_found(request: Request, error: LookupError) -> JSONResponse:
        # Services raise a bare LookupError for an unknown symbol. A KeyError
        # or IndexError is a bug, not a miss: it stays a 500 and its text
        # (internal key names) stays on the server.
        if type(error) is not LookupError:
            log.error("unhandled %s in a route", type(error).__name__)
            return JSONResponse(status_code=500, content={"error": {
                "code": "internal_error", "message": INTERNAL_ERROR_MESSAGE}}, headers=no_store_headers(request))
        return JSONResponse(status_code=404, content={"error": {"code": "not_found", "message": str(error)}},
                            headers=no_store_headers(request))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        # The default handler echoes the offending input; the fields are enough.
        fields = [{"loc": [str(part) for part in item.get("loc", [])],
                   "message": str(item.get("msg", ""))} for item in error.errors()]
        return JSONResponse(status_code=422, content={"error": {
            "code": "invalid_request", "message": INVALID_REQUEST_MESSAGE, "fields": fields}},
            headers=no_store_headers(request))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException) -> Response:
        # FastAPI would wrap the detail as {"detail": ...}; every error here
        # wears the same {"error": {code, message}} envelope instead.
        if not is_body_allowed_for_status_code(error.status_code):
            return Response(status_code=error.status_code, headers=no_store_headers(request, error.headers))
        detail = error.detail
        if isinstance(detail, dict) and isinstance(detail.get("error"), dict):
            content = {"error": detail["error"]}
        else:
            content = {"error": {"code": "http_error", "message": str(detail)}}
        return JSONResponse(status_code=error.status_code, content=content,
                            headers=no_store_headers(request, error.headers))

    for module in (health, runtime_routes, symbols, companies, filings, market, macro, calendar, economic_releases, economic_mentions, reported_earnings, documents, financials, changes, charts, grid, activity, company_metrics, ownership, company_disclosures,
                   answers, keys, console, ingest, watchlist, work, spaces, alerts, status):
        app.include_router(module.router)

    generated_openapi = app.openapi

    def openapi_with_event_streams() -> dict:
        # FastAPI caches the document on the app; the correction is idempotent.
        spec = generated_openapi()
        sse.describe_event_streams(spec)
        return spec

    app.openapi = openapi_with_event_streams  # type: ignore[method-assign]

    # Normalize the configured root once; relative WEB_DIST values otherwise
    # cannot match the absolute parents used by the file containment check.
    static_root = STATIC_DIR.resolve()
    index = static_root / "index.html"
    if index.is_file():
        assets = static_root / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            # History fallback belongs to browser pages. Unknown API paths
            # must keep a JSON failure instead of masquerading as healthy HTML.
            if path == "api" or path.startswith("api/"):
                raise StarletteHTTPException(404, detail={"error": {
                    "code": "not_found", "message": "API route not found."}})
            try:
                candidate = (static_root / path).resolve(strict=True)
                within_root = static_root in candidate.parents and candidate.is_file()
            except FileNotFoundError:
                # A browser history URL normally has no physical file.
                return FileResponse(index)
            except (ValueError, OSError, RuntimeError):
                # Invalid filenames and symlink loops are missing resources,
                # not server errors; never echo the requested filesystem path.
                raise StarletteHTTPException(404, detail={"error": {
                    "code": "not_found", "message": "Resource not found."}}) from None
            if path and within_root:
                return FileResponse(candidate)
            return FileResponse(index)

    return app


app = create_app()
