"""Team spaces in process memory (demo mode and unit tests); not durable.

Runs under the memory work store's lock. A transaction that raises restores
the state it started from, so a refused write leaves nothing behind.
"""
from __future__ import annotations

import copy
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta

from fa.user_work.models import StoredRecord
from fa.user_work.spaces import Event, Invite, Item, Member, Space, utc_now


class MemorySpaceState:
    def __init__(self) -> None:
        self.spaces: dict[uuid.UUID, Space] = {}
        self.members: dict[uuid.UUID, Member] = {}
        self.invites: dict[uuid.UUID, Invite] = {}
        self.items: dict[uuid.UUID, Item] = {}
        self.events: dict[uuid.UUID, list[Event]] = {}
        self.creations: list[tuple[uuid.UUID, datetime]] = []  # sql/work/021 (S9 F3)

    def snapshot(self) -> tuple:
        return (dict(self.spaces), dict(self.members), dict(self.invites), dict(self.items),
                {key: list(value) for key, value in self.events.items()}, list(self.creations))

    def restore(self, saved: tuple) -> None:
        self.spaces, self.members, self.invites, self.items, self.events, self.creations = saved


class MemorySpaceTx:
    def __init__(self, state: MemorySpaceState, source: Callable[[uuid.UUID, str], StoredRecord | None],
                 usage: Callable[[uuid.UUID], tuple[int, int]] | None = None) -> None:
        self.state = state
        self._source = source
        self._usage = usage

    def now(self) -> datetime:
        return utc_now()

    def lock_owner(self, owner_id: uuid.UUID) -> None:
        return None  # the store lock already serialises everything

    def space(self, space_id: uuid.UUID, *, lock: bool) -> Space | None:
        return self.state.spaces.get(space_id)

    def insert_space(self, space: Space) -> None:
        self.state.spaces[space.space_id] = space
        self.state.events[space.space_id] = []

    def delete_space(self, space_id: uuid.UUID) -> None:
        state = self.state
        state.spaces.pop(space_id, None)
        state.events.pop(space_id, None)
        for table in (state.members, state.invites, state.items):
            for key in [key for key, row in table.items() if row.space_id == space_id]:
                del table[key]

    def take_seq(self, space_id: uuid.UUID) -> int:
        space = self.state.spaces[space_id]
        self.state.spaces[space_id] = replace(space, next_seq=space.next_seq + 1)
        return space.next_seq

    def active_member(self, space_id: uuid.UUID, owner_id: uuid.UUID) -> Member | None:
        return next((m for m in self.state.members.values() if m.space_id == space_id and m.owner_id == owner_id
                     and m.status == "active"), None)

    def member(self, member_id: uuid.UUID) -> Member | None:
        return self.state.members.get(member_id)

    def members(self, space_id: uuid.UUID) -> list[Member]:
        return [m for m in self.state.members.values() if m.space_id == space_id]

    def insert_member(self, member: Member) -> None:
        self.state.members[member.member_id] = member

    def update_member(self, member: Member) -> None:
        self.state.members[member.member_id] = member

    def owner_memberships(self, owner_id: uuid.UUID) -> list[Member]:
        return [m for m in self.state.members.values() if m.owner_id == owner_id]

    def scrub_owner(self, owner_id: uuid.UUID) -> None:
        for member in self.owner_memberships(owner_id):
            self.state.members[member.member_id] = replace(member, owner_id=None, display_name=None)
        # The Postgres creation log cascades with the owner row; account deletion is the only caller.
        self.state.creations = [row for row in self.state.creations if row[0] != owner_id]

    def spaces_created_since(self, owner_id: uuid.UUID, since: datetime) -> int:
        return sum(1 for owner, at in self.state.creations if owner == owner_id and at >= since)

    def record_space_creation(self, owner_id: uuid.UUID, at: datetime) -> None:
        self.state.creations = [row for row in self.state.creations if row[1] >= at - timedelta(days=2)]
        self.state.creations.append((owner_id, at))

    def insert_invite(self, invite: Invite) -> None:
        self.state.invites[invite.invite_id] = invite

    def invite_by_hash(self, code_hash: bytes) -> Invite | None:
        return next((i for i in self.state.invites.values() if i.code_hash == code_hash), None)

    def invites(self, space_id: uuid.UUID) -> list[Invite]:
        return [i for i in self.state.invites.values() if i.space_id == space_id]

    def update_invite(self, invite: Invite) -> None:
        self.state.invites[invite.invite_id] = invite

    def insert_item(self, item: Item) -> None:
        if any(i.space_id == item.space_id and i.body_sha256 == item.body_sha256 for i in self.state.items.values()):
            raise RuntimeError("duplicate item bytes in a space")
        self.state.items[item.item_id] = item

    def items(self, space_id: uuid.UUID) -> list[Item]:
        return [replace(i, body=None) for i in self.state.items.values() if i.space_id == space_id]

    def item(self, space_id: uuid.UUID, item_id: uuid.UUID, *, body: bool) -> Item | None:
        item = self.state.items.get(item_id)
        if item is None or item.space_id != space_id:
            return None
        return item if body else replace(item, body=None)

    def item_by_sha(self, space_id: uuid.UUID, sha256: bytes) -> Item | None:
        return next((replace(i, body=None) for i in self.state.items.values()
                     if i.space_id == space_id and i.body_sha256 == sha256), None)

    def item_usage(self, space_id: uuid.UUID) -> tuple[int, int]:
        rows = [i for i in self.state.items.values() if i.space_id == space_id]
        return len(rows), sum(i.body_chars for i in rows)

    def insert_event(self, event: Event) -> None:
        self.state.events.setdefault(event.space_id, []).append(replace(event, data=copy.deepcopy(event.data)))

    def events(self, space_id: uuid.UUID, *, item_id: uuid.UUID | None = None, after_seq: int | None = None,
               kinds: Iterable[str] | None = None, limit: int | None = None) -> list[Event]:
        wanted = set(kinds) if kinds is not None else None
        rows = [e for e in self.state.events.get(space_id, [])
                if (item_id is None or e.item_id == item_id) and (after_seq is None or e.seq > after_seq)
                and (wanted is None or e.kind in wanted)]
        rows.sort(key=lambda e: e.seq)
        return rows[:limit] if limit is not None else rows

    def latest_seq(self, space_id: uuid.UUID) -> int:
        space = self.state.spaces.get(space_id)
        return space.next_seq - 1 if space else 0

    def source_record(self, owner_id: uuid.UUID, record_id: str) -> StoredRecord | None:
        return self._source(owner_id, record_id)

    def owner_usage(self, owner_id: uuid.UUID) -> tuple[int, int]:
        return self._usage(owner_id) if self._usage is not None else (0, 0)

    def shared_usage(self, owner_id: uuid.UUID) -> tuple[int, int]:
        mine = {m.member_id for m in self.owner_memberships(owner_id)}
        rows = [i for i in self.state.items.values() if i.shared_by in mine]
        return len(rows), sum(i.body_chars for i in rows)


def memory_transaction(lock, state: MemorySpaceState, source: Callable[[uuid.UUID, str], StoredRecord | None],
                       usage: Callable[[uuid.UUID], tuple[int, int]] | None = None):
    @contextmanager
    def transaction() -> Iterator[MemorySpaceTx]:
        with lock:
            saved = state.snapshot()
            try:
                yield MemorySpaceTx(state, source, usage)
            except BaseException:
                state.restore(saved)
                raise
    return transaction
