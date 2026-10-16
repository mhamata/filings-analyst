"""Shared rules for public market-data windows: data mode, recorded samples,
Eastern dates and the one-line provenance states.

Demo mode (the e2e suite, offline previews) never reads a publisher: it
serves the samples recorded on SAMPLE_DATE from ``api/markets_samples`` and
labels them as such.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

from api import runtime
from api.markets_schemas import Provenance, SeriesPoint, SourceRef

SAMPLES = Path(__file__).resolve().parents[1] / "markets_samples"
SAMPLE_DATE = date(2026, 10, 16)
EASTERN = ZoneInfo("America/New_York")


def is_demo() -> bool:
    return runtime.runtime_status().effective_mode is runtime.AppMode.DEMO


def sample(relative: str) -> bytes | None:
    """A recorded publisher answer, or None when the sample set lacks it."""
    path = (SAMPLES / relative).resolve()
    if SAMPLES not in path.parents or not path.is_file():
        return None
    return path.read_bytes()


def eastern_today(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(EASTERN).date()


def today() -> date:
    """The Eastern date the windows compare against; demo mode freezes it at
    the sample date so recorded data keeps its 1W/1M/1Y references."""
    return SAMPLE_DATE if is_demo() else eastern_today()


def provenance(sources: Iterable[SourceRef], *, label: str, units: str, as_of: date | None,
               retrieved_at: datetime | None, stale: bool = False, error: str | None = None,
               withdrawn_as_of: date | None = None, quiet_after_days: int | None = None,
               today: date | None = None) -> Provenance:
    """The single provenance block, with its one-line state.

    * demo: recorded sample, never current;
    * withdrawn (no usable data): ``<label> unavailable · last good <date>``;
    * stale (last good served while the publisher fails): amber line;
    * fresh but the publisher has not moved for ``quiet_after_days``: degraded.
    """
    sources = list(sources)
    if is_demo():
        return Provenance(sources=sources, as_of=as_of, retrieved_at=retrieved_at, units=units,
                          availability=runtime.Availability.HEALTHY, is_synthetic=True,
                          message=f"DEMO · recorded {SAMPLE_DATE.isoformat()} sample, not current data")
    if as_of is None:
        last = f" · last good {withdrawn_as_of.isoformat()}" if withdrawn_as_of else ""
        return Provenance(sources=sources, as_of=None, retrieved_at=retrieved_at, units=units,
                          availability=runtime.Availability.UNAVAILABLE, last_good=withdrawn_as_of,
                          is_synthetic=False, message=f"{label} unavailable{last}")
    if stale:
        return Provenance(sources=sources, as_of=as_of, retrieved_at=retrieved_at, units=units,
                          availability=runtime.Availability.DEGRADED, stale=True, last_good=as_of,
                          is_synthetic=False, message=f"Stale · {label} unavailable · last good {as_of.isoformat()}")
    quiet = quiet_after_days is not None and ((today or eastern_today()) - as_of).days > quiet_after_days
    return Provenance(sources=sources, as_of=as_of, retrieved_at=retrieved_at, units=units,
                      availability=runtime.Availability.DEGRADED if quiet else runtime.Availability.HEALTHY,
                      is_synthetic=False,
                      message=f"No new {label} data since {as_of.isoformat()}" if quiet else (error or ""))


def months_back(moment: date, months: int) -> date:
    """The same day ``months`` earlier, clamped to the month's last day."""
    month = moment.month - months
    year = moment.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    for day in range(moment.day, 0, -1):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError("unreachable")


_RANGE_MONTHS = {"1M": 1, "3M": 3, "1Y": 12, "5Y": 60}


def range_start(range_key: str, today: date, first: date = date.min) -> date:
    """First date a chart range shows; MAX is everything from ``first``."""
    return first if range_key == "MAX" else months_back(today, _RANGE_MONTHS[range_key])


def weekly(points: list[SeriesPoint]) -> list[SeriesPoint]:
    """The last observation of each ISO week, so long daily ranges stay light."""
    kept: dict[tuple[int, int], SeriesPoint] = {}
    for point in points:
        kept[point.date.isocalendar()[:2]] = point
    return list(kept.values())
