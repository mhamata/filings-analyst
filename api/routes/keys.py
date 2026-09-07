"""Verify a bring-your-own key with OpenAI. The key is used for this one
call and never stored, logged or echoed; the reply carries a masked form.

Three limits keep the route from becoming a key-checking oracle: the
visitor must already hold the session cookie (a first request cannot
check a key), five checks a minute per session, and a process-wide
ceiling across every session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from api import session
from api.schemas import ErrorOut, KeyValidateIn, KeyValidateOut
from api.services import keys

router = APIRouter(prefix="/api/keys", tags=["keys"],
                   dependencies=[Depends(session.require_csrf)])

SESSION_REQUIRED_MESSAGE = "Reload the page and try again."


@router.post("/validate", response_model=KeyValidateOut,
             responses={400: {"model": ErrorOut}, 403: {"model": ErrorOut},
                        429: {"model": ErrorOut}})
def validate(body: KeyValidateIn, request: Request,
             identity: session.Identity = Depends(session.current_identity)) -> KeyValidateOut:
    if session.is_new_session(request):
        raise HTTPException(status_code=400, detail={"error": {
            "code": "session_required", "message": SESSION_REQUIRED_MESSAGE}})
    if not keys.global_limiter.allow(keys.GLOBAL_KEY) or not keys.limiter.allow(identity.session_id):
        raise HTTPException(status_code=429, detail={"error": {
            "code": "rate_limited", "message": keys.RATE_LIMITED_MESSAGE}})
    key = body.key.strip()
    ok, message = keys.validate(key)
    return KeyValidateOut(ok=ok, masked=keys.masked(key), message=message)
