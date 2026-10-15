"""Team spaces: shared exact versions, roles, review trails (PHASE-9-SPEC D9.1-D9.6).

The rules live here once; two backends supply the storage primitives
(:class:`SpaceTx`): process memory (``spaces_memory``, demo mode and unit
tests) and Postgres (``spaces_postgres``, sql/work/020).

Every write runs in one transaction that first locks the space row, then
resolves the caller's *active* membership and role inside that transaction,
then takes the next gap-free ``seq`` from the space row and appends exactly
one ``space_events`` row. Writes to one space are therefore serialised, and a
member's write can never follow that member's revocation in ``seq`` order.

A caller who is not an active member gets :class:`SpaceNotFound`, exactly as
for a space that does not exist; an active member whose role lacks the
capability gets :class:`RoleForbidden`. Nothing caches a membership.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import unicodedata
import uuid
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from fa.user_work.models import RECORD_ID, Limits, StoredRecord, WorkError

ROLES = ("viewer", "author", "reviewer", "admin")
MEMBER_STATUSES = ("active", "revoked", "left", "removed")
SHAREABLE_KINDS = frozenset({"investigation_version", "note_version", "thesis_version", "thesis_grade",
                             "answer_snapshot", "pin_snapshot"})
EVENT_KINDS = ("space_created", "invite_created", "invite_revoked", "member_joined", "role_changed",
               "member_revoked", "member_left", "member_removed", "item_shared", "item_retracted",
               "review_requested", "comment", "approved", "changes_requested", "rule_created",
               "rule_paused", "rule_resumed", "rule_withdrawn")
REVIEW_KINDS = ("review_requested", "approved", "changes_requested", "item_retracted")
# Events by another member after seen_seq that make a decision stale (D9.4).
STALE_KINDS = ("comment", "approved", "changes_requested", "review_requested", "item_retracted")
DECISIONS = ("approved", "changes_requested")
# D9.1 capability matrix. "contribute" = share own versions, request review,
# comment, retract own items. "review" = approve or request changes.
CAPABILITIES: dict[str, frozenset[str]] = {
    "read": frozenset(ROLES),
    "export": frozenset(ROLES),
    "contribute": frozenset({"author", "reviewer", "admin"}),
    "review": frozenset({"reviewer", "admin"}),
    "manage": frozenset({"admin"}),
}
CAPABILITY_ORDER = ("read", "export", "contribute", "review", "manage")
INVITE_PREFIX = "fai1_"
INVITE_CODE = re.compile(r"^fai1_[a-z2-7]{52}$")
DELETE_SPACE_CONFIRMATION = "delete this space and its shared research"
DELETED_MEMBER = "Deleted member"
DEFAULT_INVITE_DAYS = 7


@dataclass(frozen=True)
class SpaceLimits:
    memberships_per_owner: int = 50
    spaces_per_owner_per_day: int = 10
    members_per_space: int = 50
    pending_invites_per_space: int = 20
    items_per_space: int = 5_000
    chars_per_space: int = 200_000_000
    text_chars: int = 4_000


# ------------------------------------------------------------------ errors --

class SpaceError(WorkError):
    """A refused space request; ``extra`` fields join the error envelope (for example ``latest_seq``)."""
    status = 422
    code = "invalid_request"

    def __init__(self, message: str, *, code: str | None = None, status: int | None = None, **extra: Any) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        self.extra = extra


class SpaceNotFound(SpaceError):
    """Missing space, or the caller is not an active member: the same answer either way."""
    status = 404
    code = "space_not_found"

    def __init__(self, message: str = "Space not found.", **kwargs: Any) -> None:
        super().__init__(message, **kwargs)


class RoleForbidden(SpaceError):
    status = 403
    code = "role_forbidden"

    def __init__(self, message: str = "Your role in this space does not allow this.", **kwargs: Any) -> None:
        super().__init__(message, **kwargs)


class SpaceConflict(SpaceError):
    status = 409
    code = "conflict"


class SpaceLimit(SpaceError):
    status = 413
    code = "space_limit"


def _not_found(what: str) -> SpaceError:
    return SpaceError(f"{what.replace('_', ' ').capitalize()} not found.", status=404, code=f"{what}_not_found")


def invite_not_found() -> SpaceError:
    # One answer for malformed, unknown, expired, used and revoked codes.
    return SpaceError("That invitation code was not accepted.", status=404, code="invite_not_found")


# ------------------------------------------------------------------ shapes --

@dataclass(frozen=True)
class Space:
    space_id: uuid.UUID
    name: str
    created_at: datetime
    next_seq: int = 1


@dataclass(frozen=True)
class Member:
    member_id: uuid.UUID
    space_id: uuid.UUID
    owner_id: uuid.UUID | None
    display_name: str | None
    role: str
    status: str
    joined_at: datetime
    ended_at: datetime | None = None
    invited_by: uuid.UUID | None = None


@dataclass(frozen=True)
class Invite:
    invite_id: uuid.UUID
    space_id: uuid.UUID
    code_hash: bytes
    role: str
    created_by: uuid.UUID
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None = None
    used_by: uuid.UUID | None = None
    revoked_at: datetime | None = None

    def pending(self, now: datetime) -> bool:
        return self.used_at is None and self.revoked_at is None and self.expires_at > now


@dataclass(frozen=True)
class Item:
    item_id: uuid.UUID
    space_id: uuid.UUID
    shared_by: uuid.UUID
    source_record_id: str
    kind: str
    subject: str | None
    lineage_id: str | None
    supersedes_item_id: uuid.UUID | None
    schema_version: int
    client_created_at: datetime | None
    source_created_at: datetime
    created_at: datetime
    body_sha256: bytes
    body_chars: int
    body: str | None = None


@dataclass(frozen=True)
class Event:
    event_id: uuid.UUID
    space_id: uuid.UUID
    seq: int
    at: datetime
    actor_member_id: uuid.UUID | None
    kind: str
    item_id: uuid.UUID | None = None
    item_sha256: bytes | None = None
    target_member_id: uuid.UUID | None = None
    invite_id: uuid.UUID | None = None
    rule_id: uuid.UUID | None = None
    role: str | None = None
    text: str | None = None
    data: dict = field(default_factory=dict)


class SpaceTx(Protocol):
    """Storage primitives inside one transaction (memory: under the store lock)."""

    def now(self) -> datetime: ...
    def lock_owner(self, owner_id: uuid.UUID) -> None: ...
    def space(self, space_id: uuid.UUID, *, lock: bool) -> Space | None: ...
    def insert_space(self, space: Space) -> None: ...
    def delete_space(self, space_id: uuid.UUID) -> None: ...
    def take_seq(self, space_id: uuid.UUID) -> int: ...
    def active_member(self, space_id: uuid.UUID, owner_id: uuid.UUID) -> Member | None: ...
    def member(self, member_id: uuid.UUID) -> Member | None: ...
    def members(self, space_id: uuid.UUID) -> list[Member]: ...
    def insert_member(self, member: Member) -> None: ...
    def update_member(self, member: Member) -> None: ...
    def owner_memberships(self, owner_id: uuid.UUID) -> list[Member]: ...
    def scrub_owner(self, owner_id: uuid.UUID) -> None: ...
    def spaces_created_since(self, owner_id: uuid.UUID, since: datetime) -> int: ...
    def record_space_creation(self, owner_id: uuid.UUID, at: datetime) -> None: ...
    def insert_invite(self, invite: Invite) -> None: ...
    def invite_by_hash(self, code_hash: bytes) -> Invite | None: ...
    def invites(self, space_id: uuid.UUID) -> list[Invite]: ...
    def update_invite(self, invite: Invite) -> None: ...
    def insert_item(self, item: Item) -> None: ...
    def items(self, space_id: uuid.UUID) -> list[Item]: ...
    def item(self, space_id: uuid.UUID, item_id: uuid.UUID, *, body: bool) -> Item | None: ...
    def item_by_sha(self, space_id: uuid.UUID, sha256: bytes) -> Item | None: ...
    def item_usage(self, space_id: uuid.UUID) -> tuple[int, int]: ...
    def insert_event(self, event: Event) -> None: ...
    def events(self, space_id: uuid.UUID, *, item_id: uuid.UUID | None = None, after_seq: int | None = None,
               kinds: Iterable[str] | None = None, limit: int | None = None) -> list[Event]: ...
    def latest_seq(self, space_id: uuid.UUID) -> int: ...
    def source_record(self, owner_id: uuid.UUID, record_id: str) -> StoredRecord | None: ...
    def owner_usage(self, owner_id: uuid.UUID) -> tuple[int, int]: ...
    def shared_usage(self, owner_id: uuid.UUID) -> tuple[int, int]: ...


Transaction = Callable[[], AbstractContextManager[SpaceTx]]


# -------------------------------------------------------------- validation --

def new_invite_code() -> str:
    """``fai1_`` + lowercase unpadded base32 of 32 random bytes; shown once, only its hash is stored."""
    return INVITE_PREFIX + base64.b32encode(secrets.token_bytes(32)).decode("ascii").rstrip("=").lower()


def invite_hash(code: str) -> bytes:
    return hashlib.sha256(code.encode("utf-8")).digest()


def parse_uuid(value: Any, error: Callable[[], SpaceError]) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        raise error() from None


def clean_space_name(name: str) -> str:
    cleaned = unicodedata.normalize("NFC", (name or "").strip())
    if not 1 <= len(cleaned) <= 80 or _has_control(cleaned):
        raise SpaceError("A space name is 1 to 80 characters without control characters.")
    return cleaned


# Letters and symbols that render blank (S9 F6): Hangul fillers, the braille blank, Khmer inherent vowels.
_BLANK_LOOKING = frozenset("\u115f\u1160\u3164\uffa0\u2800\u17b4\u17b5")
# The UI shows a member as "Name (short id)": six hex characters in brackets.
_SHORT_ID_LOOKALIKE = re.compile(r"\(\s*[0-9a-f]{6}\s*\)", re.IGNORECASE)
# Characters that reorder how text is displayed (S9 F7). Zero-width joiners stay: emoji need them.
_BIDI_CONTROLS = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def clean_display_name(name: str) -> str:
    """A visible name that cannot pass for a short id (S9 F6); uniqueness uses :func:`display_name_key`."""
    cleaned = unicodedata.normalize("NFC", (name or "").strip())
    if not 1 <= len(cleaned) <= 60 or _has_control(cleaned):
        raise SpaceError("A display name is 1 to 60 characters without control characters.")
    if any(ch in _BLANK_LOOKING for ch in cleaned) or not any(unicodedata.category(ch)[0] in "LN" for ch in cleaned):
        raise SpaceError("A display name needs at least one visible letter or digit and no blank characters.")
    if _SHORT_ID_LOOKALIKE.search(unicodedata.normalize("NFKC", cleaned)):
        raise SpaceError("A display name cannot contain six letters or digits in brackets, because that looks "
                         "like a member's short id.")
    return cleaned


def display_name_key(name: str) -> str:
    """The comparison key for name uniqueness: compatibility forms (full-width letters, ligatures) and case fold."""
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", name).casefold())


def _has_control(text: str) -> bool:
    return any(unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp", "Cs", "Co") for ch in text)


def _clean_text(text: str | None, limits: SpaceLimits, *, required: bool) -> str | None:
    if text is None or not text.strip():
        if required:
            raise SpaceError("The text is empty.")
        return None
    text = unicodedata.normalize("NFC", text)
    if any(ch in _BIDI_CONTROLS for ch in text):
        raise SpaceError("Text cannot contain direction-control characters, because they can show it in a "
                         "different order than it was written.")
    if len(text) > limits.text_chars:
        raise SpaceError(f"Text is limited to {limits.text_chars:,} characters.")
    return text


# ------------------------------------------------------------------- views --

def short_id(member_id: uuid.UUID) -> str:
    return member_id.hex[:6]


def member_ref(member: Member | None) -> dict | None:
    if member is None:
        return None
    return {"member_id": str(member.member_id), "short_id": short_id(member.member_id),
            "display_name": member.display_name or DELETED_MEMBER, "deleted": member.display_name is None,
            "name_verified": False}


def member_view(member: Member) -> dict:
    return {**member_ref(member), "role": member.role, "status": member.status,  # type: ignore[dict-item]
            "joined_at": member.joined_at, "ended_at": member.ended_at}


def capabilities(role: str) -> list[str]:
    return [name for name in CAPABILITY_ORDER if role in CAPABILITIES[name]]


def _invite_view(invite: Invite, names: dict[uuid.UUID, Member], now: datetime) -> dict:
    status = ("used" if invite.used_at else "revoked" if invite.revoked_at
              else "expired" if invite.expires_at <= now else "pending")
    return {"invite_id": str(invite.invite_id), "role": invite.role, "created_by": member_ref(names.get(invite.created_by)),
            "created_at": invite.created_at, "expires_at": invite.expires_at, "status": status,
            "used_at": invite.used_at, "used_by": member_ref(names.get(invite.used_by)) if invite.used_by else None,
            "revoked_at": invite.revoked_at}


def event_view(event: Event, names: dict[uuid.UUID, Member]) -> dict:
    return {"event_id": str(event.event_id), "seq": event.seq, "at": event.at, "kind": event.kind,
            "actor": member_ref(names.get(event.actor_member_id)) if event.actor_member_id else None,
            "item_id": str(event.item_id) if event.item_id else None,
            "item_sha256": event.item_sha256.hex() if event.item_sha256 else None,
            "target": member_ref(names.get(event.target_member_id)) if event.target_member_id else None,
            "invite_id": str(event.invite_id) if event.invite_id else None,
            "rule_id": str(event.rule_id) if event.rule_id else None,
            "role": event.role, "text": event.text, "data": dict(event.data)}


@dataclass
class _Review:
    status: str = "not_submitted"
    decision: Event | None = None
    request: Event | None = None
    retraction: Event | None = None


def _reviews(events: Iterable[Event]) -> dict[uuid.UUID, _Review]:
    """Derived review status per item (D9.4): the latest decision or request by seq decides."""
    by_item: dict[uuid.UUID, _Review] = {}
    for event in sorted(events, key=lambda e: e.seq):
        if event.item_id is None or event.kind not in REVIEW_KINDS:
            continue
        review = by_item.setdefault(event.item_id, _Review())
        if event.kind == "item_retracted":
            review.retraction = event
        elif event.kind == "review_requested":
            review.request = event
        else:
            review.decision = event
    for review in by_item.values():
        if review.retraction is not None:
            review.status = "retracted"
        elif review.request is not None and (review.decision is None or review.request.seq > review.decision.seq):
            review.status = "in_review"
        elif review.decision is not None:
            review.status = review.decision.kind
    return by_item


def _review_view(review: _Review, names: dict[uuid.UUID, Member], older: Item | None) -> dict:
    decision, request = review.decision, review.request
    return {"status": review.status,
            "decided_by": member_ref(names.get(decision.actor_member_id)) if decision and decision.actor_member_id else None,
            "decided_at": decision.at if decision else None,
            "decision_sha256": decision.item_sha256.hex() if decision and decision.item_sha256 else None,
            "requested_by": member_ref(names.get(request.actor_member_id)) if request and request.actor_member_id else None,
            "requested_at": request.at if request else None,
            "approved_version_is_older": older is not None,
            "approved_item_id": str(older.item_id) if older is not None else None}


def _item_view(item: Item, names: dict[uuid.UUID, Member], reviews: dict[uuid.UUID, _Review],
               successors: dict[uuid.UUID, Item], by_id: dict[uuid.UUID, Item], *, with_body: bool = False) -> dict:
    review = reviews.get(item.item_id, _Review())
    successor = successors.get(item.item_id)
    older = None
    if successor is None and review.status != "approved":
        # The newest item of a chain whose approval belongs to an older item.
        seen: set[uuid.UUID] = {item.item_id}
        previous = by_id.get(item.supersedes_item_id) if item.supersedes_item_id else None
        while previous is not None and previous.item_id not in seen:
            seen.add(previous.item_id)
            if reviews.get(previous.item_id, _Review()).status == "approved":
                older = previous
                break
            previous = by_id.get(previous.supersedes_item_id) if previous.supersedes_item_id else None
    view = {"item_id": str(item.item_id), "kind": item.kind, "subject": item.subject, "lineage_id": item.lineage_id,
            "source_record_id": item.source_record_id, "schema_version": item.schema_version,
            "client_created_at": item.client_created_at, "source_created_at": item.source_created_at,
            "created_at": item.created_at, "sha256": item.body_sha256.hex(), "chars": item.body_chars,
            "shared_by": member_ref(names.get(item.shared_by)),
            "supersedes_item_id": str(item.supersedes_item_id) if item.supersedes_item_id else None,
            "superseded_by": str(successor.item_id) if successor is not None else None,
            "retracted": review.status == "retracted", "review": _review_view(review, names, older)}
    if with_body:
        view["body"] = None if review.status == "retracted" else item.body
    return view


def _successors(items: Iterable[Item]) -> dict[uuid.UUID, Item]:
    """For each superseded item, its newest successor."""
    newest: dict[uuid.UUID, Item] = {}
    for item in items:
        if item.supersedes_item_id is None:
            continue
        current = newest.get(item.supersedes_item_id)
        if current is None or (item.created_at, item.item_id.hex) > (current.created_at, current.item_id.hex):
            newest[item.supersedes_item_id] = item
    return newest


# ------------------------------------------------------------- primitives --

def gate(tx: SpaceTx, owner_id: uuid.UUID, space_id: Any, capability: str, *, lock: bool) -> tuple[Space, Member]:
    """The space and the caller's active membership, checked inside the transaction.

    With ``lock`` the space row is locked first, so a write is serialised
    with every other write to the space, including revocations."""
    space_uuid = parse_uuid(space_id, SpaceNotFound)
    if lock and tx.active_member(space_uuid, owner_id) is None:
        raise SpaceNotFound()  # S9 I4: a non-member never waits for, or holds, the space lock
    space = tx.space(space_uuid, lock=lock)
    if space is None:
        raise SpaceNotFound()
    me = tx.active_member(space_uuid, owner_id)
    if me is None:
        raise SpaceNotFound()
    if me.role not in CAPABILITIES[capability]:
        raise RoleForbidden()
    return space, me


def append(tx: SpaceTx, space_id: uuid.UUID, actor: Member | None, kind: str, *, item: Item | None = None,
           target: Member | None = None, invite_id: uuid.UUID | None = None, rule_id: uuid.UUID | str | None = None,
           role: str | None = None, text: str | None = None, data: dict | None = None) -> Event:
    """The one trail row of a write, with the next gap-free seq of the space."""
    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown space event kind {kind}")
    event = Event(event_id=uuid.uuid4(), space_id=space_id, seq=tx.take_seq(space_id), at=tx.now(),
                  actor_member_id=actor.member_id if actor else None, kind=kind,
                  item_id=item.item_id if item else None, item_sha256=item.body_sha256 if item else None,
                  target_member_id=target.member_id if target else None, invite_id=invite_id,
                  rule_id=uuid.UUID(str(rule_id)) if rule_id else None, role=role, text=text, data=data or {})
    tx.insert_event(event)
    return event


def _names(tx: SpaceTx, space_id: uuid.UUID) -> dict[uuid.UUID, Member]:
    return {member.member_id: member for member in tx.members(space_id)}


def _revoke_invites_by(tx: SpaceTx, member: Member, now: datetime) -> list[str]:
    """A member's pending invites end with their admin role (D9.2, D9.5)."""
    revoked = []
    for invite in tx.invites(member.space_id):
        if invite.created_by == member.member_id and invite.used_at is None and invite.revoked_at is None:
            tx.update_invite(replace(invite, revoked_at=now))
            revoked.append(str(invite.invite_id))
    return revoked


