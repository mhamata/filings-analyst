"""Live, read-only progress display for the S&P 500 ingestion batch."""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fa.config import settings
from fa.sp500 import resolve_current_members


def snapshot(positions: dict[int, int]) -> dict:
    with psycopg.connect(settings.database_url) as connection:
        counts = connection.execute(
            """select
                 count(*) filter (where status = 'ingested'),
                 count(*) filter (where status = 'processing'),
                 count(*) filter (where status = 'pending'),
                 count(*) filter (where status = 'failed'),
                 count(*) filter (where status = 'skipped'),
                 count(*),
                 (select count(*) from companies),
                 (select count(*) from chunks),
                 (select count(*) from facts)
               from filings"""
        ).fetchone()
        active = connection.execute(
            """select c.cik, c.ticker, c.name
               from filings f join companies c using (cik)
               where f.status = 'processing'
               order by f.last_attempt_at desc nulls last
               limit 1"""
        ).fetchone()
        latest = connection.execute(
            """select c.cik, c.ticker, c.name
               from filings f join companies c using (cik)
               where f.status = 'ingested'
               order by f.ingested_at desc nulls last
               limit 1"""
        ).fetchone()
    company = active or latest
    position = positions.get(int(company[0])) if company else None
    return {
        "position": position,
        "ticker": company[1] if company else None,
        "company": company[2] if company else None,
        "ingested": counts[0],
        "processing": counts[1],
        "pending": counts[2],
        "failed": counts[3],
        "skipped": counts[4],
        "registered": counts[5],
        "companies": counts[6],
        "chunks": counts[7],
        "facts": counts[8],
    }


def render(status: dict) -> str:
    position = status["position"] or "?"
    lines = [
        "S&P 500 SEC ingestion — live progress",
        f"Updated: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}",
        "",
        f"Current company: {position}/500 — {status['ticker']} — {status['company']}",
        f"Companies in corpus: {status['companies']:,}",
        f"Filings: {status['ingested']:,} ingested | {status['processing']:,} processing | "
        f"{status['pending']:,} pending | {status['failed']:,} failed | {status['skipped']:,} skipped",
        f"Registered filings: {status['registered']:,}",
        f"Indexed chunks: {status['chunks']:,}",
        f"Structured facts: {status['facts']:,}",
        "",
        "This screen refreshes when a new company begins. Press Ctrl-C to close it; ingestion continues.",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Watch S&P 500 ingestion progress")
    parser.add_argument("--poll-interval", type=float, default=1.0)
    args = parser.parse_args()
    if args.poll_interval < 0.25:
        parser.error("--poll-interval must be at least 0.25 seconds")

    members = resolve_current_members()
    positions = {
        int(member.cik): index
        for index, member in enumerate(members, start=1)
        if member.cik is not None
    }
    displayed_company: tuple[int | None, str | None] | None = None
    while True:
        status = snapshot(positions)
        current_company = (status["position"], status["ticker"])
        if current_company != displayed_company:
            print("\033[2J\033[H" + render(status), flush=True)
            displayed_company = current_company
        time.sleep(args.poll_interval)


if __name__ == "__main__":
    main()
