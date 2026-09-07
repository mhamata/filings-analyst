"""Verify a bring-your-own key with OpenAI. The key is used for this one
call and never stored, logged or echoed; the reply carries a masked form."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api import session
from api.schemas import ErrorOut, KeyValidateIn, KeyValidateOut
from api.services import keys

router = APIRouter(prefix="/api/keys", tags=["keys"],
                   dependencies=[Depends(session.require_csrf)])


@router.post("/validate", response_model=KeyValidateOut,
             responses={403: {"model": ErrorOut}, 429: {"model": ErrorOut}})
def validate(body: KeyValidateIn,
             identity: session.Identity = Depends(session.current_identity)) -> KeyValidateOut:
    if not keys.limiter.allow(identity.session_id):
        raise HTTPException(status_code=429, detail={"error": {
            "code": "rate_limited", "message": keys.RATE_LIMITED_MESSAGE}})
    key = body.key.strip()
    ok, message = keys.validate(key)
    return KeyValidateOut(ok=ok, masked=keys.masked(key), message=message)