def remove_owner(tx: SpaceTx, owner_id: uuid.UUID) -> list[uuid.UUID]:
    """D9.6, inside the owner-deletion transaction (the purge flag is already on).

    A space whose only active member is this owner is purged. Elsewhere the
    membership becomes ``removed`` with a ``member_removed`` event, the
    owner's pending invites are revoked, and every membership period of the
    owner loses its owner id and display name; shared items stay, attributed
    to "Deleted member". Returns the purged space ids."""
    tx.lock_owner(owner_id)
    purged: list[uuid.UUID] = []
    now = tx.now()
    for membership in sorted((m for m in tx.owner_memberships(owner_id) if m.status == "active"),
                             key=lambda m: m.space_id.hex):
        if tx.space(membership.space_id, lock=True) is None:
            continue
        active = [m for m in tx.members(membership.space_id) if m.status == "active"]
        if [m.member_id for m in active] == [membership.member_id]:
            tx.delete_space(membership.space_id)
            purged.append(membership.space_id)
            continue
        ended = replace(membership, status="removed", ended_at=now)
        tx.update_member(ended)
        revoked = _revoke_invites_by(tx, membership, now)
        append(tx, membership.space_id, membership, "member_removed", target=membership,
               data={"revoked_invites": revoked} if revoked else None)
    tx.scrub_owner(owner_id)
    return purged


