"""Ask a question (an event stream) and rate what came back."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from api import deps, runtime, session
from api.routes.alerts import link_answer_payer
from api.schemas import (AnswerRequest, AnswerStreamFrame, BackgroundRatingIn, ErrorOut, RatingIn,
                         SavedOut)
from api.services import answers as answer_service
from api.sse import EventStreamResponse
from api.streaming import SSE_HEADERS
from fa.feedback import RATING_COMMENT_MAX_CHARS, RATING_REASONS
from fa.filing_scope import ScopeUnavailable

router = APIRouter(prefix="/api/answers", tags=["answers"],
                   dependencies=[Depends(session.require_csrf)])

STREAM_DESCRIPTION = ("Server-sent events: status, progress, answer, background, done, or "
                      "error; a keepalive comment every 15 s of silence.")


def _bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"error": {"code": "invalid_rating",
                                                            "message": message}})


def _header_key(value: str | None) -> str | None:
    return (value or "").strip() or None


@router.post("", response_class=EventStreamResponse,
             responses={200: {"model": AnswerStreamFrame, "description": STREAM_DESCRIPTION},
                        403: {"model": ErrorOut}, 409: {"model": ErrorOut}})
def ask(body: AnswerRequest, request: Request,
        identity: session.Identity = Depends(session.current_identity),
        api_key: str | None = Header(default=None, alias="X-OpenAI-Key")) -> EventStreamResponse:
    """The readiness check answers 409 before any stream opens, so the
    client can hold the question and show the setup banner."""
    key = _header_key(api_key)
    try:
        filing_scope = answer_service.validate_filing_scope(body)
    except ScopeUnavailable as error:
        raise HTTPException(status_code=error.status, detail={"error": {"code": error.code, "message": str(error)}}) from error
    readiness = runtime.query_readiness(key)
    if not readiness.ready:
        raise HTTPException(status_code=409, detail={"error": {"code": readiness.code,
                                                               "message": readiness.message}})
    # Only a validated, ready request links its payer (S3 review finding 2).
    link_answer_payer(request, identity.session_id, key, body.conversation_id)
    return EventStreamResponse(
        answer_service.stream(body, session_id=identity.session_id, api_key=key, filing_scope=filing_scope),
        headers=SSE_HEADERS)


def _feedback(body: RatingIn) -> tuple[str | None, str | None]:
    """The pipeline's own checks, applied here too, so a rejected reason or
    an over-long comment is a 400 with the same words in every mode."""
    if body.value == 1:
        return None, None
    reason = (body.reason or "").strip().lower() or None
    comment = (body.comment or "").strip() or None
    if reason is not None and reason not in RATING_REASONS:
        raise _bad_request("unsupported rating reason")
    if comment is not None and len(comment) > RATING_COMMENT_MAX_CHARS:
        raise _bad_request(f"rating comments are limited to {RATING_COMMENT_MAX_CHARS:,} characters")
    return reason, comment


UNKNOWN_QUERY_MESSAGE = "This session did not ask that question."


def _owned(identity: session.Identity, query_id: int) -> None:
    """Feedback lands only on questions this session asked."""
    session.require_write_budget(identity)
    if not session.query_owners.owns(identity.session_id, query_id):
        raise HTTPException(status_code=404, detail={"error": {"code": "unknown_query",
                                                               "message": UNKNOWN_QUERY_MESSAGE}})


def _live_backend():
    """The backend when live data is ready, else None (demo: nothing to save)."""
    backend = deps.backend()
    if not runtime.runtime_status().live_ready or backend is None:
        return None
    return backend


@router.post("/{query_id}/rating", response_model=SavedOut,
             responses={400: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut},
                        429: {"model": ErrorOut}})
def rate(query_id: int, body: RatingIn,
         identity: session.Identity = Depends(session.current_identity)) -> SavedOut:
    reason, comment = _feedback(body)
    _owned(identity, query_id)
    backend = _live_backend()
    if backend is None:
        return SavedOut(saved=False)
    try:
        saved = bool(backend.rate(query_id, body.value, reason=reason, comment=comment))
    except ValueError as error:
        raise _bad_request(str(error)) from error
    except Exception:
        saved = False
    return SavedOut(saved=saved)


@router.post("/{query_id}/background-rating", response_model=SavedOut,
             responses={403: {"model": ErrorOut}, 404: {"model": ErrorOut}, 429: {"model": ErrorOut}})
def rate_background(query_id: int, body: BackgroundRatingIn,
                    identity: session.Identity = Depends(session.current_identity)) -> SavedOut:
    _owned(identity, query_id)
    backend = _live_backend()
    if backend is None:
        return SavedOut(saved=False)
    try:
        backend.record_background_rating(query_id, body.value)
    except Exception:
        return SavedOut(saved=False)
    return SavedOut(saved=True)
