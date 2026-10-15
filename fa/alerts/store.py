"""Owner-scoped watchlists, alert rules and the alert inbox (PHASE-8-SPEC D8.4).

Two implementations of one contract:

* ``PostgresAlertStore`` on ``WORK_DATABASE_URL`` (sql/018). The tables
  cascade from ``work_owners``, so deleting a research account removes its
  rules, audit, watchlists and events.
* ``MemoryAlertStore`` for ``APP_MODE=demo``: not durable, and nothing
  evaluates its rules.

Space rules (PHASE-9-SPEC D9.5, D9.7) belong to a team space instead of an
owner: members read them, admins change them, and each change is a
``space_events`` row written in the same transaction under the space lock.
An event from a space rule is visible (inbox, shown, read) only while the
membership period that received it is active.

Every method takes the owner id. Another owner's id behaves exactly like a
missing one (``NotFound``), so existence is never revealed. Rule and
watchlist edits carry the version the client last read, and a stale version
raises ``Conflict``. Every rule change appends an audit row, and rows are never
rewritten.
"""
from __future__ import annotations

import base64
import copy
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Protocol

from psycopg.types.json import Jsonb

from fa.alerts.rules import RuleError, normalize_params, normalize_ticker
from fa.user_work import spaces as team

MAX_RULES_PER_SPACE = 200
SPACE_RULE_EVENTS = {"pause": "rule_paused", "resume": "rule_resumed", "withdraw": "rule_withdrawn"}

MAX_RULES_PER_OWNER = 200
# S9 F2: the space rules one research account creates (in all its spaces, paused ones included) are capped
# at the personal rule cap, so membership in many spaces does not multiply evaluator load.
SPACE_RULES_BY_OWNER_MESSAGE = ("at most {limit} team-space rules created by one research account; "
                                "withdraw one to add another")
_SPACE_RULES_BY_OWNER = """
select count(*) from alert_rules r
join space_events e on e.space_id = r.space_id and e.rule_id = r.rule_id and e.kind = 'rule_created'
join space_members m on m.member_id = e.actor_member_id
where r.space_id is not null and r.status <> 'withdrawn' and m.owner_id = %s
"""
MAX_WATCHLISTS_PER_OWNER = 50
MAX_WATCHLIST_TICKERS = 200
INBOX_LIMIT_MAX = 200
INBOX_STATUSES = ("unseen", "unread", "all")
SHOWN_CHANNELS = ("web", "os")
ACTIONS = {"pause": ("active", "paused"), "resume": ("paused", "active"), "withdraw": (None, "withdrawn")}


class AlertStoreError(Exception):
    status = 400
    code = "alert_store_error"


class NotFound(AlertStoreError):
    status, code = 404, "not_found"


class Conflict(AlertStoreError):
    status, code = 409, "version_conflict"


class Invalid(AlertStoreError):
    status, code = 422, "invalid_alert_request"


class TooMany(AlertStoreError):
    status, code = 413, "alert_quota"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if value else None


def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError) as error:
        raise NotFound("not found") from error


def encode_cursor(created_at: datetime, event_id: str) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{event_id}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        created, event_id = raw.split("|", 1)
        moment = datetime.fromisoformat(created)
        if moment.tzinfo is None:
            raise ValueError("a cursor time needs a zone")
        return moment, str(uuid.UUID(event_id))
    except (ValueError, UnicodeDecodeError) as error:
        raise Invalid("cursor is not valid") from error


def validate_rule(ticker: str, kind: str, params: dict | None) -> tuple[str, dict]:
    try:
        return normalize_ticker(ticker), normalize_params(kind, params)
    except RuleError as error:
        raise Invalid(str(error)) from error


def validate_watchlist(name: str, tickers: list[str]) -> tuple[str, list[str]]:
    name = (name or "").strip()
    if not 1 <= len(name) <= 80:
        raise Invalid("name must be 1 to 80 characters")
    if not isinstance(tickers, list) or len(tickers) > MAX_WATCHLIST_TICKERS:
        raise Invalid(f"tickers must be a list of at most {MAX_WATCHLIST_TICKERS}")
    try:
        normalized = list(dict.fromkeys(normalize_ticker(t) for t in tickers))
    except RuleError as error:
        raise Invalid(str(error)) from error
    return name, normalized


