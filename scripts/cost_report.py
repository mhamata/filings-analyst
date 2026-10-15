"""Cost per research account per day (PHASE-8-SPEC D8.7).

    python scripts/cost_report.py --from 2026-10-01 --to 2026-10-15 [--json]

It reads ``session_usage`` from ``DATABASE_URL``, and the owner links, alert
runs and saved records from ``WORK_DATABASE_URL``, which defaults to
``DATABASE_URL``. It only reads. Production numbers need gate G9.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import psycopg  # noqa: E402

from fa.alerts import cost  # noqa: E402


def build(corpus_url: str, work_url: str, start: date, end: date) -> dict:
    with psycopg.connect(corpus_url) as corpus:
        corpus.read_only = True
        usage = cost.read_usage(corpus, start, end)
    with psycopg.connect(work_url) as work:
        work.read_only = True
        links = cost.read_links(work, start, end)
        runs = cost.read_runs(work, start, end)
        records = cost.read_records(work, start, end)
    report = cost.cost_report(usage, links, runs, records or [])
    report["window"] = [start.isoformat(), end.isoformat()]
    report["notes"] = [] if records is not None else ["work_records is absent: stored characters are not reported"]
    return report


def render(report: dict) -> str:
    lines = [f"Cost per research account, {report['window'][0]} to {report['window'][1]}", "",
             f"{'day':<10}  {'owner':<36}  {'questions':>9}  {'tokens':>10}  {'cost USD':>11}  "
             f"{'SEC req':>8}  {'eval ms':>8}  {'chars':>9}"]
    for row in report["rows"]:
        answers, work = row["answers"], row["alert_work"]
        lines.append(f"{row['day']:<10}  {row['owner']:<36}  {answers['questions']:>9}  {answers['tokens']:>10}  "
                     f"{answers['cost_usd']:>11}  {work['sec_requests']:>8}  {work['evaluation_ms']:>8}  "
                     f"{row['stored_chars_created']:>9}")
    totals = report["totals"]
    lines += ["", f"Totals: {totals['answers']['questions']} questions, {totals['answers']['tokens']} tokens, "
                  f"USD {totals['answers']['cost_usd']}; {totals['alert_work']['sec_requests']} SEC requests, "
                  f"{totals['alert_work']['evaluation_ms']} ms evaluation; "
                  f"{totals['stored_chars_created']} stored characters."]
    lines += report.get("notes", [])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    parser.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.end < args.start:
        parser.error("--to must not be before --from")
    corpus_url = os.environ.get("DATABASE_URL", "").strip()
    work_url = os.environ.get("WORK_DATABASE_URL", "").strip() or corpus_url
    if not corpus_url:
        parser.error("DATABASE_URL is not set")
    report = build(corpus_url, work_url, args.start, args.end)
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
