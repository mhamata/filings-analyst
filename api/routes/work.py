"""The research account: durable, immutable saved work (Phase 7, D7.1-D7.8).

An owner is identified by a recovery key, never by the browser session. The
browser holds a signed ``fa_owner`` cookie; every owner response carries
``Cache-Control: no-store``; keys and cookies never reach URLs or logs. Every
POST and DELETE needs the ``X-Requested-With`` header and passes the write
limiter. Another owner's record answers 404 (existence is not revealed) and
no owner answers 401.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.routing import APIRoute
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from api import runtime, session
from api.limits import RateLimiter
from api.services import company_metrics
from api.work_schemas import (DELETE_CONFIRMATION, DeleteOwnerIn, DeleteOwnerOut, LinkIn, OwnerStatusOut, RecordIn,
                              RecordListOut, RecordMetaOut, RecordOut, RecordSavedOut, RecoveryKeyOut, RotateIn,
                              ThesisGradeIn, ThesisGradeOut)
from fa.config import settings
from fa.user_work import export_lint, exports, owner_keys, thesis, transfer
from fa.user_work.models import (RECORD_ID, Limits, Owner, PutResult, RecordInput, RecordMeta, RecordNotFound,
                                 RecordQuery, WorkError, parse_body)
from fa.user_work.store import MemoryWorkStore, WorkStore

# A saved investigation is at most 4,000,000 characters; as a JSON string
# inside the request it can grow with escapes. Only the record write takes
# this larger body; every other route keeps the application's 64 KB limit.
RECORD_REQUEST_MAX_BYTES = 16 * 1024 * 1024
LINK_LIMIT_PER_SESSION = (5, 60.0)
LINK_LIMIT_PER_ADDRESS = (30, 3600.0)
# New research accounts: five an hour per client address
# (WORK_OWNER_CREATIONS_PER_ADDRESS_PER_HOUR) and a process-wide ceiling
# (WORK_OWNER_CREATIONS_PER_HOUR), so dropping the session cookie cannot mint
# unlimited owners. Writes are also limited per owner, across every session and
# device that owner uses.
OWNER_CREATE_LIMIT_PER_ADDRESS = (settings.work_owner_creations_per_address_per_hour, 3600.0)
OWNER_WRITE_LIMIT = (60, 60.0)
MAX_LIST_LIMIT = 200
MAX_EXPORT_INVESTIGATIONS = 50
NO_STORE = {"Cache-Control": "no-store"}
_TOMBSTONE_NAMESPACE = uuid.UUID("6f1d3c55-2a5e-4f7b-9d0e-7b3a3f0c6a11")


class NoStoreRoute(APIRoute):
    """Every success response from the research account is ``no-store``; errors carry it via :func:`_error`."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def no_store(request: Request) -> Response:
            response = await handler(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        return no_store


class LargeBodyRoute(NoStoreRoute):
    """The record write alone may carry a full saved investigation."""

    async def handle(self, scope, receive, send) -> None:
        # A nested limit replaces the application's 64 KB limit for this route
        # only. FastAPI builds included routes' handlers inside handle(), so the
        # limit wraps handle() rather than self.app.
        parent = super().handle

        async def route_app(inner_scope, inner_receive, inner_send) -> None:
            await parent(inner_scope, inner_receive, inner_send)

        await RequestBodyLimitMiddleware(route_app, max_body_size=RECORD_REQUEST_MAX_BYTES)(scope, receive, send)


router = APIRouter(prefix="/api/work", tags=["research account"], route_class=NoStoreRoute)
WRITE = [Depends(session.require_csrf)]


# ----------------------------------------------------------------- errors --

def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": code, "message": message}}, headers=NO_STORE)


@contextmanager
def _store_errors() -> Iterator[None]:
    try:
        yield
    except WorkError as error:
        raise _error(error.status, error.code, str(error)) from None


# ------------------------------------------------------------------ store --

_store_lock = threading.Lock()
_store: WorkStore | None = None
_store_configured = False


def _limits() -> Limits:
    return Limits(record_max_chars=settings.work_record_max_chars, owner_max_records=settings.work_owner_max_records,
                  owner_max_chars=settings.work_owner_max_chars)


def _effective_mode() -> runtime.AppMode:
    mode = runtime.configured_mode()
    return runtime.runtime_status().effective_mode if mode is runtime.AppMode.AUTO else mode


def _build_store() -> WorkStore | None:
    demo = _effective_mode() is runtime.AppMode.DEMO
    enabled = settings.work_store_enabled if settings.work_store_enabled is not None else demo
    if not enabled:
        return None
    if demo:
        return MemoryWorkStore(_limits())
    from fa.user_work.postgres import PostgresWorkStore
    return PostgresWorkStore(settings.work_database_url or settings.database_url, _limits())


def configure_store(store: WorkStore | None) -> None:
    """Choose the store explicitly (tests and tools); None means "decide from the settings again"."""
    global _store, _store_configured
    with _store_lock:
        _store, _store_configured = store, store is not None


def current_store() -> WorkStore | None:
    global _store, _store_configured
    with _store_lock:
        if not _store_configured:
            _store, _store_configured = _build_store(), True
        return _store


def require_store() -> WorkStore:
    store = current_store()
    if store is None:
        raise _error(503, "work_store_disabled", "Saving research to an account is not available on this server.")
    return store


# ------------------------------------------------------------ owner cookie --

def _signer() -> owner_keys.OwnerCookieSigner:
    # The same SESSION_SECRET signs the session cookie; the owner cookie's
    # context label keeps one signature from ever validating as the other.
    return owner_keys.OwnerCookieSigner(session._SECRET)


def _current_owner(request: Request, store: WorkStore) -> Owner | None:
    """The owner this device's cookie names, if the cookie is valid and its generation is current."""
    claim = _signer().parse(request.cookies.get(owner_keys.OWNER_COOKIE))
    if claim is None:
        return None
    owner = store.owner(claim.owner_id)
    if owner is None or owner.generation != claim.generation:
        return None
    return owner


def require_owner(request: Request, store: WorkStore = Depends(require_store)) -> Owner:
    owner = _current_owner(request, store)
    if owner is None:
        raise _error(401, "no_owner", "Link this device to your research account first.")
    return owner


def _set_owner_cookie(request: Request, response: Response, owner: Owner) -> None:
    response.set_cookie(owner_keys.OWNER_COOKIE, _signer().token(owner.owner_id, owner.generation),
                        max_age=owner_keys.OWNER_COOKIE_MAX_AGE, httponly=True, samesite="lax",
                        secure=session._secure_cookie(request), path="/")


def _clear_owner_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(owner_keys.OWNER_COOKIE, path="/", httponly=True, samesite="lax",
                           secure=session._secure_cookie(request))


def _write_budget(identity: session.Identity = Depends(session.current_identity)) -> None:
    try:
        session.require_write_budget(identity)
    except HTTPException as error:
        raise _error(error.status_code, "rate_limited", session.WRITE_LIMITED_MESSAGE) from None


# ------------------------------------------------------------ rate limits --

link_session_limiter = RateLimiter(*LINK_LIMIT_PER_SESSION)
link_address_limiter = RateLimiter(*LINK_LIMIT_PER_ADDRESS, maxsize=200_000)
owner_address_limiter = RateLimiter(*OWNER_CREATE_LIMIT_PER_ADDRESS, maxsize=200_000)
owner_creation_limiter = RateLimiter(settings.work_owner_creations_per_hour, 3600.0, maxsize=10)
owner_write_limiter = RateLimiter(*OWNER_WRITE_LIMIT, maxsize=200_000)


def reset_limits() -> None:
    """Forget every research-account rate limit (tests)."""
    for limiter in (link_session_limiter, link_address_limiter, owner_address_limiter, owner_creation_limiter,
                    owner_write_limiter):
        limiter.clear()


def client_address(request: Request) -> str:
    """The client's address for per-address limits.

    Fly's edge proxy sets Fly-Client-IP and overwrites any client-supplied
    value, so the header is trusted only when this process runs on Fly
    (FLY_APP_NAME is set). Anywhere else (local development, a self-hosted
    server, the desktop proxy) a client could send any value, and the socket
    peer is the client."""
    if os.environ.get("FLY_APP_NAME", "").strip():
        forwarded = request.headers.get("fly-client-ip", "").strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def _check_link_budget(request: Request, identity: session.Identity) -> None:
    """Five attempts a minute per session and thirty an hour per client address, successful or not."""
    if not link_session_limiter.allow(identity.session_id) or not link_address_limiter.allow(client_address(request)):
        raise _error(429, "rate_limited", "Too many attempts. Wait and try again.")


def _check_owner_creation_budget(request: Request) -> None:
    """Five new accounts an hour per client address, and the process-wide hourly ceiling."""
    if not owner_address_limiter.allow(client_address(request)) or not owner_creation_limiter.allow("all"):
        raise _error(429, "rate_limited", "Too many research accounts were created. Wait and try again.")


def owner_write_budget(owner: Owner = Depends(require_owner)) -> None:
    """Writes per research account, in addition to the per-session budget."""
    if not owner_write_limiter.allow(str(owner.owner_id)):
        raise _error(429, "rate_limited", session.WRITE_LIMITED_MESSAGE)


# ------------------------------------------------------------------ owner --

@router.get("/owner", response_model=OwnerStatusOut)
def owner_status(request: Request) -> OwnerStatusOut:
    store = current_store()
    if store is None:
        return OwnerStatusOut(enabled=False, durable=False, linked=False)
    owner = _current_owner(request, store)
    if owner is None:
        return OwnerStatusOut(enabled=True, durable=store.durable, linked=False)
    with _store_errors():
        usage = store.usage(owner.owner_id)
    return OwnerStatusOut(enabled=True, durable=store.durable, linked=True, created_at=owner.created_at,
                          record_count=usage.record_count, stored_chars=usage.stored_chars)


@router.post("/owner", response_model=RecoveryKeyOut, status_code=201, dependencies=[*WRITE, Depends(_write_budget)])
def create_owner(request: Request, response: Response, store: WorkStore = Depends(require_store)) -> RecoveryKeyOut:
    if _current_owner(request, store) is not None:
        raise _error(409, "owner_exists", "This device is already linked to a research account.")
    _check_owner_creation_budget(request)
    recovery_key = owner_keys.new_recovery_key()
    owner = store.create_owner(owner_keys.key_hash(recovery_key))  # type: ignore[arg-type]
    _set_owner_cookie(request, response, owner)
    return RecoveryKeyOut(recovery_key=recovery_key)


@router.post("/owner/link", status_code=204, dependencies=[*WRITE, Depends(_write_budget)])
def link_owner(body: LinkIn, request: Request, store: WorkStore = Depends(require_store),
               identity: session.Identity = Depends(session.current_identity)) -> Response:
    _check_link_budget(request, identity)
    digest = owner_keys.key_hash(body.recovery_key)
    owner = store.owner_by_key_hash(digest) if digest is not None else None
    if owner is None:
        # One answer for a malformed key and an unknown key.
        raise _error(401, "invalid_key", "That recovery key was not accepted.")
    response = Response(status_code=204)
    _set_owner_cookie(request, response, owner)
    return response


@router.post("/owner/rotate", response_model=RecoveryKeyOut, dependencies=[*WRITE, Depends(_write_budget)])
def rotate_owner_key(body: RotateIn, request: Request, response: Response, owner: Owner = Depends(require_owner),
                     store: WorkStore = Depends(require_store)) -> RecoveryKeyOut:
    recovery_key = owner_keys.new_recovery_key()
    with _store_errors():
        rotated = store.rotate_key(owner.owner_id, owner_keys.key_hash(recovery_key),  # type: ignore[arg-type]
                                   sign_out_other_devices=body.sign_out_other_devices)
    _set_owner_cookie(request, response, rotated)
    return RecoveryKeyOut(recovery_key=recovery_key)


@router.post("/owner/unlink", status_code=204, dependencies=[*WRITE, Depends(_write_budget)])
def unlink_owner(request: Request) -> Response:
    response = Response(status_code=204)
    _clear_owner_cookie(request, response)
    return response


def _delete_memory_alert_data(store: WorkStore, owner: Owner) -> None:
    """Demo mode: the memory alert store has no cascade, so the owner's alert data goes here.

    In Postgres the alert tables cascade from work_owners inside the purge."""
    if not isinstance(store, MemoryWorkStore):
        return  # never open the Postgres alert pool just to delete
    from api.routes import alerts
    from fa.alerts.store import MemoryAlertStore

    alert_store = alerts.current_store(store)
    if isinstance(alert_store, MemoryAlertStore):
        alert_store.delete_owner(str(owner.owner_id))
        alert_store.prune_spaces()  # spaces this owner was the only member of were purged (D9.6)


@router.delete("/owner", response_model=DeleteOwnerOut, dependencies=[*WRITE, Depends(_write_budget)])
def delete_owner(body: DeleteOwnerIn, request: Request, response: Response, owner: Owner = Depends(require_owner),
                 store: WorkStore = Depends(require_store)) -> DeleteOwnerOut:
    if body.confirm != DELETE_CONFIRMATION:
        raise _error(422, "confirmation_required", f'Type "{DELETE_CONFIRMATION}" to delete the account.')
    with _store_errors():
        removed = store.delete_owner(owner.owner_id)
    _delete_memory_alert_data(store, owner)
    _clear_owner_cookie(request, response)
    return DeleteOwnerOut(deleted_records=removed)


# ---------------------------------------------------------------- records --

def _meta_out(meta: RecordMeta) -> RecordMetaOut:
    return RecordMetaOut(record_id=meta.record_id, kind=meta.kind, subject=meta.subject,  # type: ignore[arg-type]
                         lineage_id=meta.lineage_id, parent_ids=list(meta.parent_ids),
                         schema_version=meta.schema_version, client_created_at=meta.client_created_at,
                         created_at=meta.created_at, sha256=meta.sha256.hex(), chars=meta.chars,
                         is_head=meta.is_head, withdrawn=meta.withdrawn)


def _saved_out(result: PutResult) -> RecordSavedOut:
    return RecordSavedOut(record_id=result.meta.record_id, sha256=result.meta.sha256.hex(), chars=result.meta.chars,
                          created_at=result.meta.created_at, status=result.status)  # type: ignore[arg-type]


def save_record(body: RecordIn, response: Response, owner: Owner = Depends(require_owner),
                store: WorkStore = Depends(require_store)) -> RecordSavedOut:
    """Same id and bytes: ``existing`` (200). Same id, other bytes: 409, never overwritten."""
    record = RecordInput(record_id=body.record_id, kind=body.kind, subject=body.subject, lineage_id=body.lineage_id,
                         parent_ids=tuple(body.parent_ids), schema_version=body.schema_version,
                         client_created_at=body.client_created_at, body=body.body)
    with _store_errors():
        result = store.put_record(owner.owner_id, record)
    response.status_code = 201 if result.status == "created" else 200
    return _saved_out(result)


router.add_api_route("/records", save_record, methods=["POST"], response_model=RecordSavedOut, status_code=201,
                     dependencies=[*WRITE, Depends(_write_budget), Depends(owner_write_budget)],
                     route_class_override=LargeBodyRoute)


def _decode_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor:
        return None
    try:
        created_at, record_id = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii") + b"=="))
        moment = datetime.fromisoformat(created_at)
        if moment.tzinfo is None:
            # Comparing it with stored times would fail (memory) or depend on the session zone (Postgres).
            raise ValueError("a cursor time needs a zone")
        return moment, str(record_id)
    except (ValueError, TypeError, binascii.Error, UnicodeError):
        raise _error(422, "invalid_cursor", "The page cursor is not valid.") from None


def _encode_cursor(after: tuple[datetime, str] | None) -> str | None:
    if after is None:
        return None
    raw = json.dumps([after[0].isoformat(), after[1]]).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


@router.get("/records", response_model=RecordListOut)
def list_records(kind: str | None = Query(default=None, max_length=40),
                 subject: str | None = Query(default=None, pattern=r"^[A-Z0-9][A-Z0-9.-]{0,11}$"),
                 lineage_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9:_-]{1,160}$"),
                 include_withdrawn: bool = False, limit: int = Query(default=50, ge=1, le=MAX_LIST_LIMIT),
                 cursor: str | None = Query(default=None, max_length=400),
                 owner: Owner = Depends(require_owner), store: WorkStore = Depends(require_store)) -> RecordListOut:
    """Metadata only, newest first."""
    query = RecordQuery(kind=kind, subject=subject, lineage_id=lineage_id, include_withdrawn=include_withdrawn,
                        limit=limit, after=_decode_cursor(cursor))
    with _store_errors():
        page = store.list_records(owner.owner_id, query)
    return RecordListOut(records=[_meta_out(meta) for meta in page.records], next_cursor=_encode_cursor(page.next_after))


