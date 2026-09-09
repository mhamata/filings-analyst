"""Runtime trust modes, ported from ``ui/data.py`` without Streamlit.

``APP_MODE=demo`` serves clearly labelled synthetic fixtures. ``live`` never
substitutes synthetic data when a dependency fails. ``auto`` performs one
health decision and may start a clearly labelled demo.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Any

from api import deps
from api.cache import cached
from fa.runtime_flags import environment_flag, public_ingestion_enabled

RUNTIME_TTL_SECONDS = 20.0


class AppMode(str, Enum):
    DEMO = "demo"
    LIVE = "live"
    AUTO = "auto"


class Availability(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class RuntimeStatus:
    requested_mode: AppMode
    effective_mode: AppMode
    availability: Availability
    label: str
    detail: str
    is_synthetic: bool

    @property
    def live_ready(self) -> bool:
        return (self.effective_mode is AppMode.LIVE
                and self.availability is Availability.HEALTHY)


@dataclass(frozen=True)
class QueryReadiness:
    ready: bool
    code: str
    message: str


class DataUnavailable(RuntimeError):
    """Safe client-facing service failure with no internal exception details."""

    def __init__(self, service: str, message: str) -> None:
        super().__init__(message)
        self.service = service
        self.user_message = message


def configured_mode(value: str | None = None) -> AppMode:
    raw = value if value is not None else os.environ.get("APP_MODE", "auto")
    try:
        return AppMode(raw.strip().lower())
    except ValueError as error:
        raise ValueError("APP_MODE must be one of: demo, live, auto") from error


def _backend_is_healthy(backend: Any) -> tuple[bool, str]:
    if backend is None:
        return False, "The filing database service is not installed."
    try:
        if hasattr(backend, "readiness"):
            report = backend.readiness()
            if isinstance(report, dict):
                return bool(report.get("ready")), str(report.get("message") or "")
            return bool(report), ""
        # Importing the backend proves nothing. This compatibility probe proves
        # that Postgres and its minimum schema answer a real read.
        backend.ingested_tickers()
        return True, ""
    except Exception:
        return False, "The filing database is unavailable or not initialized."


def resolve_runtime_status(requested: AppMode, backend: Any) -> RuntimeStatus:
    """Resolve one product mode before any data is served."""
    if requested is AppMode.DEMO:
        return RuntimeStatus(
            requested, AppMode.DEMO, Availability.HEALTHY, "DEMO DATA",
            "Synthetic examples are active; no displayed filing figure is live.", True)

    healthy, detail = _backend_is_healthy(backend)
    if healthy:
        return RuntimeStatus(
            requested, AppMode.LIVE, Availability.HEALTHY, "LIVE · XBRL",
            detail or "Structured facts are available from the filing database.",
            False)

    if requested is AppMode.AUTO:
        return RuntimeStatus(
            requested, AppMode.DEMO, Availability.DEGRADED, "DEMO DATA",
            "Live filing data is unavailable, so auto mode started a clearly labelled demo.",
            True)

    return RuntimeStatus(
        requested, AppMode.LIVE, Availability.UNAVAILABLE, "LIVE · UNAVAILABLE",
        detail or "The live filing service is unavailable.", False)


@cached(ttl=RUNTIME_TTL_SECONDS, maxsize=1)
def runtime_status() -> RuntimeStatus:
    return resolve_runtime_status(configured_mode(), deps.backend())


def require_live_backend(service: str = "filing data") -> Any:
    status = runtime_status()
    backend = deps.backend()
    if not status.live_ready or backend is None:
        raise DataUnavailable(
            service, "Live filing data is unavailable. Check the database connection "
            "and migrations, then retry.")
    return backend


def require_user_key() -> bool:
    """Same spellings as ``fa.config`` (1/true/yes/on), so the readiness gate
    and the pipeline never disagree about whether a visitor key is needed."""
    return environment_flag("REQUIRE_USER_KEY")


def question_limit() -> int:
    return int(os.environ.get("SESSION_QUESTION_LIMIT", "40"))


def web_enrichment_default() -> bool:
    """Web background is on unless the operator turns it off for the deployment."""
    return os.environ.get("WEB_ENRICH", "1").strip().casefold() not in {"0", "false", "no", "off"}


def query_readiness(api_key: str | None) -> QueryReadiness:
    status = runtime_status()
    if status.effective_mode is AppMode.DEMO:
        return QueryReadiness(True, "demo", "Demo questions use synthetic examples.")
    if not status.live_ready:
        return QueryReadiness(False, "backend_unavailable", status.detail)
    operator_key_available = bool(os.environ.get("OPENAI_API_KEY", "").strip())
    if not api_key and (require_user_key() or not operator_key_available):
        return QueryReadiness(
            False, "api_key_required",
            "Add an OpenAI API key to ask live questions. It stays in session memory only.")
    return QueryReadiness(True, "ready", "Live filing questions are ready.")


def can_ingest() -> bool:
    return ingestion_unavailable_reason() is None


def ingestion_unavailable_reason() -> str | None:
    if not runtime_status().live_ready or not public_ingestion_enabled():
        return "Ingestion is operator-only on this deployment."
    if environment_flag("CORPUS_TRANSFER_ACTIVE"):
        from fa.public_ingestion import MAINTENANCE_MESSAGE
        return MAINTENANCE_MESSAGE
    from fa.config import settings
    from fa.ingestion_budget import configuration_reason
    return configuration_reason(settings)


def ingestion_policy() -> dict | None:
    from fa.config import settings
    from fa.ingestion_budget import IngestionBudgetError
    from fa.public_ingestion import ingestion_policy as policy
    try:
        return policy(settings)
    except IngestionBudgetError:
        return None


def watcher_enabled() -> bool:
    return environment_flag("WATCHER_ENABLED")
