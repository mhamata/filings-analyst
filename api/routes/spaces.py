"""Team spaces: share exact saved versions, review them, manage members (PHASE-9-SPEC D9.8).

Every route needs a research account (401 ``no_owner`` without one). A
caller who is not an active member of the space, including a revoked one,
gets ``404 space_not_found``, exactly as for a space that does not exist; a
member whose role lacks the capability gets ``403 role_forbidden``. Every
response is ``Cache-Control: no-store``. Writes need the CSRF header and pass
the session, owner and per-space (120 a minute, charged only to active
members) write budgets; joining also
shares the recovery-key link budget. Invitation codes appear once, in the
response that creates them, and never in a URL or a log line.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from api import session
from api.limits import RateLimiter
from api.routes import work
from api.spaces_schemas import (UUID_PATTERN, CommentIn, DecisionIn, DeleteSpaceIn, DeleteSpaceOut, InviteCreatedOut,
                                InviteIn, InviteListOut, InviteOut, ItemListOut, ItemOut, ItemWithBodyOut, JoinIn,
                                MemberOut, ReviewRequestIn, RoleIn, ShareIn, SpaceCreateIn, SpaceEventListOut,
                                SpaceEventOut, SpaceListOut, SpaceOut)
from fa.user_work import exports
from fa.user_work.models import Owner, WorkError, parse_body
from fa.user_work.spaces import DELETE_SPACE_CONFIRMATION, Spaces
from fa.user_work.store import MemoryWorkStore, WorkStore

SPACE_WRITE_LIMIT = (120, 60.0)
MAX_LIST_LIMIT = 200
router = APIRouter(prefix="/api/work/spaces", tags=["team spaces"], route_class=work.NoStoreRoute)
space_write_limiter = RateLimiter(*SPACE_WRITE_LIMIT, maxsize=200_000)



def _uuid_path():
    """A fresh Path() per parameter: a shared FieldInfo would carry one parameter's alias into another."""
    return Path(pattern=UUID_PATTERN)


def reset_limits() -> None:
    """Forget the per-space write budget (tests)."""
    space_write_limiter.clear()


def space_write_budget(space_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                       store: WorkStore = Depends(work.require_store)) -> None:
    """120 writes a minute per space, across its active members only (S9 F1).

    Membership is resolved with a plain read before anything is charged, so a
    caller who is not an active member (an outsider, or a revoked or departed
    member) never spends the space's budget: they pay only the session and
    owner budgets and then get the same ``404`` as for a missing space."""
    if not store.spaces.is_active_member(owner.owner_id, space_id):
        return
    if not space_write_limiter.allow(space_id.lower()):
        raise work._error(429, "rate_limited", session.WRITE_LIMITED_MESSAGE)


OWNER_WRITE = [*work.WRITE, Depends(work._write_budget), Depends(work.owner_write_budget)]
SPACE_WRITE = [*OWNER_WRITE, Depends(space_write_budget)]


def space_error(error: WorkError) -> HTTPException:
    detail = {"error": {"code": error.code, "message": str(error), **getattr(error, "extra", {})}}
    return HTTPException(status_code=error.status, detail=detail, headers=work.NO_STORE)


@contextmanager
def errors() -> Iterator[None]:
    try:
        yield
    except WorkError as error:
        raise space_error(error) from None


def _spaces(store: WorkStore = Depends(work.require_store)) -> Spaces:
    return store.spaces


# ----------------------------------------------------------------- spaces --

@router.get("", response_model=SpaceListOut)
def list_spaces(owner: Owner = Depends(work.require_owner), store: WorkStore = Depends(work.require_store)) -> SpaceListOut:
    """My active memberships, with the counts the account-deletion dialog needs (D9.6)."""
    with errors():
        return SpaceListOut(spaces=store.spaces.list_mine(owner.owner_id), durable=store.durable)  # type: ignore[arg-type]


@router.post("", response_model=SpaceOut, status_code=201, dependencies=OWNER_WRITE)
def create_space(body: SpaceCreateIn, owner: Owner = Depends(work.require_owner),
                 spaces: Spaces = Depends(_spaces)) -> SpaceOut:
    with errors():
        return SpaceOut(**spaces.create(owner.owner_id, body.name, body.display_name))


@router.post("/join", response_model=SpaceOut, status_code=201, dependencies=OWNER_WRITE)
def join_space(body: JoinIn, request: Request, owner: Owner = Depends(work.require_owner),
               spaces: Spaces = Depends(_spaces),
               identity: session.Identity = Depends(session.current_identity)) -> SpaceOut:
    """Invalid, expired, used and revoked codes all answer ``404 invite_not_found``."""
    work._check_link_budget(request, identity)
    with errors():
        return SpaceOut(**spaces.join(owner.owner_id, body.code, body.display_name))


