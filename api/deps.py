"""The answer backend, loaded lazily.

``fa.pipeline`` pulls in LangChain, LangGraph and the OpenAI client: a second
or more of imports and a few hundred megabytes. It loads on first use so the
health check passes seconds after boot and a console-only page never pays for
it. Tests set ``_backend`` directly, the way they set ``ui.data._backend``.
"""
from __future__ import annotations

from typing import Any

_backend: Any = None
_loaded = False


def backend() -> Any:
    """Return ``fa.pipeline`` or ``None`` when it cannot be imported."""
    global _backend, _loaded
    if _backend is None and not _loaded:
        _loaded = True
        try:
            from fa import pipeline  # type: ignore

            _backend = pipeline
        except Exception:
            _backend = None
    return _backend


def reset() -> None:
    """Forget the loaded backend (tests)."""
    global _backend, _loaded
    _backend = None
    _loaded = False
