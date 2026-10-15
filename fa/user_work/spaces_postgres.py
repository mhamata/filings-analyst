"""Team-space storage primitives on Postgres (sql/work/020), one connection = one transaction.

Used by :class:`fa.user_work.postgres.PostgresWorkStore` and by the Postgres
alert store for space rules, so a rule change and its trail event commit
together under the space row lock.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta

import psycopg
from psycopg.types.json import Jsonb

from fa.user_work.models import StoredRecord
from fa.user_work.spaces import Event, Invite, Item, Member, Space, utc_now

_SPACE = "space_id, name, created_at, next_seq"
_MEMBER = "member_id, space_id, owner_id, display_name, role, status, joined_at, ended_at, invited_by"
_INVITE = "invite_id, space_id, code_hash, role, created_by, created_at, expires_at, used_at, used_by, revoked_at"
_ITEM = ("item_id, space_id, shared_by, source_record_id, kind, subject, lineage_id, supersedes_item_id, "
         "schema_version, client_created_at, source_created_at, created_at, body_sha256, body_chars")
_EVENT = ("event_id, space_id, seq, at, actor_member_id, kind, item_id, item_sha256, target_member_id, invite_id, "
          "rule_id, role, text, data")


def _space(row) -> Space | None:
    return Space(*row) if row else None


def _member(row) -> Member | None:
    return Member(*row) if row else None


def _invite(row) -> Invite | None:
    if row is None:
        return None
    values = list(row)
    values[2] = bytes(values[2])
    return Invite(*values)


def _item(row) -> Item:
    values = list(row)
    values[12] = bytes(values[12])
    return Item(*values)


def _event(row) -> Event:
    values = list(row)
    values[7] = bytes(values[7]) if values[7] is not None else None
    values[13] = dict(values[13] or {})
    return Event(*values)


class PostgresSpaceTx:
    def __init__(self, connection: psycopg.Connection) -> None:
        self.connection = connection

    def _one(self, sql: str, params: tuple = ()):
        return self.connection.execute(sql, params).fetchone()

    def _all(self, sql: str, params: tuple = ()):
        return self.connection.execute(sql, params).fetchall()

    def now(self) -> datetime:
        return utc_now()

    def lock_owner(self, owner_id: uuid.UUID) -> None:
        self._one("select 1 from work_owners where owner_id = %s for update", (owner_id,))

    def space(self, space_id: uuid.UUID, *, lock: bool) -> Space | None:
        return _space(self._one(f"select {_SPACE} from work_spaces where space_id = %s"
                                f"{' for update' if lock else ''}", (space_id,)))

    def insert_space(self, space: Space) -> None:
        self.connection.execute("insert into work_spaces (space_id, name, created_at, next_seq) values (%s, %s, %s, %s)",
                                (space.space_id, space.name, space.created_at, space.next_seq))

    def delete_space(self, space_id: uuid.UUID) -> None:
        # The purge path for a space: the flag is local to this transaction.
        self.connection.execute("select set_config('fa.work_purge', 'on', true)")
        self.connection.execute("delete from work_spaces where space_id = %s", (space_id,))

    def take_seq(self, space_id: uuid.UUID) -> int:
        return int(self._one("update work_spaces set next_seq = next_seq + 1 where space_id = %s "
                             "returning next_seq - 1", (space_id,))[0])

    def active_member(self, space_id: uuid.UUID, owner_id: uuid.UUID) -> Member | None:
        return _member(self._one(f"select {_MEMBER} from space_members where space_id = %s and owner_id = %s "
                                 "and status = 'active'", (space_id, owner_id)))

    def member(self, member_id: uuid.UUID) -> Member | None:
        return _member(self._one(f"select {_MEMBER} from space_members where member_id = %s", (member_id,)))

    def members(self, space_id: uuid.UUID) -> list[Member]:
        return [Member(*r) for r in self._all(f"select {_MEMBER} from space_members where space_id = %s", (space_id,))]

    def insert_member(self, member: Member) -> None:
        self.connection.execute(f"insert into space_members ({_MEMBER}) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                                (member.member_id, member.space_id, member.owner_id, member.display_name, member.role,
                                 member.status, member.joined_at, member.ended_at, member.invited_by))

    def update_member(self, member: Member) -> None:
        self.connection.execute("update space_members set owner_id = %s, display_name = %s, role = %s, status = %s, "
                                "ended_at = %s where member_id = %s",
                                (member.owner_id, member.display_name, member.role, member.status, member.ended_at,
                                 member.member_id))

    def owner_memberships(self, owner_id: uuid.UUID) -> list[Member]:
        return [Member(*r) for r in self._all(f"select {_MEMBER} from space_members where owner_id = %s", (owner_id,))]

    def scrub_owner(self, owner_id: uuid.UUID) -> None:
        self.connection.execute("update space_members set owner_id = null, display_name = null where owner_id = %s",
                                (owner_id,))

    def spaces_created_since(self, owner_id: uuid.UUID, since: datetime) -> int:
        # sql/work/021: the creation log survives the purge of the spaces it counts (S9 F3).
        return int(self._one("select count(*) from space_creations where owner_id = %s and created_at >= %s",
                             (owner_id, since))[0])

    def record_space_creation(self, owner_id: uuid.UUID, at: datetime) -> None:
        self.connection.execute("delete from space_creations where owner_id = %s and created_at < %s",
                                (owner_id, at - timedelta(days=2)))
        self.connection.execute("insert into space_creations (owner_id, created_at) values (%s, %s)", (owner_id, at))

    def insert_invite(self, invite: Invite) -> None:
        self.connection.execute(f"insert into space_invites ({_INVITE}) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                                (invite.invite_id, invite.space_id, invite.code_hash, invite.role, invite.created_by,
                                 invite.created_at, invite.expires_at, invite.used_at, invite.used_by, invite.revoked_at))

    def invite_by_hash(self, code_hash: bytes) -> Invite | None:
        return _invite(self._one(f"select {_INVITE} from space_invites where code_hash = %s", (code_hash,)))

    def invites(self, space_id: uuid.UUID) -> list[Invite]:
        return [_invite(r) for r in self._all(f"select {_INVITE} from space_invites where space_id = %s",  # type: ignore[misc]
                                              (space_id,))]

    def update_invite(self, invite: Invite) -> None:
        self.connection.execute("update space_invites set used_at = %s, used_by = %s, revoked_at = %s where invite_id = %s",
                                (invite.used_at, invite.used_by, invite.revoked_at, invite.invite_id))

    def insert_item(self, item: Item) -> None:
        self.connection.execute(
            f"insert into space_items ({_ITEM}, body) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (item.item_id, item.space_id, item.shared_by, item.source_record_id, item.kind, item.subject, item.lineage_id,
             item.supersedes_item_id, item.schema_version, item.client_created_at, item.source_created_at,
             item.created_at, item.body_sha256, item.body_chars, item.body))

    def items(self, space_id: uuid.UUID) -> list[Item]:
        return [_item(r) for r in self._all(f"select {_ITEM} from space_items where space_id = %s", (space_id,))]

    def item(self, space_id: uuid.UUID, item_id: uuid.UUID, *, body: bool) -> Item | None:
        row = self._one(f"select {_ITEM}{', body' if body else ''} from space_items where space_id = %s and item_id = %s",
                        (space_id, item_id))
        return _item(row) if row else None

    def item_by_sha(self, space_id: uuid.UUID, sha256: bytes) -> Item | None:
        row = self._one(f"select {_ITEM} from space_items where space_id = %s and body_sha256 = %s", (space_id, sha256))
        return _item(row) if row else None

    def item_usage(self, space_id: uuid.UUID) -> tuple[int, int]:
        count, chars = self._one("select count(*), coalesce(sum(body_chars), 0) from space_items where space_id = %s",
                                 (space_id,))
        return int(count), int(chars)

    def insert_event(self, event: Event) -> None:
        self.connection.execute(
            f"insert into space_events ({_EVENT}) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (event.event_id, event.space_id, event.seq, event.at, event.actor_member_id, event.kind, event.item_id,
             event.item_sha256, event.target_member_id, event.invite_id, event.rule_id, event.role, event.text,
             Jsonb(event.data)))

    def events(self, space_id: uuid.UUID, *, item_id: uuid.UUID | None = None, after_seq: int | None = None,
               kinds: Iterable[str] | None = None, limit: int | None = None) -> list[Event]:
        clauses, params = ["space_id = %s"], [space_id]
        if item_id is not None:
            clauses.append("item_id = %s")
            params.append(item_id)
        if after_seq is not None:
            clauses.append("seq > %s")
            params.append(after_seq)
        if kinds is not None:
            clauses.append("kind = any(%s)")
            params.append(list(kinds))
        sql = f"select {_EVENT} from space_events where {' and '.join(clauses)} order by seq"
        if limit is not None:
            sql += " limit %s"
            params.append(limit)
        return [_event(r) for r in self._all(sql, tuple(params))]

    def latest_seq(self, space_id: uuid.UUID) -> int:
        row = self._one("select next_seq - 1 from work_spaces where space_id = %s", (space_id,))
        return int(row[0]) if row else 0

    def source_record(self, owner_id: uuid.UUID, record_id: str) -> StoredRecord | None:
        from fa.user_work.postgres import _META_COLUMNS, _meta

        row = self._one(f"select {_META_COLUMNS}, r.body from work_records r where r.owner_id = %s and r.record_id = %s",
                        (owner_id, record_id))
        return StoredRecord(meta=_meta(row), body=row[12]) if row else None

    def owner_usage(self, owner_id: uuid.UUID) -> tuple[int, int]:
        count, chars = self._one("select count(*), coalesce(sum(body_chars), 0) from work_records where owner_id = %s",
                                 (owner_id,))
        return int(count), int(chars)

    def shared_usage(self, owner_id: uuid.UUID) -> tuple[int, int]:
        """Copies shared by any membership period of this owner, in every space (S9 F2)."""
        count, chars = self._one("select count(*), coalesce(sum(i.body_chars), 0) from space_items i "
                                 "join space_members m on m.member_id = i.shared_by where m.owner_id = %s", (owner_id,))
        return int(count), int(chars)