@router.get("/{space_id}", response_model=SpaceOut)
def get_space(space_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
              spaces: Spaces = Depends(_spaces)) -> SpaceOut:
    with errors():
        return SpaceOut(**spaces.get(owner.owner_id, space_id))


def _delete_memory_space_alerts(store: WorkStore, space_id: str) -> None:
    """Demo mode: the memory alert store has no cascade from the space."""
    if not isinstance(store, MemoryWorkStore):
        return
    from api.routes import alerts
    from fa.alerts.store import MemoryAlertStore

    alert_store = alerts.current_store(store)
    if isinstance(alert_store, MemoryAlertStore):
        alert_store.delete_space(space_id.lower())


@router.delete("/{space_id}", response_model=DeleteSpaceOut, dependencies=SPACE_WRITE)
def delete_space(body: DeleteSpaceIn, space_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                 store: WorkStore = Depends(work.require_store)) -> DeleteSpaceOut:
    if body.confirm != DELETE_SPACE_CONFIRMATION:
        raise work._error(422, "confirmation_required", f'Type "{DELETE_SPACE_CONFIRMATION}" to delete the space.')
    with errors():
        removed = store.spaces.delete(owner.owner_id, space_id)
    _delete_memory_space_alerts(store, space_id)
    return DeleteSpaceOut(deleted_items=removed)


# ---------------------------------------------------------------- invites --

@router.post("/{space_id}/invites", response_model=InviteCreatedOut, status_code=201, dependencies=SPACE_WRITE)
def create_invite(body: InviteIn, space_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                  spaces: Spaces = Depends(_spaces)) -> InviteCreatedOut:
    with errors():
        return InviteCreatedOut(**spaces.create_invite(owner.owner_id, space_id, body.role, body.expires_in_days))


@router.get("/{space_id}/invites", response_model=InviteListOut)
def list_invites(space_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                 spaces: Spaces = Depends(_spaces)) -> InviteListOut:
    with errors():
        return InviteListOut(invites=spaces.list_invites(owner.owner_id, space_id))  # type: ignore[arg-type]


@router.post("/{space_id}/invites/{invite_id}/revoke", response_model=InviteOut, dependencies=SPACE_WRITE)
def revoke_invite(space_id: str = _uuid_path(), invite_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                  spaces: Spaces = Depends(_spaces)) -> InviteOut:
    with errors():
        return InviteOut(**spaces.revoke_invite(owner.owner_id, space_id, invite_id))


# ---------------------------------------------------------------- members --

@router.post("/{space_id}/members/{member_id}/role", response_model=MemberOut, dependencies=SPACE_WRITE)
def change_role(body: RoleIn, space_id: str = _uuid_path(), member_id: str = _uuid_path(),
                owner: Owner = Depends(work.require_owner), spaces: Spaces = Depends(_spaces)) -> MemberOut:
    with errors():
        return MemberOut(**spaces.change_role(owner.owner_id, space_id, member_id, body.role))


@router.post("/{space_id}/members/{member_id}/revoke", response_model=MemberOut, dependencies=SPACE_WRITE)
def revoke_member(space_id: str = _uuid_path(), member_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                  spaces: Spaces = Depends(_spaces)) -> MemberOut:
    with errors():
        return MemberOut(**spaces.revoke_member(owner.owner_id, space_id, member_id))


@router.post("/{space_id}/leave", response_model=MemberOut, dependencies=SPACE_WRITE)
def leave_space(space_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                spaces: Spaces = Depends(_spaces)) -> MemberOut:
    with errors():
        return MemberOut(**spaces.leave(owner.owner_id, space_id))


# ------------------------------------------------------------------ items --

@router.post("/{space_id}/items", response_model=ItemOut, status_code=201, dependencies=SPACE_WRITE)
def share_item(body: ShareIn, response: Response, space_id: str = _uuid_path(),
               owner: Owner = Depends(work.require_owner), spaces: Spaces = Depends(_spaces)) -> ItemOut:
    """Copies the exact saved version (including any private notes in it). The same bytes again answer 200."""
    with errors():
        item, created = spaces.share(owner.owner_id, space_id, body.record_id, body.expected_sha256,
                                     body.supersedes_item_id)
    response.status_code = 201 if created else 200
    return ItemOut(**item)


