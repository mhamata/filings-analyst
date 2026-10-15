"""Server-side alert inbox, rules and watchlists (PHASE-8-SPEC D8.4).

Every route needs a research account (``fa_owner`` cookie, phase 7):
``401`` without one, ``404`` for another owner's ids. POST and PUT need the
``X-Requested-With`` header and pass the write limiter. Every response is
``Cache-Control: no-store``, and the gateway's edge cache never lists these
routes. In demo mode the store is process memory, and the responses say
``durable: false``.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from types import SimpleNamespace

from cachetools import TTLCache
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from api import session
from api.alerts_schemas import (AlertEventOut, InboxOut, RuleActionIn, RuleChangesOut, RuleEditIn, RuleIn,
                                RuleListOut, RuleOut, ShownIn, SpaceRuleIn, WatchlistIn, WatchlistListOut, WatchlistOut)
from api.routes import spaces as spaces_routes
from api.routes import work
from fa.alerts import store as alert_store
from fa.alerts.rules import RuleError, normalize_ticker
from fa.user_work.models import Owner, WorkError
from fa.user_work.store import MemoryWorkStore

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/alerts", tags=["alerts"], route_class=work.NoStoreRoute)
WRITE = [Depends(session.require_csrf), Depends(work._write_budget)]
# Rules and watchlists are also limited per research account, across sessions.
OWNER_WRITE = [*WRITE, Depends(work.owner_write_budget)]
# Space rules also count against the space's own write budget (PHASE-9-SPEC D9.8).
SPACE_WRITE = [*OWNER_WRITE, Depends(spaces_routes.space_write_budget)]
UUID_PATH = r"^[0-9a-fA-F-]{36}$"

_lock = threading.Lock()
_store: alert_store.AlertStore | None = None
_memory = alert_store.MemoryAlertStore()


def configure_store(store: alert_store.AlertStore | None) -> None:
    """Choose the store explicitly (tests); None means "decide again"."""
    global _store
    with _lock:
        _store = store


_pools: dict[str, object] = {}
_pool_lock = threading.Lock()


def _pooled_connect(conninfo: str):
    """A connection factory over one small pool per database URL (shared by the store and the link writer)."""
    from psycopg_pool import ConnectionPool

    with _pool_lock:
        pool = _pools.get(conninfo)
        if pool is None:
            pool = ConnectionPool(conninfo, min_size=0, max_size=4, open=True, timeout=10,
                                  kwargs={"autocommit": False})
            _pools[conninfo] = pool
    return pool.connection


def current_store(work_store=Depends(work.require_store)) -> alert_store.AlertStore:
    """The alert store that matches the work store: memory with memory, Postgres with Postgres."""
    global _store
    with _lock:
        if _store is None:
            if isinstance(work_store, MemoryWorkStore):
                _store = _memory
            else:
                from fa.config import settings

                _store = alert_store.PostgresAlertStore(
                    _pooled_connect(settings.work_database_url or settings.database_url))
        store = _store
    if isinstance(store, alert_store.MemoryAlertStore) and isinstance(work_store, MemoryWorkStore):
        # Demo mode: space memberships and the trail live in the memory work store.
        store.bind_spaces(work_store.spaces)
    return store


def _owner_id(owner: Owner) -> str:
    return str(owner.owner_id)


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except alert_store.AlertStoreError as error:
        raise HTTPException(status_code=error.status, detail={"error": {"code": error.code, "message": str(error)}},
                            headers=work.NO_STORE) from None
    except WorkError as error:  # space membership and role (404 space_not_found, 403 role_forbidden)
        raise spaces_routes.space_error(error) from None


def _resolve_cik(ticker: str) -> int:
    from api.services import console

    try:
        symbol = normalize_ticker(ticker)
    except RuleError as error:
        raise alert_store.Invalid(str(error)) from error
    entry = console.directory().get(symbol)
    if not entry or not entry.get("cik"):
        raise alert_store.Invalid(f"{symbol} is not a ticker the SEC lists")
    return int(entry["cik"])


# ------------------------------------------------------------------- inbox --

@router.get("/inbox", response_model=InboxOut)
def inbox(status: str = Query("all", pattern="^(unseen|unread|all)$"), limit: int = Query(50, ge=1, le=200),
          cursor: str | None = Query(None, max_length=200), owner: Owner = Depends(work.require_owner),
          store: alert_store.AlertStore = Depends(current_store)) -> InboxOut:
    with _errors():
        page = store.inbox(_owner_id(owner), status=status, limit=limit, cursor=cursor)
    return InboxOut(events=[AlertEventOut(**e) for e in page["events"]], next_cursor=page["next_cursor"],
                    durable=store.durable)


@router.post("/events/{event_id}/shown", response_model=AlertEventOut, dependencies=WRITE)
def event_shown(body: ShownIn, event_id: str = Path(pattern=UUID_PATH), owner: Owner = Depends(work.require_owner),
                store: alert_store.AlertStore = Depends(current_store)) -> AlertEventOut:
    with _errors():
        return AlertEventOut(**store.mark_shown(_owner_id(owner), event_id, body.channel))


@router.post("/events/{event_id}/read", response_model=AlertEventOut, dependencies=WRITE)
def event_read(event_id: str = Path(pattern=UUID_PATH), owner: Owner = Depends(work.require_owner),
               store: alert_store.AlertStore = Depends(current_store)) -> AlertEventOut:
    with _errors():
        return AlertEventOut(**store.mark_read(_owner_id(owner), event_id))


# ------------------------------------------------------------------- rules --

@router.get("/rules", response_model=RuleListOut)
def list_rules(owner: Owner = Depends(work.require_owner),
               store: alert_store.AlertStore = Depends(current_store)) -> RuleListOut:
    with _errors():
        return RuleListOut(rules=[RuleOut(**r) for r in store.list_rules(_owner_id(owner))], durable=store.durable)


@router.post("/rules", response_model=RuleOut, status_code=201, dependencies=OWNER_WRITE)
def create_rule(body: RuleIn, owner: Owner = Depends(work.require_owner),
                store: alert_store.AlertStore = Depends(current_store)) -> RuleOut:
    with _errors():
        cik = _resolve_cik(body.ticker)
        return RuleOut(**store.create_rule(_owner_id(owner), ticker=body.ticker, cik=cik, kind=body.kind,
                                           params=body.params))


@router.put("/rules/{rule_id}", response_model=RuleOut, dependencies=OWNER_WRITE)
def edit_rule(body: RuleEditIn, rule_id: str = Path(pattern=UUID_PATH), owner: Owner = Depends(work.require_owner),
              store: alert_store.AlertStore = Depends(current_store)) -> RuleOut:
    with _errors():
        return RuleOut(**store.edit_rule(_owner_id(owner), rule_id, version=body.version, params=body.params))


@router.get("/rules/{rule_id}/changes", response_model=RuleChangesOut)
def rule_changes(rule_id: str = Path(pattern=UUID_PATH), owner: Owner = Depends(work.require_owner),
                 store: alert_store.AlertStore = Depends(current_store)) -> RuleChangesOut:
    with _errors():
        return RuleChangesOut(changes=store.rule_changes(_owner_id(owner), rule_id))


def _action(action: str):
    def handler(rule_id: str = Path(pattern=UUID_PATH), body: RuleActionIn | None = None,
                owner: Owner = Depends(work.require_owner),
                store: alert_store.AlertStore = Depends(current_store)) -> RuleOut:
        with _errors():
            return RuleOut(**store.change_status(_owner_id(owner), rule_id, action,
                                                 version=body.version if body else None))
    handler.__name__ = f"{action}_rule"
    return handler


for _name in ("pause", "resume", "withdraw"):
    router.add_api_route(f"/rules/{{rule_id}}/{_name}", _action(_name), methods=["POST"], response_model=RuleOut,
                         dependencies=OWNER_WRITE, name=f"{_name}_rule")


# ------------------------------------------------------------- space rules --
# Read: any active member. Write: admin. Changes are recorded in the space's
# trail, not in alert_rule_changes.

@router.get("/spaces/{space_id}/rules", response_model=RuleListOut)
def list_space_rules(space_id: str = Path(pattern=UUID_PATH), owner: Owner = Depends(work.require_owner),
                     store: alert_store.AlertStore = Depends(current_store)) -> RuleListOut:
    with _errors():
        return RuleListOut(rules=[RuleOut(**r) for r in store.list_space_rules(_owner_id(owner), space_id)],
                           durable=store.durable)


@router.post("/spaces/{space_id}/rules", response_model=RuleOut, status_code=201, dependencies=SPACE_WRITE)
def create_space_rule(body: SpaceRuleIn, space_id: str = Path(pattern=UUID_PATH), owner: Owner = Depends(work.require_owner),
                      store: alert_store.AlertStore = Depends(current_store)) -> RuleOut:
    with _errors():
        cik = _resolve_cik(body.ticker)
        return RuleOut(**store.create_space_rule(_owner_id(owner), space_id, ticker=body.ticker, cik=cik,
                                                 kind=body.kind, params=body.params))


def _space_action(action: str):
    def handler(space_id: str = Path(pattern=UUID_PATH), rule_id: str = Path(pattern=UUID_PATH), body: RuleActionIn | None = None,
                owner: Owner = Depends(work.require_owner),
                store: alert_store.AlertStore = Depends(current_store)) -> RuleOut:
        with _errors():
            return RuleOut(**store.change_space_rule_status(_owner_id(owner), space_id, rule_id, action,
                                                            version=body.version if body else None))
    handler.__name__ = f"{action}_space_rule"
    return handler


for _name in ("pause", "resume", "withdraw"):
    router.add_api_route(f"/spaces/{{space_id}}/rules/{{rule_id}}/{_name}", _space_action(_name), methods=["POST"],
                         response_model=RuleOut, dependencies=SPACE_WRITE, name=f"{_name}_space_rule")


# -------------------------------------------------------------- watchlists --

@router.get("/watchlists", response_model=WatchlistListOut)
def list_watchlists(owner: Owner = Depends(work.require_owner),
                    store: alert_store.AlertStore = Depends(current_store)) -> WatchlistListOut:
    with _errors():
        return WatchlistListOut(watchlists=[WatchlistOut(**w) for w in store.list_watchlists(_owner_id(owner))],
                                durable=store.durable)


@router.get("/watchlists/{watchlist_id}", response_model=WatchlistOut)
def get_watchlist(watchlist_id: str = Path(pattern=UUID_PATH), owner: Owner = Depends(work.require_owner),
                  store: alert_store.AlertStore = Depends(current_store)) -> WatchlistOut:
    with _errors():
        return WatchlistOut(**store.get_watchlist(_owner_id(owner), watchlist_id))


@router.put("/watchlists/{watchlist_id}", response_model=WatchlistOut, dependencies=OWNER_WRITE)
def put_watchlist(body: WatchlistIn, watchlist_id: str = Path(pattern=UUID_PATH),
                  owner: Owner = Depends(work.require_owner),
                  store: alert_store.AlertStore = Depends(current_store)) -> WatchlistOut:
    with _errors():
        return WatchlistOut(**store.put_watchlist(_owner_id(owner), watchlist_id, name=body.name,
                                                  tickers=body.tickers, version=body.version))


# ------------------------------------------------------ cost attribution --

_linked: set[tuple[str, str, str]] = set()
_linked_lock = threading.Lock()
MAX_LINK_CACHE = 50_000
# At most two link writers at once (a busy link is dropped, not queued), and at
# most 200 new links per owner per day: a client choosing fresh conversation
# ids cannot turn answers into unbounded threads or rows.
MAX_LINK_WRITERS = 2
MAX_LINKS_PER_OWNER_PER_DAY = 200
_link_slots = threading.BoundedSemaphore(MAX_LINK_WRITERS)
_links_today: TTLCache[tuple[str, str], int] = TTLCache(maxsize=MAX_LINK_CACHE, ttl=2 * 86400)


def _payer_identity(session_id: str, api_key: str | None, conversation_id: str) -> str | None:
    """The same identity fa.pipeline writes to session_usage for this answer, or None."""
    from api import deps

    backend = deps.backend()
    key = backend._effective_key(api_key) if backend is not None else None
    if not key:
        return None
    return backend._usage_identity(key, operator_funded=backend._operator_key_is_in_use(api_key),
                                   session_id=f"{session_id}:{conversation_id}")


def _record_payer(cookies: dict[str, str], marker: tuple[str, str, str]) -> None:
    """Write one owner-to-payer link; runs on a link-writer slot and always frees it."""
    try:
        from fa.alerts.cost import link_owner_payer

        work_store = work.current_store()
        owner = work._current_owner(SimpleNamespace(cookies=cookies), work_store) if work_store else None
        if owner is None or str(owner.owner_id) != marker[0]:
            return
        store = current_store(work_store)
        if not isinstance(store, alert_store.PostgresAlertStore):
            return
        with store._connect() as connection:
            link_owner_payer(connection, marker[0], marker[1], date.fromisoformat(marker[2]))
        with _linked_lock:
            if len(_linked) >= MAX_LINK_CACHE:
                _linked.clear()
            _linked.add(marker)
    except Exception as error:  # best effort: never fails or delays an answer
        log.warning("answer payer link not recorded: %s", type(error).__name__)
    finally:
        _link_slots.release()


def link_answer_payer(request: Request, session_id: str, api_key: str | None, conversation_id: str) -> None:
    """Called by POST /api/answers once the request is validated and ready:
    record the owner-to-payer link for the cost report (PHASE-8-SPEC D8.7).

    A repeat of today's link, an owner over its daily cap, or a busy writer is
    skipped without starting a thread. Every error is swallowed, so it can
    neither fail nor slow the answer. It never touches the spend reservation
    or settlement in fa/pipeline.py."""
    try:
        from fa.user_work import owner_keys

        work_store = work.current_store()
        claim = work._signer().parse(request.cookies.get(owner_keys.OWNER_COOKIE))
        if claim is None or work_store is None or isinstance(work_store, MemoryWorkStore):
            return
        payer = _payer_identity(session_id, api_key, conversation_id)
        if payer is None:
            return
        day = datetime.now(timezone.utc).date().isoformat()
        marker, today = (str(claim.owner_id), payer, day), (str(claim.owner_id), day)
        with _linked_lock:
            if marker in _linked:
                return
            if _links_today.get(today, 0) >= MAX_LINKS_PER_OWNER_PER_DAY:
                log.debug("answer payer link skipped: the owner reached today's link cap")
                return
            if not _link_slots.acquire(blocking=False):
                log.debug("answer payer link skipped: the link writers are busy")
                return
            _links_today[today] = _links_today.get(today, 0) + 1
        try:
            threading.Thread(target=_record_payer, args=(dict(request.cookies), marker), daemon=True).start()
        except Exception:
            _link_slots.release()
            raise
    except Exception as error:
        log.warning("answer payer link skipped: %s", type(error).__name__)


__all__ = ["router", "configure_store", "current_store", "link_answer_payer"]