RecordIdPath = Path(pattern=r"^[A-Za-z0-9:_-]{1,160}$")


@router.get("/records/{record_id}", response_model=RecordOut)
def read_record(record_id: str = RecordIdPath, owner: Owner = Depends(require_owner),
                store: WorkStore = Depends(require_store)) -> RecordOut:
    """The exact stored body string and its SHA-256."""
    with _store_errors():
        stored = store.get_record(owner.owner_id, record_id)
    return RecordOut(**_meta_out(stored.meta).model_dump(), body=stored.body)


def _tombstone_id(owner: Owner, record_id: str) -> str:
    """One tombstone per withdrawn record, so a repeated withdraw is idempotent."""
    return f"tombstone-{uuid.uuid5(_TOMBSTONE_NAMESPACE, f'{owner.owner_id}:{record_id}')}"


@router.post("/records/{record_id}/withdraw", response_model=RecordSavedOut,
             dependencies=[*WRITE, Depends(_write_budget), Depends(owner_write_budget)])
def withdraw_record(record_id: str = RecordIdPath, owner: Owner = Depends(require_owner),
                    store: WorkStore = Depends(require_store)) -> RecordSavedOut:
    """Writes a tombstone naming the record; nothing is rewritten or removed.

    The store answers 409 when another record holds the tombstone id; the
    check below also refuses anything under that id that is not this
    record's own tombstone, so a planted record never turns withdraw into a
    silent no-op."""
    with _store_errors():
        target = store.get_record(owner.owner_id, record_id).meta
        if target.kind == "tombstone":
            raise _error(422, "invalid_record", "A withdrawal cannot itself be withdrawn.")
        result = store.put_record(owner.owner_id, RecordInput(
            record_id=_tombstone_id(owner, record_id), kind="tombstone", subject=target.subject,
            lineage_id=target.lineage_id, parent_ids=(record_id,), schema_version=1, client_created_at=None,
            body=json.dumps({"withdraws": record_id}, separators=(",", ":"))))
    if result.meta.kind != "tombstone" or tuple(result.meta.parent_ids) != (record_id,):
        raise _error(409, "record_conflict", "A different record is already saved under this record's withdrawal id.")
    return _saved_out(result)


