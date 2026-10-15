"""Server-side alert inbox, rules and watchlists (PHASE-8-SPEC D8.4).

Every route needs a research account (``fa_owner`` cookie, phase 7):
``401`` without one, ``404`` for another owner's ids. POST and PUT need the
``X-Requested-With`` header and pass the write limiter. Every response is
``Cache-Control: no-store``, and the gateway's edge cache never lists these
routes. In demo mode the store is process memory, and the responses say
``durable: false``.
"""
from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from api import session
from api.alerts_schemas import (AlertEventOut, InboxOut, RuleActionIn, RuleChangesOut, RuleEditIn, RuleIn,
                                RuleListOut, RuleOut, ShownIn, WatchlistIn, WatchlistListOut, WatchlistOut)
from api.routes import work
from fa.alerts import store as alert_store
from fa.alerts.rules import RuleError, normalize_ticker
from fa.user_work.models import Owner
from fa.user_work.store import MemoryWorkStore

router = APIRouter(prefix="/api/alerts", tags=["alerts"], route_class=work.NoStoreRoute)
WRITE = [Depends(session.require_csrf), Depends(work._write_budget)]
UUID_PATH = r"^[0-9a-fA-F-]{36}$"

_lock = threading.Lock()
_store: alert_store.AlertStore | None = None
_memory = alert_store.MemoryAlertStore()


def configure_store(store: alert_store.AlertStore | None) -> None:
    """Choose the store explicitly (tests); None means "decide again"."""
    global _store
    with _lock:
        _store = store


def _pooled_connect(conninfo: str):
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(conninfo, min_size=0, max_size=4, open=True, kwargs={"autocommit": False})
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
        return _store


def _owner_id(owner: Owner) -> str:
    return str(owner.owner_id)


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except alert_store.AlertStoreError as error:
        raise HTTPException(status_code=error.status, detail={"error": {"code": error.code, "message": str(error)}},
                            headers=work.NO_STORE) from None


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


@router.post("/rules", response_model=RuleOut, status_code=201, dependencies=WRITE)
def create_rule(body: RuleIn, owner: Owner = Depends(work.require_owner),
                store: alert_store.AlertStore = Depends(current_store)) -> RuleOut:
    with _errors():
        cik = _resolve_cik(body.ticker)
        return RuleOut(**store.create_rule(_owner_id(owner), ticker=body.ticker, cik=cik, kind=body.kind,
                                           params=body.params))


@router.put("/rules/{rule_id}", response_model=RuleOut, dependencies=WRITE)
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
                         dependencies=WRITE, name=f"{_name}_rule")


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


@router.put("/watchlists/{watchlist_id}", response_model=WatchlistOut, dependencies=WRITE)
def put_watchlist(body: WatchlistIn, watchlist_id: str = Path(pattern=UUID_PATH),
                  owner: Owner = Depends(work.require_owner),
                  store: alert_store.AlertStore = Depends(current_store)) -> WatchlistOut:
    with _errors():
        return WatchlistOut(**store.put_watchlist(_owner_id(owner), watchlist_id, name=body.name,
                                                  tickers=body.tickers, version=body.version))


__all__ = ["router", "configure_store", "current_store"]
