"""Dependency-free parsing for external capability flags."""
from __future__ import annotations

import os
from typing import Mapping


def environment_flag(
    name: str, environ: Mapping[str, str] | None = None
) -> bool:
    environment = os.environ if environ is None else environ
    return environment.get(name, "0").strip().casefold() in {
        "1",
        "true",
        "yes",
        "on",
    }


def public_ingestion_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Return whether an external ingestion trigger was explicitly enabled."""
    return environment_flag("ALLOW_PUBLIC_INGEST", environ)