# ------------------------------------------------------------------ service --

class Spaces:
    """The D9 operations; every method takes the caller's owner id first."""

    def __init__(self, transaction: Transaction, limits: SpaceLimits | None = None, *,
                 owner_limits: Limits | None = None) -> None:
        self.transaction = transaction
        self.limits = limits or SpaceLimits()
        # The research account's record and character limits; shared copies count against them (S9 F2).
        self.owner_limits = owner_limits or Limits()

    # ---------------------------------------------------------------- spaces --
    def list_mine(self, owner_id: uuid.UUID) -> list[dict]:
        with self.transaction() as tx:
            out = []
            for me in tx.owner_memberships(owner_id):
                if me.status != "active":
                    continue
                space = tx.space(me.space_id, lock=False)
                if space is None:
                    continue
                members = tx.members(space.space_id)
                active = [m for m in members if m.status == "active"]
                admins = [m for m in active if m.role == "admin"]
                mine = {m.member_id for m in members if m.owner_id == owner_id}
                items = tx.items(space.space_id)
                out.append({"space_id": str(space.space_id), "name": space.name, "created_at": space.created_at,
                            "member_id": str(me.member_id), "short_id": short_id(me.member_id), "role": me.role,
                            "display_name": me.display_name, "member_count": len(active), "item_count": len(items),
                            "has_admin": bool(admins), "my_item_count": sum(1 for i in items if i.shared_by in mine),
                            "sole_admin": [m.member_id for m in admins] == [me.member_id] and len(active) > 1,
                            "sole_member": len(active) == 1})
            return sorted(out, key=lambda s: (s["created_at"], s["space_id"]))

    def is_active_member(self, owner_id: uuid.UUID, space_id: str) -> bool:
        """A plain read (no lock, no write) for the per-space write budget (S9 F1)."""
        try:
            space_uuid = uuid.UUID(str(space_id))
        except (TypeError, ValueError):
            return False
        with self.transaction() as tx:
            return tx.active_member(space_uuid, owner_id) is not None

    def _space_view(self, tx: SpaceTx, space: Space, me: Member) -> dict:
        members = tx.members(space.space_id)
        return {"space_id": str(space.space_id), "name": space.name, "created_at": space.created_at,
                "me": member_view(me), "capabilities": capabilities(me.role),
                "has_admin": any(m.status == "active" and m.role == "admin" for m in members),
                "names_verified": False,
                "members": [member_view(m) for m in sorted(members, key=lambda m: (m.joined_at, m.member_id.hex))]}

    def create(self, owner_id: uuid.UUID, name: str, display_name: str) -> dict:
        name, display_name = clean_space_name(name), clean_display_name(display_name)
        with self.transaction() as tx:
            tx.lock_owner(owner_id)
            now = tx.now()
            if sum(1 for m in tx.owner_memberships(owner_id) if m.status == "active") >= self.limits.memberships_per_owner:
                raise SpaceLimit(f"A research account belongs to at most {self.limits.memberships_per_owner} spaces.")
            if tx.spaces_created_since(owner_id, now - timedelta(days=1)) >= self.limits.spaces_per_owner_per_day:
                raise SpaceLimit(f"At most {self.limits.spaces_per_owner_per_day} spaces can be created a day.")
            space = Space(space_id=uuid.uuid4(), name=name, created_at=now)
            tx.insert_space(space)
            # S9 F3: the limit counts this log, which deleting the space does not shorten.
            tx.record_space_creation(owner_id, now)
            me = Member(member_id=uuid.uuid4(), space_id=space.space_id, owner_id=owner_id, display_name=display_name,
                        role="admin", status="active", joined_at=now)
            tx.insert_member(me)
            append(tx, space.space_id, me, "space_created", target=me, role="admin", data={"name": name})
            return self._space_view(tx, space, me)

    def get(self, owner_id: uuid.UUID, space_id: str) -> dict:
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "read", lock=False)
            return self._space_view(tx, space, me)

    def delete(self, owner_id: uuid.UUID, space_id: str) -> int:
        """Purges the space and everything in it (items, trail, invites, space rules and their events).

        An admin deletes. In a space with no active admin (the last admin deleted their account,
        D9.6), its sole remaining active member may delete it, so nobody is left holding a
        membership they cannot end (S9 F8)."""
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "read", lock=True)
            if me.role not in CAPABILITIES["manage"]:
                active = [m for m in tx.members(space.space_id) if m.status == "active"]
                if any(m.role == "admin" for m in active) or [m.member_id for m in active] != [me.member_id]:
                    raise RoleForbidden()
            count, _ = tx.item_usage(space.space_id)
            tx.delete_space(space.space_id)
            return count

    # --------------------------------------------------------------- invites --
    def create_invite(self, owner_id: uuid.UUID, space_id: str, role: str,
                      expires_in_days: int = DEFAULT_INVITE_DAYS) -> dict:
        if role not in ROLES:
            raise SpaceError("Choose a role: viewer, author, reviewer or admin.")
        if not 1 <= int(expires_in_days) <= 30:
            raise SpaceError("An invitation expires in 1 to 30 days.")
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "manage", lock=True)
            now = tx.now()
            if sum(1 for i in tx.invites(space.space_id) if i.pending(now)) >= self.limits.pending_invites_per_space:
                raise SpaceLimit(f"A space holds at most {self.limits.pending_invites_per_space} pending invitations.")
            code = new_invite_code()
            invite = Invite(invite_id=uuid.uuid4(), space_id=space.space_id, code_hash=invite_hash(code), role=role,
                            created_by=me.member_id, created_at=now, expires_at=now + timedelta(days=int(expires_in_days)))
            tx.insert_invite(invite)
            append(tx, space.space_id, me, "invite_created", invite_id=invite.invite_id, role=role,
                   data={"expires_at": invite.expires_at.isoformat()})
            return {**_invite_view(invite, _names(tx, space.space_id), now), "code": code}

    def list_invites(self, owner_id: uuid.UUID, space_id: str) -> list[dict]:
        with self.transaction() as tx:
            space, _ = gate(tx, owner_id, space_id, "manage", lock=False)
            names, now = _names(tx, space.space_id), tx.now()
            return [_invite_view(i, names, now)
                    for i in sorted(tx.invites(space.space_id), key=lambda i: (i.created_at, i.invite_id.hex), reverse=True)]

    def revoke_invite(self, owner_id: uuid.UUID, space_id: str, invite_id: str) -> dict:
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "manage", lock=True)
            wanted = parse_uuid(invite_id, lambda: _not_found("invite"))
            invite = next((i for i in tx.invites(space.space_id) if i.invite_id == wanted), None)
            if invite is None:
                raise _not_found("invite")
            now = tx.now()
            if invite.used_at is not None:
                raise SpaceConflict("This invitation was already used.", code="invite_used")
            if invite.revoked_at is None:
                invite = replace(invite, revoked_at=now)
                tx.update_invite(invite)
                append(tx, space.space_id, me, "invite_revoked", invite_id=invite.invite_id, role=invite.role)
            return _invite_view(invite, _names(tx, space.space_id), now)

    def join(self, owner_id: uuid.UUID, code: str, display_name: str) -> dict:
        display_name = clean_display_name(display_name)
        code = (code or "").strip()
        if not INVITE_CODE.match(code):
            raise invite_not_found()
        digest = invite_hash(code)
        with self.transaction() as tx:
            tx.lock_owner(owner_id)
            found = tx.invite_by_hash(digest)
            if found is None:
                raise invite_not_found()
            space = tx.space(found.space_id, lock=True)
            invite = tx.invite_by_hash(digest)  # re-read under the space lock
            now = tx.now()
            if space is None or invite is None or not invite.pending(now):
                raise invite_not_found()
            if tx.active_member(space.space_id, owner_id) is not None:
                raise SpaceConflict("You are already a member of this space.", code="already_member")
            if sum(1 for m in tx.owner_memberships(owner_id) if m.status == "active") >= self.limits.memberships_per_owner:
                raise SpaceLimit(f"A research account belongs to at most {self.limits.memberships_per_owner} spaces.")
            active = [m for m in tx.members(space.space_id) if m.status == "active"]
            if len(active) >= self.limits.members_per_space:
                raise SpaceLimit(f"A space has at most {self.limits.members_per_space} active members.")
            if display_name_key(display_name) in {display_name_key(m.display_name) for m in active if m.display_name}:
                raise SpaceConflict("Another member of this space uses that name.", code="name_taken")
            me = Member(member_id=uuid.uuid4(), space_id=space.space_id, owner_id=owner_id, display_name=display_name,
                        role=invite.role, status="active", joined_at=now, invited_by=invite.created_by)
            tx.insert_member(me)
            tx.update_invite(replace(invite, used_at=now, used_by=me.member_id))
            append(tx, space.space_id, me, "member_joined", target=me, invite_id=invite.invite_id, role=invite.role)
            return self._space_view(tx, space, me)

    # --------------------------------------------------------------- members --
    def _active_target(self, tx: SpaceTx, space_id: uuid.UUID, member_id: str) -> tuple[Member, list[Member]]:
        wanted = parse_uuid(member_id, lambda: _not_found("member"))
        active = [m for m in tx.members(space_id) if m.status == "active"]
        target = next((m for m in active if m.member_id == wanted), None)
        if target is None:
            raise _not_found("member")
        return target, active

    @staticmethod
    def _keeps_admin(target: Member, active: list[Member]) -> None:
        """The last active admin cannot stop being one while the space has other active members."""
        admins = [m for m in active if m.role == "admin"]
        if target.role == "admin" and [m.member_id for m in admins] == [target.member_id]:
            raise SpaceConflict("A space keeps at least one admin. Make another member an admin first.",
                                code="last_admin")

    def change_role(self, owner_id: uuid.UUID, space_id: str, member_id: str, role: str) -> dict:
        if role not in ROLES:
            raise SpaceError("Choose a role: viewer, author, reviewer or admin.")
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "manage", lock=True)
            target, active = self._active_target(tx, space.space_id, member_id)
            if target.role == role:
                return member_view(target)
            if role != "admin":
                self._keeps_admin(target, active)
            changed = replace(target, role=role)
            tx.update_member(changed)
            now = tx.now()
            revoked = _revoke_invites_by(tx, target, now) if target.role == "admin" else []
            data = {"from": target.role, **({"revoked_invites": revoked} if revoked else {})}
            append(tx, space.space_id, me, "role_changed", target=changed, role=role, data=data)
            return member_view(changed)

    def _end(self, tx: SpaceTx, space: Space, actor: Member, target: Member, active: list[Member],
             status: str, kind: str) -> dict:
        if len(active) == 1:
            raise SpaceConflict("You are the only member; delete the space instead.", code="delete_space_instead")
        self._keeps_admin(target, active)
        now = tx.now()
        ended = replace(target, status=status, ended_at=now)
        tx.update_member(ended)
        revoked = _revoke_invites_by(tx, target, now)
        append(tx, space.space_id, actor, kind, target=ended, role=target.role,
               data={"revoked_invites": revoked} if revoked else None)
        return member_view(ended)

    def revoke_member(self, owner_id: uuid.UUID, space_id: str, member_id: str) -> dict:
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "manage", lock=True)
            target, active = self._active_target(tx, space.space_id, member_id)
            return self._end(tx, space, me, target, active, "revoked", "member_revoked")

    def leave(self, owner_id: uuid.UUID, space_id: str) -> dict:
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "read", lock=True)
            active = [m for m in tx.members(space.space_id) if m.status == "active"]
            return self._end(tx, space, me, me, active, "left", "member_left")

    # ----------------------------------------------------------------- items --
    def _item_or_404(self, tx: SpaceTx, space_id: uuid.UUID, item_id: str, *, body: bool = False) -> Item:
        wanted = parse_uuid(item_id, lambda: _not_found("item"))
        item = tx.item(space_id, wanted, body=body)
        if item is None:
            raise _not_found("item")
        return item

    def _view(self, tx: SpaceTx, space_id: uuid.UUID, item: Item, *, with_body: bool = False) -> dict:
        items = tx.items(space_id)
        by_id = {i.item_id: i for i in items}
        reviews = _reviews(tx.events(space_id, kinds=REVIEW_KINDS))
        return _item_view(item, _names(tx, space_id), reviews, _successors(items), by_id, with_body=with_body)

    def share(self, owner_id: uuid.UUID, space_id: str, record_id: str, expected_sha256: str,
              supersedes_item_id: str | None = None) -> tuple[dict, bool]:
        """Copies one of the caller's own saved versions, byte for byte. Returns (item, created)."""
        if not RECORD_ID.match(record_id or ""):
            raise SpaceError("The record id does not match the saved-record id format.")
        expected = (expected_sha256 or "").lower()
        with self.transaction() as tx:
            # S9 F2: one owner's shares into different spaces are counted under the owner's own lock,
            # taken before the space lock (the order join, create and account deletion use).
            tx.lock_owner(owner_id)
            space, me = gate(tx, owner_id, space_id, "contribute", lock=True)
            stored = tx.source_record(owner_id, record_id)
            if stored is None:
                raise SpaceError("Record not found.", status=404, code="not_found")
            meta = stored.meta
            if meta.kind not in SHAREABLE_KINDS:
                raise SpaceError(f"A {meta.kind} record cannot be shared.")
            if meta.withdrawn:
                raise SpaceConflict("A withdrawn record cannot be shared.", code="record_withdrawn")
            if meta.sha256.hex() != expected:
                raise SpaceConflict("The saved version's SHA-256 does not match the one you confirmed.",
                                    code="version_mismatch", sha256=meta.sha256.hex())
            existing = tx.item_by_sha(space.space_id, meta.sha256)
            if existing is not None:
                if _reviews(tx.events(space.space_id, item_id=existing.item_id)).get(
                        existing.item_id, _Review()).status == "retracted":  # S9 I2
                    raise SpaceConflict("This exact version was shared here and retracted. Save a new version to "
                                        "share it again.", code="item_retracted")
                return self._view(tx, space.space_id, existing), False
            supersedes = None
            if supersedes_item_id:
                previous = tx.item(space.space_id, parse_uuid(supersedes_item_id, lambda: SpaceError(
                    "supersedes_item_id must name an earlier item of yours in this space.")), body=False)
                if (previous is None or previous.shared_by != me.member_id or meta.lineage_id is None
                        or previous.lineage_id != meta.lineage_id):
                    raise SpaceError("supersedes_item_id must name an earlier item you shared in this space "
                                     "with the same lineage.")
                supersedes = previous.item_id
            count, chars = tx.item_usage(space.space_id)
            if count + 1 > self.limits.items_per_space or chars + meta.chars > self.limits.chars_per_space:
                raise SpaceLimit(f"A space holds at most {self.limits.items_per_space:,} items and "
                                 f"{self.limits.chars_per_space:,} characters.")
            self._check_owner_quota(tx, owner_id, meta.chars)
            item = Item(item_id=uuid.uuid4(), space_id=space.space_id, shared_by=me.member_id,
                        source_record_id=meta.record_id, kind=meta.kind, subject=meta.subject,
                        lineage_id=meta.lineage_id, supersedes_item_id=supersedes, schema_version=meta.schema_version,
                        client_created_at=meta.client_created_at, source_created_at=meta.created_at,
                        created_at=tx.now(), body_sha256=meta.sha256, body_chars=meta.chars, body=stored.body)
            tx.insert_item(item)
            append(tx, space.space_id, me, "item_shared", item=item,
                   data={"source_record_id": meta.record_id,
                         **({"supersedes_item_id": str(supersedes)} if supersedes else {})})
            return self._view(tx, space.space_id, item), True

    def _check_owner_quota(self, tx: SpaceTx, owner_id: uuid.UUID, chars: int) -> None:
        """S9 F2: every copy an owner has shared, in any space and any membership period, counts
        against the same record and character limits as the owner's own saved records."""
        records, stored = tx.owner_usage(owner_id)
        shared, shared_chars = tx.shared_usage(owner_id)
        limits = self.owner_limits
        if records + shared + 1 > limits.owner_max_records or stored + shared_chars + chars > limits.owner_max_chars:
            raise SpaceError(f"A research account holds at most {limits.owner_max_records:,} records and "
                             f"{limits.owner_max_chars:,} characters, counting the copies it has shared to spaces.",
                             status=413, code="quota_exceeded")

    def list_items(self, owner_id: uuid.UUID, space_id: str, *, limit: int = 50,
                   after: tuple[datetime, str] | None = None) -> tuple[list[dict], tuple[datetime, str] | None]:
        with self.transaction() as tx:
            space, _ = gate(tx, owner_id, space_id, "read", lock=False)
            items = tx.items(space.space_id)
            by_id = {i.item_id: i for i in items}
            names = _names(tx, space.space_id)
            reviews = _reviews(tx.events(space.space_id, kinds=REVIEW_KINDS))
            successors = _successors(items)
            ordered = sorted(items, key=lambda i: (i.created_at, str(i.item_id)), reverse=True)
            if after is not None:
                ordered = [i for i in ordered if (i.created_at, str(i.item_id)) < after]
            page = ordered[:limit]
            more = len(ordered) > limit
            return ([_item_view(i, names, reviews, successors, by_id) for i in page],
                    (page[-1].created_at, str(page[-1].item_id)) if more and page else None)

    def get_item(self, owner_id: uuid.UUID, space_id: str, item_id: str) -> dict:
        with self.transaction() as tx:
            space, _ = gate(tx, owner_id, space_id, "read", lock=False)
            item = self._item_or_404(tx, space.space_id, item_id, body=True)
            return self._view(tx, space.space_id, item, with_body=True)

    def _item_write(self, owner_id: uuid.UUID, space_id: str, item_id: str, capability: str,
                    act: Callable[[SpaceTx, Space, Member, Item, _Review], Event]) -> dict:
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, capability, lock=True)
            item = self._item_or_404(tx, space.space_id, item_id)
            review = _reviews(tx.events(space.space_id, item_id=item.item_id)).get(item.item_id, _Review())
            event = act(tx, space, me, item, review)
            return event_view(event, _names(tx, space.space_id))

    def retract(self, owner_id: uuid.UUID, space_id: str, item_id: str) -> dict:
        def act(tx, space, me, item, review):
            if item.shared_by != me.member_id and me.role != "admin":
                raise RoleForbidden("Only the member who shared this item, or an admin, can retract it.")
            if review.status == "retracted":
                raise SpaceConflict("This item is already retracted.", code="item_retracted")
            return append(tx, space.space_id, me, "item_retracted", item=item)
        return self._item_write(owner_id, space_id, item_id, "contribute", act)

    def request_review(self, owner_id: uuid.UUID, space_id: str, item_id: str,
                       reviewer_member_id: str | None = None, text: str | None = None) -> dict:
        text = _clean_text(text, self.limits, required=False)

        def act(tx, space, me, item, review):
            if item.shared_by != me.member_id:
                raise RoleForbidden("Only the member who shared this item can request its review.")
            if review.status == "retracted":
                raise SpaceConflict("This item is retracted.", code="item_retracted")
            reviewer = None
            if reviewer_member_id:
                wanted = parse_uuid(reviewer_member_id, lambda: SpaceError("Choose an active reviewer."))
                reviewer = next((m for m in tx.members(space.space_id) if m.member_id == wanted
                                 and m.status == "active"), None)
                if reviewer is None or reviewer.role not in CAPABILITIES["review"] or reviewer.member_id == me.member_id:
                    raise SpaceError("Choose an active member with the reviewer or admin role, other than yourself.")
            return append(tx, space.space_id, me, "review_requested", item=item, target=reviewer, text=text)
        return self._item_write(owner_id, space_id, item_id, "contribute", act)

    def comment(self, owner_id: uuid.UUID, space_id: str, item_id: str, text: str) -> dict:
        text = _clean_text(text, self.limits, required=True)

        def act(tx, space, me, item, review):
            if review.status == "retracted":
                raise SpaceConflict("This item is retracted.", code="item_retracted")
            return append(tx, space.space_id, me, "comment", item=item, text=text)
        return self._item_write(owner_id, space_id, item_id, "contribute", act)

    def decide(self, owner_id: uuid.UUID, space_id: str, item_id: str, decision: str, expected_sha256: str,
               seen_seq: int, text: str | None = None) -> dict:
        if decision not in DECISIONS:
            raise SpaceError("The decision is approved or changes_requested.")
        text = _clean_text(text, self.limits, required=False)
        expected = (expected_sha256 or "").lower()

        def act(tx, space, me, item, review):
            # S9 F4: the sharer's other membership periods (same research account, any name) count as
            # the sharer. A deleted sharer's owner id is null and never matches.
            sharer = tx.member(item.shared_by)
            if item.shared_by == me.member_id or (sharer is not None and sharer.owner_id is not None
                                                  and sharer.owner_id == me.owner_id):
                raise RoleForbidden("You cannot review an item you shared.", code="self_review")
            if review.status == "retracted":
                raise SpaceConflict("This item is retracted.", code="item_retracted")
            if item.body_sha256.hex() != expected:
                raise SpaceConflict("The item's SHA-256 does not match the version you reviewed.",
                                    code="version_mismatch", sha256=item.body_sha256.hex())
            item_events = tx.events(space.space_id, item_id=item.item_id)
            newer = [e for e in item_events if e.kind in STALE_KINDS and e.seq > seen_seq
                     and e.actor_member_id != me.member_id]
            if newer:
                latest = max(e.seq for e in item_events)
                raise SpaceConflict("The discussion changed since you read it. Read the newest entries first.",
                                    code="stale_review", latest_seq=latest)
            return append(tx, space.space_id, me, decision, item=item, text=text)
        return self._item_write(owner_id, space_id, item_id, "review", act)

    def events(self, owner_id: uuid.UUID, space_id: str, *, item_id: str | None = None, after_seq: int | None = None,
               limit: int = 50) -> dict:
        with self.transaction() as tx:
            space, _ = gate(tx, owner_id, space_id, "read", lock=False)
            item_uuid = None
            if item_id is not None:
                item_uuid = self._item_or_404(tx, space.space_id, item_id).item_id
            rows = tx.events(space.space_id, item_id=item_uuid, after_seq=after_seq, limit=limit + 1)
            names = _names(tx, space.space_id)
            page = rows[:limit]
            return {"events": [event_view(e, names) for e in page],
                    "next_after_seq": page[-1].seq if len(rows) > limit and page else None,
                    "latest_seq": tx.latest_seq(space.space_id)}

    def export_item(self, owner_id: uuid.UUID, space_id: str, item_id: str) -> dict:
        """The exact item, the space name and whether the caller is its sharer (this membership period)."""
        with self.transaction() as tx:
            space, me = gate(tx, owner_id, space_id, "export", lock=False)
            item = self._item_or_404(tx, space.space_id, item_id, body=True)
            view = self._view(tx, space.space_id, item, with_body=True)
            if view["retracted"]:
                raise SpaceConflict("This item is retracted.", code="item_retracted")
            return {"item": view, "space_name": space.name, "is_sharer": item.shared_by == me.member_id}

    # ------------------------------------------------------------ alert rules --
    def rule_write(self, tx: SpaceTx, owner_id: uuid.UUID, space_id: str) -> tuple[Space, Member]:
        """For the alert stores: lock the space and require the admin role inside their transaction."""
        return gate(tx, owner_id, space_id, "manage", lock=True)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