@router.get("/{space_id}/items", response_model=ItemListOut)
def list_items(space_id: str = _uuid_path(), limit: int = Query(default=50, ge=1, le=MAX_LIST_LIMIT),
               cursor: str | None = Query(default=None, max_length=400), owner: Owner = Depends(work.require_owner),
               spaces: Spaces = Depends(_spaces)) -> ItemListOut:
    """Metadata, review status and ``superseded_by``, newest first."""
    after = work._decode_cursor(cursor)
    with errors():
        items, next_after = spaces.list_items(owner.owner_id, space_id, limit=limit, after=after)
    return ItemListOut(items=items, next_cursor=work._encode_cursor(next_after))  # type: ignore[arg-type]


@router.get("/{space_id}/items/{item_id}", response_model=ItemWithBodyOut)
def read_item(space_id: str = _uuid_path(), item_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
              spaces: Spaces = Depends(_spaces)) -> ItemWithBodyOut:
    with errors():
        return ItemWithBodyOut(**spaces.get_item(owner.owner_id, space_id, item_id))


@router.post("/{space_id}/items/{item_id}/retract", response_model=SpaceEventOut, dependencies=SPACE_WRITE)
def retract_item(space_id: str = _uuid_path(), item_id: str = _uuid_path(), owner: Owner = Depends(work.require_owner),
                 spaces: Spaces = Depends(_spaces)) -> SpaceEventOut:
    with errors():
        return SpaceEventOut(**spaces.retract(owner.owner_id, space_id, item_id))


@router.post("/{space_id}/items/{item_id}/review-requests", response_model=SpaceEventOut, status_code=201,
             dependencies=SPACE_WRITE)
def request_review(body: ReviewRequestIn, space_id: str = _uuid_path(), item_id: str = _uuid_path(),
                   owner: Owner = Depends(work.require_owner), spaces: Spaces = Depends(_spaces)) -> SpaceEventOut:
    with errors():
        return SpaceEventOut(**spaces.request_review(owner.owner_id, space_id, item_id, body.reviewer_member_id,
                                                     body.text))


@router.post("/{space_id}/items/{item_id}/comments", response_model=SpaceEventOut, status_code=201,
             dependencies=SPACE_WRITE)
def comment_item(body: CommentIn, space_id: str = _uuid_path(), item_id: str = _uuid_path(),
                 owner: Owner = Depends(work.require_owner), spaces: Spaces = Depends(_spaces)) -> SpaceEventOut:
    with errors():
        return SpaceEventOut(**spaces.comment(owner.owner_id, space_id, item_id, body.text))


@router.post("/{space_id}/items/{item_id}/decisions", response_model=SpaceEventOut, status_code=201,
             dependencies=SPACE_WRITE)
def decide_item(body: DecisionIn, space_id: str = _uuid_path(), item_id: str = _uuid_path(),
                owner: Owner = Depends(work.require_owner), spaces: Spaces = Depends(_spaces)) -> SpaceEventOut:
    """``409 stale_review`` (with ``latest_seq``) when another member wrote on the item after ``seen_seq``."""
    with errors():
        return SpaceEventOut(**spaces.decide(owner.owner_id, space_id, item_id, body.decision, body.expected_sha256,
                                             body.seen_seq, body.text))


@router.get("/{space_id}/events", response_model=SpaceEventListOut)
def list_events(space_id: str = _uuid_path(), item_id: str | None = Query(default=None, pattern=UUID_PATTERN),
                after_seq: int | None = Query(default=None, ge=0), limit: int = Query(default=50, ge=1, le=MAX_LIST_LIMIT),
                owner: Owner = Depends(work.require_owner), spaces: Spaces = Depends(_spaces)) -> SpaceEventListOut:
    """The trail in seq order (oldest first); page with ``after_seq``."""
    with errors():
        return SpaceEventListOut(**spaces.events(owner.owner_id, space_id, item_id=item_id, after_seq=after_seq,
                                                 limit=limit))


# ----------------------------------------------------------------- export --