# ---------------------------------------------------------------- exports --

EXPORT_MEDIA = {"md": "text/markdown; charset=utf-8", "html": "text/html; charset=utf-8", "csv": "text/csv; charset=utf-8"}


def _parse_list(value: str | None, allowed: set[str] | None = None) -> list[str] | None:
    if value is None:
        return None
    items = [item.strip() for item in value.split(",") if item.strip()]
    if allowed is not None and any(item not in allowed for item in items):
        raise _error(422, "invalid_request", f"Choose from: {', '.join(sorted(allowed))}.")
    return items


def _render_export(kind: str, body: object, saved_at: str, export_format: str, audience: str,
                   include: list[str] | None, attachments: list[str] | None) -> str:
    if kind == "investigation_version" and export_format in ("md", "html"):
        document = exports.investigation_memo(body, saved_at=saved_at, audience=audience,  # type: ignore[arg-type]
                                              include=frozenset(include) if include is not None else None,
                                              attachment_ids=attachments)
        return exports.render_markdown(document) if export_format == "md" else exports.render_html(document)
    if kind == "answer_snapshot" and export_format == "md":
        return exports.render_markdown(exports.cited_answer(body, saved_at=saved_at))  # type: ignore[arg-type]
    if export_format == "csv":
        return exports.render_csv(_export_rows(kind, body, attachments))
    raise exports.ExportError(f"A {kind} record cannot be exported as {export_format}.")