class AlertStore(Protocol):
    durable: bool

    def list_rules(self, owner: str) -> list[dict]: ...
    def create_rule(self, owner: str, *, ticker: str, cik: int, kind: str, params: dict | None) -> dict: ...
    def edit_rule(self, owner: str, rule_id: str, *, version: int, params: dict | None) -> dict: ...
    def change_status(self, owner: str, rule_id: str, action: str, *, version: int | None = None) -> dict: ...
    def rule_changes(self, owner: str, rule_id: str) -> list[dict]: ...
    def list_watchlists(self, owner: str) -> list[dict]: ...
    def get_watchlist(self, owner: str, watchlist_id: str) -> dict: ...
    def put_watchlist(self, owner: str, watchlist_id: str, *, name: str, tickers: list[str],
                      version: int | None) -> dict: ...
    def inbox(self, owner: str, *, status: str = "all", limit: int = 50, cursor: str | None = None) -> dict: ...
    def mark_shown(self, owner: str, event_id: str, channel: str) -> dict: ...
    def mark_read(self, owner: str, event_id: str) -> dict: ...
    def list_space_rules(self, owner: str, space_id: str) -> list[dict]: ...
    def create_space_rule(self, owner: str, space_id: str, *, ticker: str, cik: int, kind: str,
                          params: dict | None) -> dict: ...
    def change_space_rule_status(self, owner: str, space_id: str, rule_id: str, action: str, *,
                                 version: int | None = None) -> dict: ...


def _owner_uuid(owner: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(owner))
    except (TypeError, ValueError) as error:
        raise team.SpaceNotFound() from error


def validate_space_rule(ticker: str, kind: str, params: dict | None) -> tuple[str, dict]:
    if kind == "thesis_check_changed":
        # Thesis rules write grades into the rule owner's account; they stay personal.
        raise Invalid("thesis_check_changed rules are personal and cannot belong to a space")
    return validate_rule(ticker, kind, params)


def _public_event(event: dict, space_name: str | None = None) -> dict:
    public = {k: copy.deepcopy(v) for k, v in event.items() if k not in ("owner_id", "member_id")}
    public.setdefault("space_id", None)
    public["space_name"] = space_name
    return public


def _check_inbox(status: str, limit: int) -> None:
    if status not in INBOX_STATUSES:
        raise Invalid(f"status must be one of {', '.join(INBOX_STATUSES)}")
    if not 1 <= limit <= INBOX_LIMIT_MAX:
        raise Invalid(f"limit must be between 1 and {INBOX_LIMIT_MAX}")


# ------------------------------------------------------------------ memory --

