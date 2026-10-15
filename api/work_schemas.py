"""Request and response shapes for the research account (``/api/work``)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

RecordKind = Literal["investigation_version", "note_version", "thesis_version", "thesis_grade",
                     "workspace_layout", "answer_snapshot", "pin_snapshot", "tombstone"]
ClientRecordKind = Literal["investigation_version", "note_version", "thesis_version", "thesis_grade",
                           "workspace_layout", "answer_snapshot", "pin_snapshot"]
ID_PATTERN = r"^[A-Za-z0-9:_-]{1,160}$"
SUBJECT_PATTERN = r"^[A-Z0-9][A-Z0-9.-]{0,11}$"
DELETE_CONFIRMATION = "delete all my saved research"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OwnerStatusOut(BaseModel):
    enabled: bool = Field(description="False when the server has no work store; nothing else is available then.")
    durable: bool = Field(description="False for the demo store, which is lost when the server restarts.")
    linked: bool
    created_at: datetime | None = None
    record_count: int = 0
    stored_chars: int = 0


class RecoveryKeyOut(BaseModel):
    recovery_key: str = Field(description="Shown once. The server keeps only its SHA-256.")


class LinkIn(_Strict):
    recovery_key: str = Field(min_length=1, max_length=200)


class RotateIn(_Strict):
    sign_out_other_devices: bool = False


class DeleteOwnerIn(_Strict):
    confirm: str = Field(max_length=100)


class DeleteOwnerOut(BaseModel):
    deleted_records: int


class RecordIn(_Strict):
    record_id: str = Field(pattern=ID_PATTERN)
    kind: ClientRecordKind
    subject: str | None = Field(default=None, pattern=SUBJECT_PATTERN)
    lineage_id: str | None = Field(default=None, pattern=ID_PATTERN)
    parent_ids: list[str] = Field(default_factory=list, max_length=1000)
    schema_version: int = Field(ge=1, le=1000)
    client_created_at: datetime | None = None
    body: str = Field(min_length=1, description="The exact JSON text the browser stored, as a string.")


class RecordSavedOut(BaseModel):
    record_id: str
    sha256: str = Field(description="Lowercase hex SHA-256 of the UTF-8 body bytes.")
    chars: int
    created_at: datetime
    status: Literal["created", "existing"]


class RecordMetaOut(BaseModel):
    record_id: str
    kind: RecordKind
    subject: str | None
    lineage_id: str | None
    parent_ids: list[str]
    schema_version: int
    client_created_at: datetime | None
    created_at: datetime
    sha256: str
    chars: int
    is_head: bool = Field(description="No other (non-tombstone) record of this owner names it as a parent.")
    withdrawn: bool


class RecordListOut(BaseModel):
    records: list[RecordMetaOut]
    next_cursor: str | None


class RecordOut(RecordMetaOut):
    body: str


class ThesisCheckIn(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9-]{1,40}$")
    metric: Literal["revenue_yoy", "eps_yoy", "gross_margin", "gross_margin_yoy", "op_margin", "fcf_margin", "eps",
                    "eps_vs_consensus", "revenue_vs_consensus", "guidance_vs_consensus", "call_commentary"]
    comparator: Literal[">=", "<="]
    threshold: FiniteFloat
    unit: Literal["%", "pp", "$"] | None = Field(default=None, description="Optional; must match the metric's unit when given.")


class SaveGradeIn(_Strict):
    record_id: str = Field(pattern=ID_PATTERN)
    thesis_version_id: str = Field(pattern=ID_PATTERN)


class ThesisGradeIn(_Strict):
    ticker: str = Field(pattern=SUBJECT_PATTERN)
    checks: list[ThesisCheckIn] = Field(min_length=1, max_length=20)
    investigation_id: str | None = Field(default=None, pattern=ID_PATTERN)
    save_as: SaveGradeIn | None = Field(default=None, description="Store this run as an immutable thesis_grade record.")


class ThesisResultOut(BaseModel):
    id: str
    metric: str
    label: str
    comparator: str
    threshold: float
    verdict: Literal["met", "missed", "cannot_grade"]
    state: Literal["met", "missed", "na", "pend"] = Field(description="The browser grader's state for the same inputs.")
    text: str
    value: float | None
    unit: str | None
    period: str | None
    period_label: str | None
    period_end: str | None
    accession: str | None
    form: str | None
    filed_at: str | None
    evidence_id: str | None
    reason: str | None


class ThesisGradeOut(BaseModel):
    graded_at: datetime
    ticker: str
    investigation_id: str | None = None
    metrics_snapshot_at: datetime | None = None
    is_synthetic: bool = False
    results: list[ThesisResultOut]
    saved: RecordSavedOut | None = None
