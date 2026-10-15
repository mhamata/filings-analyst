"""Service-level measurements for the status page and the delivery report.

The targets are written in docs/monitoring/SLO.md. Every measurement either
comes from a stored timestamp or is reported as ``unmeasured``; nothing is
estimated. Missing, timezone-free or negative durations count as unmeasured,
following the freshness rule in DECISIONS-v1.2 §4.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

# SLO targets (docs/monitoring/SLO.md).
ALERT_CREATION_P95_MINUTES = 10.0
ALERT_DISPLAY_P95_MINUTES = 2.0
EVALUATOR_RUN_AGE_MINUTES = 5.0
WATCHER_RUN_AGE_MINUTES = 30.0  # two 900 s watcher polls
API_AVAILABILITY_TARGET = "99.5% monthly"

FORM_GROUPS = ("8-K", "10-Q", "10-K")


def form_group(form: str | None) -> str:
    base = (form or "").upper().removesuffix("/A")
    if base in ("10-KT",):
        return "10-K"
    return base if base in FORM_GROUPS else "other"


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Nearest-rank percentile, the same rule as fa.operations._percentile."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return round(ordered[index], 2)


def minutes_between(start: datetime | None, end: datetime | None) -> float | None:
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        return None
    if start.tzinfo is None or end.tzinfo is None:
        return None
    minutes = (end - start).total_seconds() / 60
    return minutes if minutes >= 0 else None


@dataclass
class LatencySummary:
    considered: int = 0
    measured: int = 0
    unmeasured: int = 0
    p50_minutes: float | None = None
    p95_minutes: float | None = None
    max_minutes: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def summarize(pairs: Iterable[tuple[datetime | None, datetime | None]]) -> LatencySummary:
    values: list[float] = []
    summary = LatencySummary()
    for start, end in pairs:
        summary.considered += 1
        minutes = minutes_between(start, end)
        if minutes is None:
            summary.unmeasured += 1
        else:
            values.append(minutes)
    summary.measured = len(values)
    summary.p50_minutes = percentile(values, 0.50)
    summary.p95_minutes = percentile(values, 0.95)
    summary.max_minutes = round(max(values), 2) if values else None
    return summary


_STAGES = {
    "accepted_to_discovered": ("accepted_at", "discovered_at"),
    "discovered_to_created": ("discovered_at", "created_at"),
    "accepted_to_created": ("accepted_at", "created_at"),
    "created_to_shown": ("created_at", "shown_at"),
    "accepted_to_shown": ("accepted_at", "shown_at"),
}


def delivery_summary(events: Sequence[dict]) -> dict[str, Any]:
    """Delivery stages by form group, from alert event rows.

    ``accepted_to_discovered`` counts each accession once (several rules can
    fire on one filing); the other stages count events. An event not yet
    shown is unmeasured for the shown stages and counted in ``not_shown``."""
    groups: dict[str, list[dict]] = {}
    for event in events:
        groups.setdefault(form_group(event.get("form")), []).append(event)
    groups["all"] = list(events)
    result: dict[str, Any] = {}
    for name, rows in groups.items():
        per_filing = {row.get("accession") or id(row): row for row in rows}
        stages = {}
        for stage, (start, end) in _STAGES.items():
            source = per_filing.values() if stage == "accepted_to_discovered" else rows
            stages[stage] = summarize((row.get(start), row.get(end)) for row in source).as_dict()
        result[name] = {"events": len(rows), "filings": len(per_filing),
                        "not_shown": sum(1 for row in rows if row.get("shown_at") is None),
                        "shown_by_channel": _channels(rows), "stages": stages}
    return result


def _channels(rows: Iterable[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        channel = row.get("shown_channel")
        if channel:
            counts[channel] = counts.get(channel, 0) + 1
    return counts


def read_delivery_events(work, start: datetime, end: datetime) -> list[dict]:
    rows = work.execute(
        """select e.accession, e.form, e.kind, e.accepted_at, coalesce(d.discovered_at, e.discovered_at),
                  e.created_at, e.shown_at, e.shown_channel
           from alert_events e left join discovered_filings d on d.accession = e.accession
           where e.created_at >= %s and e.created_at < %s
           order by e.created_at""", (start, end)).fetchall()
    keys = ("accession", "form", "kind", "accepted_at", "discovered_at", "created_at", "shown_at", "shown_channel")
    return [dict(zip(keys, row)) for row in rows]


# ------------------------------------------------------------ status page --

def component(state: str, *, value: Any = None, target: Any = None, measured_at: datetime | None = None,
              detail: str | None = None) -> dict[str, Any]:
    return {"state": state, "measured_at": measured_at.isoformat() if measured_at else None,
            "value": value, "target": target, "detail": detail}


def unmeasured(target: Any, detail: str) -> dict[str, Any]:
    return component("unmeasured", value="unmeasured", target=target, detail=detail)


def run_age_component(last_finished: datetime | None, now: datetime, target_minutes: float,
                      what: str) -> dict[str, Any]:
    target = {"max_age_minutes": target_minutes}
    if last_finished is None:
        return unmeasured(target, f"no finished {what} run is recorded")
    age = minutes_between(last_finished, now)
    if age is None:
        return unmeasured(target, f"the last {what} run time is not usable")
    state = "ok" if age <= target_minutes else "breached"
    return component(state, value={"age_minutes": round(age, 2), "last_finished_at": last_finished.isoformat()},
                     target=target, measured_at=now)


def p95_component(summary: LatencySummary, target_minutes: float, now: datetime, detail: str) -> dict[str, Any]:
    target = {"p95_minutes": target_minutes, "window_hours": 24}
    if summary.measured == 0:
        return unmeasured(target, f"{detail}: nothing measured in the last 24 hours"
                                  + (f" ({summary.unmeasured} unmeasured)" if summary.unmeasured else ""))
    state = "ok" if summary.p95_minutes is not None and summary.p95_minutes <= target_minutes else "breached"
    return component(state, value=summary.as_dict(), target=target, measured_at=now, detail=detail)


def alert_components(work, now: datetime) -> dict[str, dict[str, Any]]:
    """Evaluator run age, cursor lag and 24-hour delivery from the work database.

    Ages are measured against the database's own clock, which also stamped
    the runs, so clock skew between the API host and the database cannot make
    an age negative (and so unmeasured)."""
    last, now, failed = work.execute(
        """select max(finished_at), now(),
                  count(*) filter (where finished_at is null and jsonb_array_length(errors) > 0
                                   and started_at >= now() - interval '24 hours')
           from alert_runs""").fetchone()
    position = work.execute(
        "select position from alert_cursors where name = 'discovered_seq'").fetchone()
    lag = work.execute(
        """select count(*), min(discovered_at) from discovered_filings where seq > %s""",
        ((position[0] if position and position[0] is not None else 0),)).fetchone()
    events = read_delivery_events(work, now - timedelta(hours=24), now + timedelta(seconds=1))
    work.rollback()
    created = summarize((e["accepted_at"], e["created_at"]) for e in events)
    shown = summarize((e["created_at"], e["shown_at"]) for e in events if e["shown_at"] is not None)
    oldest = minutes_between(lag[1], now) if lag[1] else 0.0
    evaluator_component = run_age_component(last, now, EVALUATOR_RUN_AGE_MINUTES, "alert evaluator")
    if isinstance(evaluator_component["value"], dict):
        evaluator_component["value"]["failed_runs_24h"] = int(failed or 0)
    if failed:
        evaluator_component["detail"] = (f"{int(failed)} run(s) in the last 24 hours ended on a lost database "
                                         "connection; the next run picks up their work")
    return {
        "alert_evaluator": evaluator_component,
        "alert_cursor_lag": component(
            "ok" if not lag[0] or (oldest or 0) <= EVALUATOR_RUN_AGE_MINUTES else "breached",
            value={"pending_filings": int(lag[0]), "oldest_pending_minutes": round(oldest or 0.0, 2)},
            target={"oldest_pending_minutes": EVALUATOR_RUN_AGE_MINUTES}, measured_at=now),
        "alert_creation": p95_component(created, ALERT_CREATION_P95_MINUTES, now, "SEC acceptance to alert created"),
        "alert_display": p95_component(shown, ALERT_DISPLAY_P95_MINUTES, now,
                                       "alert created to first shown (web inbox or desktop)"),
    }


def freshness_components(snapshot, now: datetime) -> dict[str, dict[str, Any]]:
    """Corpus freshness p50/p95 against the DECISIONS §4 targets, from fa.operations."""
    groups = {"freshness_8k": "8-K", "freshness_periodic": "10-Q/10-K"}
    if snapshot.database != "available" or snapshot.status == "unavailable":
        reason = "; ".join(snapshot.reasons) or "freshness is unavailable"
        return {name: component("unavailable", value="unmeasured", detail=reason) for name in groups}
    by_group = {form.form_group: form for form in snapshot.forms}
    result = {}
    for name, group in groups.items():
        form = by_group.get(group)
        target = {"p95_minutes": form.target_minutes if form else None, "window_days": snapshot.lookback_days}
        if form is None or form.measured == 0:
            result[name] = unmeasured(target, f"no measured {group} ingestion in the window"
                                      + (f" ({form.unmeasured} unmeasured)" if form and form.unmeasured else ""))
            continue
        state = "ok" if form.p95_minutes is not None and form.p95_minutes <= form.target_minutes else "breached"
        result[name] = component(state, value={"p50_minutes": form.p50_minutes, "p95_minutes": form.p95_minutes,
                                               "measured": form.measured, "unmeasured": form.unmeasured,
                                               "breached": form.breached},
                                 target=target, measured_at=now,
                                 detail="SEC acceptance to completed ingestion")
    return result


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
