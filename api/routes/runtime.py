"""The trust mode and deployment posture the client renders as its mode pill."""
from __future__ import annotations

from fastapi import APIRouter

from api import runtime
from api.schemas import RuntimeOut

router = APIRouter(prefix="/api", tags=["runtime"])


@router.get("/runtime", response_model=RuntimeOut)
def runtime_info() -> RuntimeOut:
    status = runtime.runtime_status()
    return RuntimeOut(
        mode=status.effective_mode.value,
        requested_mode=status.requested_mode.value,
        availability=status.availability.value,
        label=status.label,
        detail=status.detail,
        is_synthetic=status.is_synthetic,
        live_ready=status.live_ready,
        require_user_key=runtime.require_user_key(),
        question_limit=runtime.question_limit(),
        can_ingest=runtime.can_ingest(),
        ingest_unavailable_reason=runtime.ingestion_unavailable_reason(),
        ingestion_policy=runtime.ingestion_policy(),
        web_enrich_default=runtime.web_enrichment_default(),
        watcher_enabled=runtime.watcher_enabled(),
        filing_scope_supported=True,
    )