class MemoryAlertStore:
    """Demo store: process memory only."""

    durable = False

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.rules: dict[str, dict] = {}
        self.changes: list[dict] = []
        self.watchlists: dict[tuple[str, str], dict] = {}
        self.events: dict[str, dict] = {}
        self._spaces: team.Spaces | None = None

    def bind_spaces(self, spaces: team.Spaces) -> None:
        """The memory work store's spaces (memberships, trail); bound by the route layer."""
        self._spaces = spaces

    @contextmanager
    def _space_tx(self) -> Iterator[Any]:
        """The spaces transaction first, then this store's lock, always in that order."""
        if self._spaces is None:
            yield None
            return
        with self._spaces.transaction() as tx:
            yield tx

    @staticmethod
    def _visible(tx, owner: str, event: dict) -> bool:
        if not event.get("space_id"):
            return True
        if tx is None:
            return False
        member = tx.member(uuid.UUID(event["member_id"]))
        return member is not None and member.status == "active" and str(member.owner_id) == owner

    @staticmethod
    def _space_name(tx, event: dict) -> str | None:
        if not event.get("space_id") or tx is None:
            return None
        space = tx.space(uuid.UUID(event["space_id"]), lock=False)
        return space.name if space else None

    # rules
    def _rule(self, owner: str, rule_id: str) -> dict:
        rule = self.rules.get(_uuid(rule_id))
        if rule is None or rule["owner_id"] is None or rule["owner_id"] != owner:
            raise NotFound("rule not found")
        return rule

    @staticmethod
    def _public_rule(rule: dict) -> dict:
        return {key: copy.deepcopy(value) for key, value in rule.items() if key != "owner_id"}

    def _audit(self, owner: str, rule_id: str, action: str, before: dict | None, after: dict) -> None:
        self.changes.append({"change_id": len(self.changes) + 1, "owner_id": owner, "rule_id": rule_id,
                             "action": action, "changed_at": _iso(_now()), "before": before, "after": after})

    def list_rules(self, owner: str) -> list[dict]:
        with self._lock:
            mine = [r for r in self.rules.values() if r["owner_id"] == owner]
            return [self._public_rule(r) for r in sorted(mine, key=lambda r: r["created_at"], reverse=True)]

    def create_rule(self, owner, *, ticker, cik, kind, params):
        ticker, params = validate_rule(ticker, kind, params)
        with self._lock:
            if sum(1 for r in self.rules.values() if r["owner_id"] == owner) >= MAX_RULES_PER_OWNER:
                raise TooMany(f"at most {MAX_RULES_PER_OWNER} rules per research account")
            now = _iso(_now())
            rule = {"rule_id": str(uuid.uuid4()), "owner_id": owner, "ticker": ticker, "cik": int(cik), "kind": kind,
                    "params": params, "status": "active", "effective_from": now, "created_at": now,
                    "updated_at": now, "version": 1}
            self.rules[rule["rule_id"]] = rule
            self._audit(owner, rule["rule_id"], "create", None, _audit_view(rule))
            return self._public_rule(rule)

    def edit_rule(self, owner, rule_id, *, version, params):
        with self._lock:
            rule = self._rule(owner, rule_id)
            if rule["status"] == "withdrawn":
                raise Conflict("a withdrawn rule cannot be edited")
            if rule["version"] != version:
                raise Conflict("the rule changed since it was read")
            _, normalized = validate_rule(rule["ticker"], rule["kind"], params)
            before = _audit_view(rule)
            rule.update(params=normalized, version=rule["version"] + 1, updated_at=_iso(_now()))
            self._audit(owner, rule["rule_id"], "edit", before, _audit_view(rule))
            return self._public_rule(rule)

    def change_status(self, owner, rule_id, action, *, version=None):
        if action not in ACTIONS:
            raise Invalid("action must be pause, resume or withdraw")
        with self._lock:
            rule = self._rule(owner, rule_id)
            if version is not None and rule["version"] != version:
                raise Conflict("the rule changed since it was read")
            required, target = ACTIONS[action]
            if rule["status"] == "withdrawn" or (required and rule["status"] != required):
                raise Conflict(f"a {rule['status']} rule cannot be {action}d")
            before = _audit_view(rule)
            rule.update(status=target, version=rule["version"] + 1, updated_at=_iso(_now()))
            self._audit(owner, rule["rule_id"], action, before, _audit_view(rule))
            return self._public_rule(rule)

    def rule_changes(self, owner, rule_id):
        with self._lock:
            rule = self._rule(owner, rule_id)
            return [{k: copy.deepcopy(v) for k, v in c.items() if k != "owner_id"}
                    for c in self.changes if c["rule_id"] == rule["rule_id"]]

    # watchlists
    def list_watchlists(self, owner):
        with self._lock:
            return [copy.deepcopy(w) for (o, _), w in sorted(self.watchlists.items(), key=lambda i: i[1]["created_at"])
                    if o == owner]

    def get_watchlist(self, owner, watchlist_id):
        with self._lock:
            found = self.watchlists.get((owner, _uuid(watchlist_id)))
            if found is None:
                raise NotFound("watchlist not found")
            return copy.deepcopy(found)

    def put_watchlist(self, owner, watchlist_id, *, name, tickers, version):
        name, tickers = validate_watchlist(name, tickers)
        key = (owner, _uuid(watchlist_id))
        with self._lock:
            current = self.watchlists.get(key)
            now = _iso(_now())
            if current is None:
                if version not in (None, 0):
                    raise Conflict("the watchlist does not exist at that version")
                if sum(1 for (o, _) in self.watchlists if o == owner) >= MAX_WATCHLISTS_PER_OWNER:
                    raise TooMany(f"at most {MAX_WATCHLISTS_PER_OWNER} watchlists per research account")
                current = {"watchlist_id": key[1], "name": name, "tickers": tickers, "version": 1,
                           "created_at": now, "updated_at": now}
                self.watchlists[key] = current
                return copy.deepcopy(current)
            if version != current["version"]:
                raise Conflict("the watchlist changed since it was read")
            current.update(name=name, tickers=tickers, version=current["version"] + 1, updated_at=now)
            return copy.deepcopy(current)

    # inbox
    def add_event(self, owner: str, event: dict) -> dict:
        """Demo and tests only: the evaluator writes events in Postgres."""
        with self._lock:
            stored = {"event_id": str(uuid.uuid4()), "owner_id": owner, "created_at": _iso(_now()),
                      "shown_at": None, "shown_channel": None, "read_at": None, **event}
            self.events[stored["event_id"]] = stored
            return {k: v for k, v in stored.items() if k != "owner_id"}

    def inbox(self, owner, *, status="all", limit=50, cursor=None):
        _check_inbox(status, limit)
        after = decode_cursor(cursor)
        with self._space_tx() as tx, self._lock:
            rows = [e for e in self.events.values() if e["owner_id"] == owner and self._visible(tx, owner, e)
                    and (status != "unseen" or e["shown_at"] is None)
                    and (status != "unread" or e["read_at"] is None)]
            rows.sort(key=lambda e: (e["created_at"], e["event_id"]), reverse=True)
            if after is not None:
                rows = [e for e in rows if (datetime.fromisoformat(e["created_at"].replace("Z", "+00:00")),
                                            e["event_id"]) < after]
            page = rows[:limit]
            next_cursor = (encode_cursor(datetime.fromisoformat(page[-1]["created_at"].replace("Z", "+00:00")),
                                         page[-1]["event_id"]) if len(rows) > limit else None)
            return {"events": [_public_event(e, self._space_name(tx, e)) for e in page], "next_cursor": next_cursor}

    def _event(self, tx, owner, event_id):
        event = self.events.get(_uuid(event_id))
        if event is None or event["owner_id"] != owner or not self._visible(tx, owner, event):
            raise NotFound("event not found")
        return event

    def mark_shown(self, owner, event_id, channel):
        if channel not in SHOWN_CHANNELS:
            raise Invalid("channel must be web or os")
        with self._space_tx() as tx, self._lock:
            event = self._event(tx, owner, event_id)
            if event["shown_at"] is None:
                event.update(shown_at=_iso(_now()), shown_channel=channel)
            return _public_event(event, self._space_name(tx, event))

    def mark_read(self, owner, event_id):
        with self._space_tx() as tx, self._lock:
            event = self._event(tx, owner, event_id)
            if event["read_at"] is None:
                event["read_at"] = _iso(_now())
            return _public_event(event, self._space_name(tx, event))

    # space rules
    def list_space_rules(self, owner, space_id):
        with self._space_tx() as tx:
            if tx is None:
                raise team.SpaceNotFound()
            space, _ = team.gate(tx, _owner_uuid(owner), space_id, "read", lock=False)
            with self._lock:
                mine = [r for r in self.rules.values() if r.get("space_id") == str(space.space_id)]
                return [self._public_rule(r) for r in sorted(mine, key=lambda r: r["created_at"], reverse=True)]

    def create_space_rule(self, owner, space_id, *, ticker, cik, kind, params):
        ticker, params = validate_space_rule(ticker, kind, params)
        with self._space_tx() as tx:
            if tx is None:
                raise team.SpaceNotFound()
            space, me = team.gate(tx, _owner_uuid(owner), space_id, "manage", lock=True)
            with self._lock:
                if sum(1 for r in self.rules.values() if r.get("space_id") == str(space.space_id)) >= MAX_RULES_PER_SPACE:
                    raise TooMany(f"at most {MAX_RULES_PER_SPACE} rules per space")
                if self._space_rules_by(tx, owner) >= MAX_RULES_PER_OWNER:
                    raise TooMany(SPACE_RULES_BY_OWNER_MESSAGE.format(limit=MAX_RULES_PER_OWNER))
                now = _iso(_now())
                rule = {"rule_id": str(uuid.uuid4()), "owner_id": None, "space_id": str(space.space_id),
                        "ticker": ticker, "cik": int(cik), "kind": kind, "params": params, "status": "active",
                        "effective_from": now, "created_at": now, "updated_at": now, "version": 1}
                self.rules[rule["rule_id"]] = rule
            team.append(tx, space.space_id, me, "rule_created", rule_id=rule["rule_id"], data=_audit_view(rule))
            return self._public_rule(rule)

    def _space_rules_by(self, tx, owner: str) -> int:
        """Space rules not withdrawn that any membership period of this owner created (S9 F2)."""
        owner_id, count = _owner_uuid(owner), 0
        for rule in self.rules.values():
            if not rule.get("space_id") or rule["status"] == "withdrawn":
                continue
            created = next((e for e in tx.events(uuid.UUID(rule["space_id"]), kinds=("rule_created",))
                            if e.rule_id is not None and str(e.rule_id) == rule["rule_id"]), None)
            actor = tx.member(created.actor_member_id) if created and created.actor_member_id else None
            count += actor is not None and actor.owner_id == owner_id
        return count

    def change_space_rule_status(self, owner, space_id, rule_id, action, *, version=None):
        if action not in ACTIONS:
            raise Invalid("action must be pause, resume or withdraw")
        with self._space_tx() as tx:
            if tx is None:
                raise team.SpaceNotFound()
            space, me = team.gate(tx, _owner_uuid(owner), space_id, "manage", lock=True)
            with self._lock:
                rule = self.rules.get(_uuid(rule_id))
                if rule is None or rule.get("space_id") != str(space.space_id):
                    raise NotFound("rule not found")
                if version is not None and rule["version"] != version:
                    raise Conflict("the rule changed since it was read")
                required, target = ACTIONS[action]
                if rule["status"] == "withdrawn" or (required and rule["status"] != required):
                    raise Conflict(f"a {rule['status']} rule cannot be {action}d")
                before = _audit_view(rule)
                rule.update(status=target, version=rule["version"] + 1, updated_at=_iso(_now()))
            team.append(tx, space.space_id, me, SPACE_RULE_EVENTS[action], rule_id=rule["rule_id"],
                        data={"before": before, "after": _audit_view(rule)})
            return self._public_rule(rule)

    def add_space_event(self, space_id: str, rule_id: str, event: dict) -> int:
        """Demo and tests only: the fan-out the evaluator's insert performs, one row per active member."""
        with self._space_tx() as tx, self._lock:
            members = [m for m in tx.members(uuid.UUID(space_id)) if m.status == "active" and m.owner_id] if tx else []
            created = 0
            for member in members:
                owner = str(member.owner_id)
                if any(e["rule_id"] == rule_id and e["owner_id"] == owner and e.get("dedupe_key") == event.get("dedupe_key")
                       for e in self.events.values()):
                    continue
                stored = {"event_id": str(uuid.uuid4()), "owner_id": owner, "created_at": _iso(_now()),
                          "shown_at": None, "shown_channel": None, "read_at": None, **copy.deepcopy(event),
                          "rule_id": rule_id, "space_id": space_id, "member_id": str(member.member_id)}
                self.events[stored["event_id"]] = stored
                created += 1
            return created

    def delete_space(self, space_id: str) -> None:
        """Mirror of the Postgres cascade from work_spaces."""
        with self._lock:
            self.rules = {k: v for k, v in self.rules.items() if v.get("space_id") != space_id}
            self.events = {k: v for k, v in self.events.items() if v.get("space_id") != space_id}

    def prune_spaces(self) -> None:
        """Drop space rules and events of spaces that no longer exist (after a demo account deletion)."""
        with self._space_tx() as tx, self._lock:
            gone = {r["space_id"] for r in self.rules.values() if r.get("space_id")} | {
                e["space_id"] for e in self.events.values() if e.get("space_id")}
            gone = {sid for sid in gone if tx is None or tx.space(uuid.UUID(sid), lock=False) is None}
            self.rules = {k: v for k, v in self.rules.items() if v.get("space_id") not in gone}
            self.events = {k: v for k, v in self.events.items() if v.get("space_id") not in gone}

    def delete_owner(self, owner: str) -> None:
        """Mirror of the Postgres cascade, for the demo owner deletion."""
        with self._lock:
            self.rules = {k: v for k, v in self.rules.items() if v["owner_id"] is None or v["owner_id"] != owner}
            self.changes = [c for c in self.changes if c["owner_id"] != owner]
            self.watchlists = {k: v for k, v in self.watchlists.items() if k[0] != owner}
            self.events = {k: v for k, v in self.events.items() if v["owner_id"] != owner}


