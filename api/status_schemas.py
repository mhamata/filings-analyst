"""The public status contract (GET /api/status, PHASE-8-SPEC D8.6)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ComponentState = Literal["ok", "breached", "saturated", "unavailable", "unmeasured"]
COMPONENT_ORDER = (
    "api", "api_availability", "database", "freshness_8k", "freshness_periodic", "watcher",
    "alert_evaluator", "alert_cursor_lag", "alert_creation", "alert_display", "answer_capacity",
)


class StatusComponentOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ComponentState
    measured_at: str | None = Field(default=None, description="ISO 8601 UTC time of the measurement; null when unmeasured")
    value: Any = Field(default=None, description='The measured value, or the string "unmeasured"')
    target: Any = Field(default=None, description="The SLO target this component is held to (docs/monitoring/SLO.md)")
    detail: str | None = None


class StatusOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generated_at: str
    mode: Literal["live", "demo", "unavailable"]
    overall: Literal["ok", "degraded"]
    slo_document: str = "docs/monitoring/SLO.md"
    components: dict[str, StatusComponentOut]
