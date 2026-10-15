"""Cookie sessions, the identity seam, CSRF and the per-session budgets.

The ``fa_session`` cookie carries a random 128-bit id signed with the
server secret, so a client cannot mint or forge ids. The graph thread id is
derived from ``f"{session}:{conversation_id}"`` inside the pipeline
(``_usage_identity`` hashes it), so "New conversation" starts a fresh
checkpoint while the quota, keyed by the session alone, carries on.
Accounts later replace :func:`current_identity`; routes and quotas do not
change.

The budgets live in process memory, as the Streamlit session state did:
they reset on deploy and are per machine. That matches today's promise (a
soft abuse limit), not a billing ledger.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
from dataclasses import dataclass

from cachetools import TTLCache
from fastapi import HTTPException, Request, Response

from api.limits import RateLimiter

SESSION_COOKIE = "fa_session"
SESSION_MAX_AGE = 30 * 24 * 3600
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "filings-analyst"
_SESSION_ID_LENGTH = 32  # hex characters of a 128-bit id
_SIGNATURE_LENGTH = 32
# Unset in development: cookies then survive only the process, like the
# quota they key. Production sets SESSION_SECRET so a deploy keeps sessions.
_SECRET = (os.environ.get("SESSION_SECRET") or secrets.token_hex(32)).encode("utf-8")
FREE_RETRY_TTL_SECONDS = 600.0
FREE_RETRY_MAX = 3
QUERY_OWNERSHIP_TTL_SECONDS = 24 * 3600.0
WRITE_LIMIT_CALLS = 30
WRITE_LIMIT_WINDOW_SECONDS = 60.0


@dataclass(frozen=True)
class Identity:
    session_id: str
    user_id: str | None = None
    plan: str = "free"


def _valid_session_id(value: str | None) -> bool:
    return bool(value) and len(value) == _SESSION_ID_LENGTH and all(c in "0123456789abcdef" for c in value)


def new_session_id() -> str:
    return secrets.token_hex(16)


def _signature(session_id: str) -> str:
    return hmac.new(_SECRET, session_id.encode("utf-8"), hashlib.sha256).hexdigest()[:_SIGNATURE_LENGTH]


def session_token(session_id: str) -> str:
    """The cookie value: the id and its signature."""
    return f"{session_id}.{_signature(session_id)}"


def parse_token(value: str | None) -> str | None:
    """The session id inside a cookie value, or None for anything unsigned,
    tampered with or malformed."""
    if not value or "." not in value:
        return None
    session_id, _, signature = value.partition(".")
    if not _valid_session_id(session_id):
        return None
    # compare_digest raises TypeError on non-ASCII text, which would escape the
    # middleware as a 500; such a signature can never be ours, so reject it.
    if not signature.isascii():
        return None
    if not hmac.compare_digest(signature, _signature(session_id)):
        return None
    return session_id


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
    session_id = parse_token(request.cookies.get(SESSION_COOKIE))
    if session_id:
        state.session_id = session_id
        state.session_is_new = False
    else:
        state.session_id = new_session_id()
        state.session_is_new = True
    return state.session_id


def is_new_session(request: Request) -> bool:
    """True until the visitor has sent the cookie back once."""
    session_id_for(request)
    return bool(getattr(request.state, "session_is_new", False))


def set_session_cookie(request: Request, response: Response) -> None:
    """Write the cookie for a session minted on this request."""
    if not getattr(request.state, "session_is_new", False):
        return
    response.set_cookie(
        SESSION_COOKIE, session_token(request.state.session_id), max_age=SESSION_MAX_AGE,
        httponly=True, samesite="lax", secure=_secure_cookie(request), path="/")


async def session_middleware(request: Request, call_next):
    """Every response from a new visitor carries the session cookie."""
    session_id_for(request)
    try:
        response = await call_next(request)
    except RuntimeError as error:
        # A reader may finish silently after the browser cancels navigation.
        # Starlette turns that confirmed disconnect into this sentinel error;
        # keep real route failures and connected empty responses observable.
        if str(error) == "No response returned." and await request.is_disconnected():
            return Response(status_code=204)
        raise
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


class FreeRetryStore:
    """A free re-ask is the server's offer, not the client's claim: an
    answer whose next actions include "retry" or "switch ticker" grants one
    token; a request with ``charge: false`` spends one or is charged."""

    def __init__(self, ttl_seconds: float = FREE_RETRY_TTL_SECONDS, maxsize: int = 100_000) -> None:
        self._tokens: TTLCache[str, int] = TTLCache(maxsize=maxsize, ttl=ttl_seconds)
        self._lock = threading.Lock()

    def grant(self, session_id: str) -> None:
        with self._lock:
            self._tokens[session_id] = min(FREE_RETRY_MAX, int(self._tokens.get(session_id, 0)) + 1)

    def consume(self, session_id: str) -> bool:
        with self._lock:
            tokens = int(self._tokens.get(session_id, 0))
            if tokens <= 0:
                return False
            self._tokens[session_id] = tokens - 1
            return True

    def clear(self) -> None:
        with self._lock:
            self._tokens.clear()


class QueryOwnership:
    """Which logged questions a session asked, so it can rate only those."""

    def __init__(self, ttl_seconds: float = QUERY_OWNERSHIP_TTL_SECONDS, maxsize: int = 100_000) -> None:
        self._owned: TTLCache[str, set[int]] = TTLCache(maxsize=maxsize, ttl=ttl_seconds)
        self._lock = threading.Lock()

    def remember(self, session_id: str, query_id: object) -> None:
        try:
            number = int(query_id)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return
        with self._lock:
            owned = self._owned.get(session_id) or set()
            owned.add(number)
            self._owned[session_id] = owned

    def owns(self, session_id: str, query_id: int) -> bool:
        with self._lock:
            return query_id in (self._owned.get(session_id) or set())

    def clear(self) -> None:
        with self._lock:
            self._owned.clear()


quota = QuotaStore()
free_retries = FreeRetryStore()
query_owners = QueryOwnership()
# Ratings, background ratings and console views: a browser never needs
# more than a few a minute.
write_limiter = RateLimiter(WRITE_LIMIT_CALLS, WRITE_LIMIT_WINDOW_SECONDS)
WRITE_LIMITED_MESSAGE = "Too many requests. Wait a minute and try again."


def require_write_budget(identity: Identity) -> None:
    if not write_limiter.allow(identity.session_id):
        raise HTTPException(status_code=429, detail={"error": {
            "code": "rate_limited", "message": WRITE_LIMITED_MESSAGE}})