def _audit_view(rule: dict) -> dict:
    return {"ticker": rule["ticker"], "kind": rule["kind"], "params": copy.deepcopy(rule["params"]),
            "status": rule["status"], "version": rule["version"]}


# ---------------------------------------------------------------- postgres --

_RULE_COLUMNS = ("rule_id::text, ticker, cik, kind, params, status, effective_from, created_at, updated_at, version, "
                 "space_id::text")
_EVENT_COLUMNS = ("e.event_id::text, e.rule_id::text, e.kind, e.ticker, e.title, e.body, e.accession, e.form, e.items, "
                  "e.accepted_at, e.discovered_at, e.created_at, e.shown_at, e.shown_channel, e.read_at, e.source_url, "
                  "e.explanation, e.space_id::text, (select s.name from work_spaces s where s.space_id = e.space_id)")
# An event from a space rule is visible only while the membership period that
# received it is active (PHASE-9-SPEC D9.5); personal events are unaffected.
_EVENT_VISIBLE = ("(e.space_id is null or exists (select 1 from space_members m where m.member_id = e.member_id "
                  "and m.owner_id = e.owner_id and m.status = 'active'))")
_WATCHLIST_COLUMNS = "watchlist_id::text, name, tickers, version, created_at, updated_at"


def _rule_row(row) -> dict:
    keys = ("rule_id", "ticker", "cik", "kind", "params", "status", "effective_from", "created_at", "updated_at",
            "version", "space_id")
    rule = dict(zip(keys, row))
    for key in ("effective_from", "created_at", "updated_at"):
        rule[key] = _iso(rule[key])
    rule["cik"] = int(rule["cik"])
    return rule


