"""Team-space contracts (PHASE-9-SPEC D9.8).

Names are entered by members and are not verified (gate G11): every member
reference carries ``short_id`` (the first 6 hex characters of ``member_id``)
and ``name_verified: false``. A deleted account appears as "Deleted member".
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["viewer", "author", "reviewer", "admin"]
MemberStatus = Literal["active", "revoked", "left", "removed"]
ReviewStatus = Literal["not_submitted", "in_review", "approved", "changes_requested", "retracted"]
Capability = Literal["read", "export", "contribute", "review", "manage"]
EventKind = Literal["space_created", "invite_created", "invite_revoked", "member_joined", "role_changed",
                    "member_revoked", "member_left", "member_removed", "item_shared", "item_retracted",
                    "review_requested", "comment", "approved", "changes_requested", "rule_created",
                    "rule_paused", "rule_resumed", "rule_withdrawn"]
UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
SHA256_PATTERN = r"^[0-9a-fA-F]{64}$"


class MemberRef(BaseModel):
    member_id: str
    short_id: str = Field(description="First 6 hex characters of member_id; shown with every name")
    display_name: str = Field(description='Entered by the member, not verified; "Deleted member" after account deletion')
    deleted: bool
    name_verified: bool = Field(default=False, description="Always false until verified identity (gate G11)")


class MemberOut(MemberRef):
    role: Role
    status: MemberStatus
    joined_at: datetime
    ended_at: datetime | None = None


class SpaceSummaryOut(BaseModel):
    space_id: str
    name: str
    created_at: datetime
    member_id: str
    short_id: str
    role: Role
    display_name: str | None = None
    member_count: int
    item_count: int
    has_admin: bool
    my_item_count: int = Field(description="Items shared by this account (any membership period); they stay after account deletion")
    sole_admin: bool = Field(description="This account is the only active admin and other members remain")
    sole_member: bool = Field(description="This account is the only active member; deleting the account purges the space")


class SpaceListOut(BaseModel):
    spaces: list[SpaceSummaryOut]
    durable: bool


class SpaceCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200, description="1-80 characters after trimming")
    display_name: str = Field(min_length=1, max_length=200, description="1-60 characters after trimming; not verified")


class SpaceOut(BaseModel):
    space_id: str
    name: str
    created_at: datetime
    me: MemberOut
    capabilities: list[Capability]
    has_admin: bool
    names_verified: bool = False
    members: list[MemberOut] = Field(description="Every membership period, with status and dates")


class DeleteSpaceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: str = Field(max_length=200)


class DeleteSpaceOut(BaseModel):
    deleted_items: int


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role
    expires_in_days: int = Field(default=7, ge=1, le=30)


class InviteOut(BaseModel):
    invite_id: str
    role: Role
    created_by: MemberRef | None = None
    created_at: datetime
    expires_at: datetime
    status: Literal["pending", "used", "revoked", "expired"]
    used_at: datetime | None = None
    used_by: MemberRef | None = None
    revoked_at: datetime | None = None


class InviteCreatedOut(InviteOut):
    code: str = Field(description="Shown once; only its SHA-256 is stored. Hand it over yourself; never put it in a URL")


class InviteListOut(BaseModel):
    invites: list[InviteOut]


class JoinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=200)


class RoleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


class ShareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(pattern=r"^[A-Za-z0-9:_-]{1,160}$")
    expected_sha256: str = Field(pattern=SHA256_PATTERN)
    supersedes_item_id: str | None = Field(default=None, pattern=UUID_PATTERN)


class ReviewOut(BaseModel):
    status: ReviewStatus
    decided_by: MemberRef | None = None
    decided_at: datetime | None = None
    decision_sha256: str | None = Field(default=None, description="The exact SHA-256 the decision binds to")
    requested_by: MemberRef | None = None
    requested_at: datetime | None = None
    approved_version_is_older: bool = Field(
        description="The approval belongs to an older item of this chain, not to this latest shared version")
    approved_item_id: str | None = None


class ItemOut(BaseModel):
    item_id: str
    kind: str
    subject: str | None = None
    lineage_id: str | None = None
    source_record_id: str
    schema_version: int
    client_created_at: datetime | None = None
    source_created_at: datetime
    created_at: datetime
    sha256: str
    chars: int
    shared_by: MemberRef | None = None
    supersedes_item_id: str | None = None
    superseded_by: str | None = None
    retracted: bool
    review: ReviewOut


class ItemWithBodyOut(ItemOut):
    body: str | None = Field(description="The exact shared bytes; null once retracted")


class ItemListOut(BaseModel):
    items: list[ItemOut]
    next_cursor: str | None = None


class ReviewRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_member_id: str | None = Field(default=None, pattern=UUID_PATTERN)
    text: str | None = Field(default=None, max_length=4000)


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "changes_requested"]
    expected_sha256: str = Field(pattern=SHA256_PATTERN)
    seen_seq: int = Field(ge=0, description="The latest trail seq the reviewer has read")
    text: str | None = Field(default=None, max_length=4000)


class SpaceEventOut(BaseModel):
    event_id: str
    seq: int
    at: datetime
    kind: EventKind
    actor: MemberRef | None = None
    item_id: str | None = None
    item_sha256: str | None = None
    target: MemberRef | None = None
    invite_id: str | None = None
    rule_id: str | None = None
    role: Role | None = None
    text: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class SpaceEventListOut(BaseModel):
    events: list[SpaceEventOut]
    next_after_seq: int | None = None
    latest_seq: int
