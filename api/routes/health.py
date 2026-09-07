"""Liveness for the platform health check and readiness for operators."""
from __future__ import annotations

from fastapi import APIRouter

from api import deps, runtime
from api.schemas import LiveOut, ReadinessOut

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("/live", response_model=LiveOut)
async def live() -> LiveOut:
    # Answers on the event loop: a saturated thread pool must not fail the platform check.
    return LiveOut()


@router.get("/ready", response_model=ReadinessOut)
def ready() -> ReadinessOut:
    status = runtime.runtime_status()
    if status.effective_mode is runtime.AppMode.DEMO:
        return ReadinessOut(ready=True, code="demo", message=status.detail)
    backend = deps.backend()
    if backend is not None and hasattr(backend, "readiness"):
        try:
            report = backend.readiness()
            return ReadinessOut(**{key: report.get(key) for key in ("ready", "code", "message")},
                                warnings=list(report.get("warnings") or []),
                                details=dict(report.get("details") or {}))
        except Exception:
            pass
    return ReadinessOut(ready=status.live_ready, code=status.availability.value, message=status.detail)