def _event_row(row) -> dict:
    keys = ("event_id", "rule_id", "kind", "ticker", "title", "body", "accession", "form", "items", "accepted_at",
            "discovered_at", "created_at", "shown_at", "shown_channel", "read_at", "source_url", "explanation",
            "space_id", "space_name")
    event = dict(zip(keys, row))
    for key in ("accepted_at", "discovered_at", "created_at", "shown_at", "read_at"):
        event[key] = _iso(event[key])
    event["items"] = list(event["items"] or [])
    return event


def _watchlist_row(row) -> dict:
    keys = ("watchlist_id", "name", "tickers", "version", "created_at", "updated_at")
    watchlist = dict(zip(keys, row))
    watchlist["created_at"], watchlist["updated_at"] = _iso(watchlist["created_at"]), _iso(watchlist["updated_at"])
    watchlist["tickers"] = list(watchlist["tickers"] or [])
    return watchlist


class PostgresAlertStore:
    """sql/018 on the work database. ``connect`` returns a context-managed psycopg connection."""

    durable = True

    def __init__(self, connect: Callable[[], Any]) -> None:
        self._connect = connect

    def _audit(self, connection, owner, rule_id, action, before, after) -> None:
        connection.execute(
            """insert into alert_rule_changes (owner_id, rule_id, action, before, after)
               values (%s, %s, %s, %s, %s)""",
            (owner, rule_id, action, Jsonb(before) if before is not None else None, Jsonb(after)))

    def _locked_rule(self, connection, owner, rule_id) -> dict:
        row = connection.execute(
            f"select {_RULE_COLUMNS} from alert_rules where rule_id = %s and owner_id = %s for update",
            (_uuid(rule_id), _uuid(owner))).fetchone()
        if row is None:
            raise NotFound("rule not found")
        return _rule_row(row)

    def list_rules(self, owner):
        with self._connect() as connection:
            return [_rule_row(r) for r in connection.execute(
                f"select {_RULE_COLUMNS} from alert_rules where owner_id = %s order by created_at desc, rule_id",
                (_uuid(owner),)).fetchall()]

    def create_rule(self, owner, *, ticker, cik, kind, params):
        ticker, params = validate_rule(ticker, kind, params)
        rule_id = str(uuid.uuid4())
        with self._connect() as connection:
            # Serialize one owner's creates so the quota cannot be raced.
            connection.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"alert_rules:{owner}",))
            count = connection.execute("select count(*) from alert_rules where owner_id = %s",
                                       (_uuid(owner),)).fetchone()[0]
            if count >= MAX_RULES_PER_OWNER:
                raise TooMany(f"at most {MAX_RULES_PER_OWNER} rules per research account")
            row = connection.execute(
                f"""insert into alert_rules (rule_id, owner_id, ticker, cik, kind, params)
                    values (%s, %s, %s, %s, %s, %s) returning {_RULE_COLUMNS}""",
                (rule_id, _uuid(owner), ticker, int(cik), kind, Jsonb(params))).fetchone()
            rule = _rule_row(row)
            self._audit(connection, owner, rule_id, "create", None, _audit_view(rule))
            return rule

    def edit_rule(self, owner, rule_id, *, version, params):
        with self._connect() as connection:
            rule = self._locked_rule(connection, owner, rule_id)
            if rule["status"] == "withdrawn":
                raise Conflict("a withdrawn rule cannot be edited")
            if rule["version"] != version:
                raise Conflict("the rule changed since it was read")
            _, normalized = validate_rule(rule["ticker"], rule["kind"], params)
            row = connection.execute(
                f"""update alert_rules set params = %s, version = version + 1, updated_at = now()
                    where rule_id = %s returning {_RULE_COLUMNS}""",
                (Jsonb(normalized), rule["rule_id"])).fetchone()
            updated = _rule_row(row)
            self._audit(connection, owner, rule["rule_id"], "edit", _audit_view(rule), _audit_view(updated))
            return updated

    def change_status(self, owner, rule_id, action, *, version=None):
        if action not in ACTIONS:
            raise Invalid("action must be pause, resume or withdraw")
        with self._connect() as connection:
            rule = self._locked_rule(connection, owner, rule_id)
            if version is not None and rule["version"] != version:
                raise Conflict("the rule changed since it was read")
            required, target = ACTIONS[action]
            if rule["status"] == "withdrawn" or (required and rule["status"] != required):
                raise Conflict(f"a {rule['status']} rule cannot be {action}d")
            row = connection.execute(
                f"""update alert_rules set status = %s, version = version + 1, updated_at = now()
                    where rule_id = %s returning {_RULE_COLUMNS}""", (target, rule["rule_id"])).fetchone()
            updated = _rule_row(row)
            self._audit(connection, owner, rule["rule_id"], action, _audit_view(rule), _audit_view(updated))
            return updated

    def rule_changes(self, owner, rule_id):
        with self._connect() as connection:
            if connection.execute("select 1 from alert_rules where rule_id = %s and owner_id = %s",
                                  (_uuid(rule_id), _uuid(owner))).fetchone() is None:
                raise NotFound("rule not found")
            rows = connection.execute(
                """select change_id, rule_id::text, action, changed_at, before, after from alert_rule_changes
                   where rule_id = %s and owner_id = %s order by change_id""",
                (_uuid(rule_id), _uuid(owner))).fetchall()
            return [{"change_id": r[0], "rule_id": r[1], "action": r[2], "changed_at": _iso(r[3]),
                     "before": r[4], "after": r[5]} for r in rows]

    def list_watchlists(self, owner):
        with self._connect() as connection:
            return [_watchlist_row(r) for r in connection.execute(
                f"select {_WATCHLIST_COLUMNS} from watchlists where owner_id = %s order by created_at, watchlist_id",
                (_uuid(owner),)).fetchall()]

    def get_watchlist(self, owner, watchlist_id):
        with self._connect() as connection:
            row = connection.execute(
                f"select {_WATCHLIST_COLUMNS} from watchlists where owner_id = %s and watchlist_id = %s",
                (_uuid(owner), _uuid(watchlist_id))).fetchone()
            if row is None:
                raise NotFound("watchlist not found")
            return _watchlist_row(row)

    def put_watchlist(self, owner, watchlist_id, *, name, tickers, version):
        name, tickers = validate_watchlist(name, tickers)
        owner_id, list_id = _uuid(owner), _uuid(watchlist_id)
        with self._connect() as connection:
            connection.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"watchlists:{owner_id}",))
            current = connection.execute(
                "select version from watchlists where owner_id = %s and watchlist_id = %s for update",
                (owner_id, list_id)).fetchone()
            if current is None:
                if version not in (None, 0):
                    raise Conflict("the watchlist does not exist at that version")
                count = connection.execute("select count(*) from watchlists where owner_id = %s",
                                           (owner_id,)).fetchone()[0]
                if count >= MAX_WATCHLISTS_PER_OWNER:
                    raise TooMany(f"at most {MAX_WATCHLISTS_PER_OWNER} watchlists per research account")
                row = connection.execute(
                    f"""insert into watchlists (owner_id, watchlist_id, name, tickers)
                        values (%s, %s, %s, %s) returning {_WATCHLIST_COLUMNS}""",
                    (owner_id, list_id, name, tickers)).fetchone()
                return _watchlist_row(row)
            if version != current[0]:
                raise Conflict("the watchlist changed since it was read")
            row = connection.execute(
                f"""update watchlists set name = %s, tickers = %s, version = version + 1, updated_at = now()
                    where owner_id = %s and watchlist_id = %s returning {_WATCHLIST_COLUMNS}""",
                (name, tickers, owner_id, list_id)).fetchone()
            return _watchlist_row(row)

    def inbox(self, owner, *, status="all", limit=50, cursor=None):
        _check_inbox(status, limit)
        after = decode_cursor(cursor)
        where = ["e.owner_id = %s", _EVENT_VISIBLE]
        params: list[Any] = [_uuid(owner)]
        if status == "unseen":
            where.append("e.shown_at is null")
        elif status == "unread":
            where.append("e.read_at is null")
        if after is not None:
            where.append("(e.created_at, e.event_id) < (%s, %s::uuid)")
            params.extend(after)
        with self._connect() as connection:
            rows = connection.execute(
                f"""select {_EVENT_COLUMNS} from alert_events e where {' and '.join(where)}
                    order by e.created_at desc, e.event_id desc limit %s""", (*params, limit + 1)).fetchall()
        events = [_event_row(r) for r in rows[:limit]]
        next_cursor = None
        if len(rows) > limit:
            last = rows[limit - 1]
            next_cursor = encode_cursor(last[11], last[0])
        return {"events": events, "next_cursor": next_cursor}

    def mark_shown(self, owner, event_id, channel):
        if channel not in SHOWN_CHANNELS:
            raise Invalid("channel must be web or os")
        with self._connect() as connection:
            row = connection.execute(
                f"""update alert_events e set shown_at = coalesce(e.shown_at, now()),
                           shown_channel = coalesce(e.shown_channel, %s)
                    where e.event_id = %s and e.owner_id = %s and {_EVENT_VISIBLE} returning {_EVENT_COLUMNS}""",
                (channel, _uuid(event_id), _uuid(owner))).fetchone()
            if row is None:
                raise NotFound("event not found")
            return _event_row(row)

    def mark_read(self, owner, event_id):
        with self._connect() as connection:
            row = connection.execute(
                f"""update alert_events e set read_at = coalesce(e.read_at, now())
                    where e.event_id = %s and e.owner_id = %s and {_EVENT_VISIBLE} returning {_EVENT_COLUMNS}""",
                (_uuid(event_id), _uuid(owner))).fetchone()
            if row is None:
                raise NotFound("event not found")
            return _event_row(row)

    # space rules: the gate, the rule row and the trail event share one transaction.
    def list_space_rules(self, owner, space_id):
        from fa.user_work.spaces_postgres import PostgresSpaceTx

        with self._connect() as connection:
            space, _ = team.gate(PostgresSpaceTx(connection), _owner_uuid(owner), space_id, "read", lock=False)
            return [_rule_row(r) for r in connection.execute(
                f"select {_RULE_COLUMNS} from alert_rules where space_id = %s order by created_at desc, rule_id",
                (space.space_id,)).fetchall()]

    def create_space_rule(self, owner, space_id, *, ticker, cik, kind, params):
        from fa.user_work.spaces_postgres import PostgresSpaceTx

        ticker, params = validate_space_rule(ticker, kind, params)
        rule_id = str(uuid.uuid4())
        with self._connect() as connection:
            tx = PostgresSpaceTx(connection)
            space, me = team.gate(tx, _owner_uuid(owner), space_id, "manage", lock=True)
            count = connection.execute("select count(*) from alert_rules where space_id = %s",
                                       (space.space_id,)).fetchone()[0]
            if count >= MAX_RULES_PER_SPACE:
                raise TooMany(f"at most {MAX_RULES_PER_SPACE} rules per space")
            # S9 F2: serialised with this owner's other rule creates (the personal create's lock key).
            connection.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"alert_rules:{owner}",))
            if connection.execute(_SPACE_RULES_BY_OWNER, (_owner_uuid(owner),)).fetchone()[0] >= MAX_RULES_PER_OWNER:
                raise TooMany(SPACE_RULES_BY_OWNER_MESSAGE.format(limit=MAX_RULES_PER_OWNER))
            row = connection.execute(
                f"""insert into alert_rules (rule_id, space_id, ticker, cik, kind, params)
                    values (%s, %s, %s, %s, %s, %s) returning {_RULE_COLUMNS}""",
                (rule_id, space.space_id, ticker, int(cik), kind, Jsonb(params))).fetchone()
            rule = _rule_row(row)
            team.append(tx, space.space_id, me, "rule_created", rule_id=rule_id, data=_audit_view(rule))
            return rule

    def change_space_rule_status(self, owner, space_id, rule_id, action, *, version=None):
        from fa.user_work.spaces_postgres import PostgresSpaceTx

        if action not in ACTIONS:
            raise Invalid("action must be pause, resume or withdraw")
        with self._connect() as connection:
            tx = PostgresSpaceTx(connection)
            space, me = team.gate(tx, _owner_uuid(owner), space_id, "manage", lock=True)
            found = connection.execute(
                f"select {_RULE_COLUMNS} from alert_rules where rule_id = %s and space_id = %s for update",
                (_uuid(rule_id), space.space_id)).fetchone()
            if found is None:
                raise NotFound("rule not found")
            rule = _rule_row(found)
            if version is not None and rule["version"] != version:
                raise Conflict("the rule changed since it was read")
            required, target = ACTIONS[action]
            if rule["status"] == "withdrawn" or (required and rule["status"] != required):
                raise Conflict(f"a {rule['status']} rule cannot be {action}d")
            row = connection.execute(
                f"""update alert_rules set status = %s, version = version + 1, updated_at = now()
                    where rule_id = %s returning {_RULE_COLUMNS}""", (target, rule["rule_id"])).fetchone()
            updated = _rule_row(row)
            team.append(tx, space.space_id, me, SPACE_RULE_EVENTS[action], rule_id=rule["rule_id"],
                        data={"before": _audit_view(rule), "after": _audit_view(updated)})
            return updated