def _export_rows(kind: str, body: object, attachments: list[str] | None) -> list[dict[str, str]]:
    """The CSV figure rows of a record (shared with the team-space export)."""
    if kind not in ("investigation_version", "answer_snapshot", "pin_snapshot"):
        raise exports.ExportError(f"A {kind} record cannot be exported as csv.")
    return (exports.version_rows(body, attachments) if kind == "investigation_version"  # type: ignore[arg-type]
            else exports.answer_rows(body) if kind == "answer_snapshot" else exports.pin_rows(body))  # type: ignore[arg-type]


def _lint_header(export_format: str, text: str) -> str:
    if export_format == "csv":
        report = export_lint.lint_csv(text)
        return f"{'pass' if report.ok else 'fail'}; rows={report.claim_lines}; errors={len(report.errors)}"
    report = export_lint.lint_html(text) if export_format == "html" else export_lint.lint_markdown(text)
    return f"{'pass' if report.ok else 'fail'}; claims={report.claim_lines}; sources={report.sources}; errors={len(report.errors)}"


@router.get("/records/{record_id}/export")
def export_record(record_id: str = RecordIdPath, format: str = Query(default="md", pattern="^(md|html|csv)$"),
                  audience: str = Query(default="private", pattern="^(private|client)$"),
                  include: str | None = Query(default=None, max_length=200),
                  attachments: str | None = Query(default=None, max_length=8000),
                  owner: Owner = Depends(require_owner), store: WorkStore = Depends(require_store)) -> Response:
    """Reproduced from the stored bytes of one saved record; ``X-Export-Lint`` reports the claim check."""
    with _store_errors():
        stored = store.get_record(owner.owner_id, record_id)
        body = parse_body(stored.body)
    try:
        text = _render_export(stored.meta.kind, body, stored.meta.created_at.isoformat(), format, audience,
                              _parse_list(include, set(exports.SECTIONS)), _parse_list(attachments))
    except exports.ExportError as error:
        raise _error(422, "unsupported_export", str(error)) from None
    headers = {"Content-Disposition": f'attachment; filename="{record_id}.{format}"', **NO_STORE}
    headers["X-Export-Lint"] = _lint_header(format, text)
    return Response(content=text.encode("utf-8"), media_type=EXPORT_MEDIA[format], headers=headers)


