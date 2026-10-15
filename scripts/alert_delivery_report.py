"""Alert delivery latency: SEC accepted -> discovered -> created -> shown.

    python scripts/alert_delivery_report.py --from 2026-10-15T13:30Z --to 2026-10-15T20:00Z [--json]

It reads ``alert_events`` and ``discovered_filings`` from ``WORK_DATABASE_URL``
(default ``DATABASE_URL``), only reading. It reports p50, p95 and max minutes by
form group (8-K, 10-Q, 10-K, other, all) for each stage, with measured and
unmeasured counts. Missing, timezone-free or negative durations are
unmeasured, never zero. ``accepted_to_discovered`` counts each filing once;
the other stages count events. Targets: docs/monitoring/SLO.md.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import psycopg  # noqa: E402

from fa.alerts import slo  # noqa: E402

STAGE_ORDER = ("accepted_to_discovered", "discovered_to_created", "accepted_to_created", "created_to_shown",
               "accepted_to_shown")


def _time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def build(work_url: str, start: datetime, end: datetime) -> dict:
    with psycopg.connect(work_url) as work:
        work.read_only = True
        events = slo.read_delivery_events(work, start, end)
    return {"window": [start.isoformat(), end.isoformat()],
            "targets": {"accepted_to_created_p95_minutes": slo.ALERT_CREATION_P95_MINUTES,
                        "created_to_shown_p95_minutes": slo.ALERT_DISPLAY_P95_MINUTES},
            "groups": slo.delivery_summary(events)}


def _cell(value) -> str:
    return "-" if value is None else f"{value:.2f}"


def render(report: dict) -> str:
    lines = [f"Alert delivery, {report['window'][0]} to {report['window'][1]}", ""]
    for group, data in report["groups"].items():
        lines.append(f"{group}: {data['events']} events on {data['filings']} filings; "
                     f"not shown {data['not_shown']}; shown by channel {data['shown_by_channel'] or {}}")
        lines.append(f"  {'stage':<24} {'measured':>8} {'unmeas.':>8} {'p50 min':>9} {'p95 min':>9} {'max min':>9}")
        for stage in STAGE_ORDER:
            s = data["stages"][stage]
            lines.append(f"  {stage:<24} {s['measured']:>8} {s['unmeasured']:>8} {_cell(s['p50_minutes']):>9} "
                         f"{_cell(s['p95_minutes']):>9} {_cell(s['max_minutes']):>9}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="start", type=_time, required=True)
    parser.add_argument("--to", dest="end", type=_time, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    url = os.environ.get("WORK_DATABASE_URL", "").strip() or os.environ.get("DATABASE_URL", "").strip()
    if not url:
        parser.error("WORK_DATABASE_URL or DATABASE_URL is not set")
    report = build(url, args.start, args.end)
    print(json.dumps(report, indent=2, default=str) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
