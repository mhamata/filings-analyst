"""Cookie sessions, the identity seam, CSRF and the per-session question quota.

The ``fa_session`` cookie carries a random 128-bit id and nothing else. The
graph thread id is derived from ``f"{session}:{conversation_id}"`` inside the
pipeline (``_usage_identity`` hashes it), so "New conversation" starts a fresh
checkpoint while the quota, keyed by the session alone, carries on. Accounts
later replace :func:`current_identity`; routes and quotas do not change.

The quota lives in process memory, as the Streamlit session state did: it
resets on deploy and is per machine. That matches today's promise (a soft
abuse limit), not a billing ledger.
"""
from __future__ import annotations

import os
import secrets
import threading
from dataclasses import dataclass

from cachetools import TTLCache
from fastapi import HTTPException, Request, Response

SESSION_COOKIE = "fa_session"
SESSION_MAX_AGE = 30 * 24 * 3600
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "filings-analyst"
_SESSION_ID_LENGTH = 32  # hex characters of a 128-bit id


@dataclass(frozen=True)
class Identity:
    session_id: str
    user_id: str | None = None
    plan: str = "free"


def _valid_session_id(value: str | None) -> bool:
    return bool(value) and len(value) == _SESSION_ID_LENGTH and all(c in "0123456789abcdef" for c in value)


def new_session_id() -> str:
    return secrets.token_hex(16)


def _secure_cookie(request: Request) -> bool:
    """Secure cookies on https and behind Fly's https proxy; plain http in development."""
    if request.url.scheme == "https":
        return True
    if request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https":
        return True
    return os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"


def session_id_for(request: Request) -> str:
    """The request's session id, minted on first contact and cached on the request state."""
    state = request.state
    existing = getattr(state, "session_id", None)
    if existing:
        return existing
    cookie = request.cookies.get(SESSION_COOKIE)
    if _valid_session_id(cookie):
        state.session_id = cookie
        state.session_is_new = False
    else:
        state.session_id = new_session_id()
        state.session_is_new = True
    return state.session_id


def set_session_cookie(request: Request, response: Response) -> None:
    """Write the cookie for a session minted on this request."""
    if not getattr(request.state, "session_is_new", False):
        return
    response.set_cookie(
        SESSION_COOKIE, request.state.session_id, max_age=SESSION_MAX_AGE,
        httponly=True, samesite="lax", secure=_secure_cookie(request), path="/")


async def session_middleware(request: Request, call_next):
    """Every response from a new visitor carries the session cookie."""
    session_id_for(request)
    response = await call_next(request)
    set_session_cookie(request, response)
    return response


def current_identity(request: Request) -> Identity:
    return Identity(session_id=session_id_for(request))


def require_csrf(request: Request) -> None:
    """Writes need the custom header a cross-site form cannot send without a preflight."""
    if request.headers.get(CSRF_HEADER, "").strip().casefold() != CSRF_VALUE:
        raise HTTPException(status_code=403, detail={"error": {
            "code": "csrf", "message": "Missing the X-Requested-With: filings-analyst header."}})


class QuotaStore:
    """Questions asked per session; refunds give back outcomes that produced no answer."""

    def __init__(self, ttl_seconds: float = SESSION_MAX_AGE, maxsize: int = 100_000) -> None:
        self._asked: TTLCache[str, int] = TTLCache(maxsize=maxsize, ttl=ttl_seconds)
        self._lock = threading.Lock()

    def asked(self, session_id: str) -> int:
        with self._lock:
            return int(self._asked.get(session_id, 0))

    def charge(self, session_id: str, limit: int) -> bool:
        """Count one question; False when the session is already at the limit."""
        with self._lock:
            asked = int(self._asked.get(session_id, 0))
            if asked >= limit:
                return False
            self._asked[session_id] = asked + 1
            return True

    def refund(self, session_id: str) -> None:
        with self._lock:
            asked = int(self._asked.get(session_id, 0))
            self._asked[session_id] = max(0, asked - 1)

    def clear(self) -> None:
        with self._lock:
            self._asked.clear()


quota = QuotaStore()