@router.get("/export/investigations")
def export_investigations(ids: str = Query(min_length=1, max_length=8200), owner: Owner = Depends(require_owner),
                          store: WorkStore = Depends(require_store)) -> Response:
    """Every saved update of the selected investigations, in the browser's version-1 backup envelope."""
    selected = _parse_list(ids) or []
    if len(selected) > MAX_EXPORT_INVESTIGATIONS or any(not RECORD_ID.match(item) for item in selected):
        raise _error(422, "invalid_request", f"Choose 1 to {MAX_EXPORT_INVESTIGATIONS} investigation ids.")
    with _store_errors():
        records = [record for record in store.records_in_lineages(owner.owner_id, "investigation_version", selected)
                   if not record.meta.withdrawn]
    if not records or {record.meta.lineage_id for record in records} != set(selected):
        raise _error(404, "not_found", "A selected investigation has no saved updates in this account.")
    try:
        text = transfer.investigation_envelope(records)
    except transfer.EnvelopeTooLarge as error:
        raise _error(413, "export_too_large", str(error)) from None
    return Response(content=text.encode("utf-8"), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="investigations-backup.json"', **NO_STORE})


# ----------------------------------------------------------------- thesis --

def _metrics_for(ticker: str) -> tuple[dict | None, str | None]:
    """The terminal's own company-metrics view (quarterly), or why it is unavailable."""
    try:
        return company_metrics.metrics_view(ticker, "quarterly").model_dump(mode="json"), None
    except runtime.DataUnavailable as error:
        return None, error.user_message
    except LookupError:
        return None, "the company is not in the corpus"


def _grade_one(check, metrics: dict | None, unavailable: str | None) -> dict:
    entry = {"id": check.id, "metric": check.metric, "op": check.comparator, "threshold": check.threshold}
    definition = thesis.CHECK_METRICS[check.metric]
    result = thesis.check_result(entry, metrics, unavailable)
    if check.unit is not None and definition["kind"] == "metric" and check.unit != definition["unit"]:
        result.update(verdict="cannot_grade", state="pend", reason=(
            f'Cannot grade: the check is written in "{check.unit}" but this metric is graded in "{definition["unit"]}".'),
            value=None, unit=None, evidence_id=None, accession=None, form=None, filed_at=None)
    return result


def _save_grade(store: WorkStore, owner: Owner, body: ThesisGradeIn, payload: dict) -> RecordSavedOut:
    assert body.save_as is not None
    with _store_errors():
        version = store.get_record(owner.owner_id, body.save_as.thesis_version_id).meta
        if version.kind != "thesis_version" or version.withdrawn:
            raise RecordNotFound("Record not found.")
        result = store.put_record(owner.owner_id, RecordInput(
            record_id=body.save_as.record_id, kind="thesis_grade", subject=body.ticker,
            lineage_id=version.lineage_id or version.record_id, parent_ids=(version.record_id,), schema_version=1,
            client_created_at=None, body=json.dumps({**payload, "thesis_version_id": version.record_id},
                                                    ensure_ascii=False, separators=(",", ":"))))
    return _saved_out(result)


@router.post("/thesis/grade", response_model=ThesisGradeOut, dependencies=[*WRITE, Depends(_write_budget)])
def grade_thesis(body: ThesisGradeIn, request: Request) -> ThesisGradeOut:
    """Grades against the same company metrics the terminal shows; no new financial calculation."""
    metrics, unavailable = _metrics_for(body.ticker)
    results = [_grade_one(check, metrics, unavailable) for check in body.checks]
    payload = {"graded_at": datetime.now(timezone.utc).isoformat(), "ticker": body.ticker,
               "investigation_id": body.investigation_id,
               "metrics_snapshot_at": (metrics or {}).get("snapshot_at"),
               "is_synthetic": bool((metrics or {}).get("is_synthetic")), "results": results}
    saved = None
    if body.save_as is not None:
        store = require_store()
        saved = _save_grade(store, require_owner(request, store), body, payload)
    return ThesisGradeOut(**payload, saved=saved)
