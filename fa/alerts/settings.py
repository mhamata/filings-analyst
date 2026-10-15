"""Alert settings, read from the environment when asked.

The alert worker keeps its own settings instead of extending ``fa.config``:
the phase 7 builder owns that module, and reading at call time lets tests set
the environment per case. The SEC user agent and the request limits still come
from ``fa.config`` through ``EdgarClient`` (DECISIONS §3).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

# The current-filings feed is polled every 60 s (PHASE-8-SPEC D8.2) and the
# per-company submissions sweep every 15 minutes.
DEFAULT_POLL_SECONDS = 60
MIN_POLL_SECONDS = 15
DEFAULT_SUBMISSIONS_SECONDS = 900
# One feed request per form prefix. The feed's type filter is a prefix match:
# 8-K also returns 8-K/A, and 10-K also returns 10-K/A and 10-KT (verified
# against the live feed on 2026-10-15, docs/monitoring/S8-SERVER-REPORT.md).
DEFAULT_FEED_FORMS = ("8-K", "10-Q", "10-K")
FEED_COUNT = 100
# The submissions sweep records only filings this recent, so adding a rule for
# a company never floods the ledger with its history.
SUBMISSIONS_LOOKBACK_DAYS = 3


def _boolean(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be one of 1/0, true/false, yes/no, or on/off")


def _forms(raw: str | None) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return DEFAULT_FEED_FORMS
    forms = tuple(dict.fromkeys(part.strip().upper() for part in raw.split(",") if part.strip()))
    allowed = set(DEFAULT_FEED_FORMS)
    unknown = [form for form in forms if form not in allowed]
    if unknown:
        raise ValueError(f"ALERTS_FEED_FORMS accepts only {', '.join(DEFAULT_FEED_FORMS)}")
    return forms


@dataclass(frozen=True)
class AlertSettings:
    enabled: bool
    work_database_url: str
    corpus_database_url: str
    poll_seconds: int
    submissions_seconds: int
    feed_forms: tuple[str, ...]
    cache_dir: str


def load() -> AlertSettings:
    """The alert settings from the current environment.

    ``WORK_DATABASE_URL`` holds the alert tables and defaults to
    ``DATABASE_URL``; the corpus (``facts``, ``filings``) is always read from
    ``DATABASE_URL`` and only read."""
    corpus = os.environ.get("DATABASE_URL", "").strip()
    work = os.environ.get("WORK_DATABASE_URL", "").strip() or corpus
    poll = int(os.environ.get("ALERTS_POLL_SECONDS", str(DEFAULT_POLL_SECONDS)))
    if poll < MIN_POLL_SECONDS:
        raise ValueError(f"ALERTS_POLL_SECONDS must be at least {MIN_POLL_SECONDS}")
    sweep = int(os.environ.get("ALERTS_SUBMISSIONS_SECONDS", str(DEFAULT_SUBMISSIONS_SECONDS)))
    if sweep < poll:
        raise ValueError("ALERTS_SUBMISSIONS_SECONDS must be at least ALERTS_POLL_SECONDS")
    return AlertSettings(
        enabled=_boolean("ALERTS_ENABLED", False),
        work_database_url=work,
        corpus_database_url=corpus,
        poll_seconds=poll,
        submissions_seconds=sweep,
        feed_forms=_forms(os.environ.get("ALERTS_FEED_FORMS")),
        cache_dir=os.environ.get("CACHE_DIR", ".cache/edgar"),
    )