def _provenance(data: dict) -> list[str]:
    item, review = data["item"], data["item"]["review"]
    sharer = item["shared_by"] or {"display_name": "Deleted member", "short_id": "------"}
    lines = [f"Team space: {exports.md_text(data['space_name'])}",
             f"Shared by {exports.md_text(sharer['display_name'])} ({sharer['short_id']}) on "
             f"{item['created_at'].isoformat()}. Names are entered by members and are not verified.",
             f"Shared version SHA-256: {item['sha256']} (item {item['item_id']})"]
    status = review["status"].replace("_", " ")
    if review["decided_by"] is not None and review["status"] in ("approved", "changes_requested"):
        reviewer = review["decided_by"]
        lines.append(f"Review status: {status} by {exports.md_text(reviewer['display_name'])} ({reviewer['short_id']}) "
                     f"at {review['decided_at'].isoformat()} on SHA-256 {review['decision_sha256']}")
    else:
        lines.append(f"Review status: {status}")
    if review["approved_version_is_older"]:
        lines.append(f"The approved version is older than this shared version (item {review['approved_item_id']}).")
    return lines


def _provenance_columns(data: dict) -> dict[str, str]:
    """The provenance a CSV export carries on every row (S9 F10): space, sharer, version, review at export."""
    item, review = data["item"], data["item"]["review"]
    sharer = item["shared_by"] or {"display_name": "Deleted member", "short_id": "------"}
    decided = review["decided_by"] if review["status"] in ("approved", "changes_requested") else None
    return {"space": data["space_name"], "shared_by": sharer["display_name"], "shared_by_short_id": sharer["short_id"],
            "item_id": item["item_id"], "item_sha256": item["sha256"], "review_status": review["status"],
            "reviewed_by": decided["display_name"] if decided else "",
            "reviewed_by_short_id": decided["short_id"] if decided else "",
            "reviewed_at": review["decided_at"].isoformat() if decided and review["decided_at"] else ""}


def _render(kind: str, body: object, saved_at: str, export_format: str, audience: str, include: list[str] | None,
            attachments: list[str] | None, provenance: list[str], columns: dict[str, str]) -> str:
    if export_format == "csv":
        return exports.render_csv(work._export_rows(kind, body, attachments), provenance=columns)
    if kind == "investigation_version" and export_format in ("md", "html"):
        document = exports.investigation_memo(body, saved_at=saved_at, audience=audience,  # type: ignore[arg-type]
                                              include=frozenset(include) if include is not None else None,
                                              attachment_ids=attachments)
    elif kind == "answer_snapshot" and export_format == "md":
        document = exports.cited_answer(body, saved_at=saved_at)  # type: ignore[arg-type]
    else:
        raise exports.ExportError(f"A {kind} item cannot be exported as {export_format}.")
    document.sections.insert(0, exports.Section("Provenance", "plain", [("line", line) for line in provenance]))
    return exports.render_markdown(document) if export_format == "md" else exports.render_html(document)


@router.get("/{space_id}/items/{item_id}/export")
def export_item(space_id: str = _uuid_path(), item_id: str = _uuid_path(),
                format: str = Query(default="md", pattern="^(md|html|csv)$"),
                audience: str = Query(default="client", pattern="^(private|client)$"),
                include: str | None = Query(default=None, max_length=200),
                attachments: str | None = Query(default=None, max_length=8000),
                owner: Owner = Depends(work.require_owner), spaces: Spaces = Depends(_spaces)) -> Response:
    """Phase 7 renderers with a provenance block. Only the member who shared the item may ask for
    ``audience=private``; everyone else gets ``client``, and their ``include`` never adds the
    author's judgment or private notes. ``X-Export-Audience`` says which audience was rendered."""
    with errors():
        data = spaces.export_item(owner.owner_id, space_id, item_id)
        body = parse_body(data["item"]["body"])
    effective = audience if data["is_sharer"] else "client"
    sections = work._parse_list(include, set(exports.SECTIONS))
    if not data["is_sharer"] and sections is not None:
        sections = [name for name in sections if name not in ("judgment", "notes")]
    provenance = _provenance(data)
    # A CSV carries the provenance as columns on every row, after the export columns (S9 F10).
    try:
        text = _render(data["item"]["kind"], body, data["item"]["created_at"].isoformat(), format, effective, sections,
                       work._parse_list(attachments), provenance, _provenance_columns(data))
    except exports.ExportError as error:
        raise work._error(422, "unsupported_export", str(error)) from None
    headers = {"Content-Disposition": f'attachment; filename="{data["item"]["item_id"]}.{format}"', **work.NO_STORE,
               "X-Export-Audience": effective, "X-Export-Lint": work._lint_header(format, text),
               "X-Space-Provenance": json.dumps(provenance, ensure_ascii=True)}
    return Response(content=text.encode("utf-8"), media_type=work.EXPORT_MEDIA[format], headers=headers)


__all__ = ["router", "reset_limits", "space_write_budget", "errors", "SPACE_WRITE"]
