"""Apply the checked-in immutable migration ledger.

Without flags, the corpus migrations (top-level ``sql/*.sql``) run on
``DATABASE_URL``. ``--work`` applies the work migrations (``sql/work/*.sql``:
research records and alerts) to ``WORK_DATABASE_URL``, falling back to
``DATABASE_URL``; the corpus health check never requires them.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fa.db import apply_schema


def _apply_work() -> list[str]:
    import psycopg

    from fa.config import settings
    from fa.user_work.schema import apply_work_schema

    conninfo = settings.work_database_url or settings.database_url
    if not conninfo:
        raise SystemExit("WORK_DATABASE_URL or DATABASE_URL is required")
    with psycopg.connect(conninfo) as connection:
        return apply_work_schema(connection)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", action="store_true", help="apply only the work-store migrations to WORK_DATABASE_URL")
    arguments = parser.parse_args(argv)
    applied = _apply_work() if arguments.work else apply_schema()
    if applied:
        print("Applied migrations: " + ", ".join(applied))
    else:
        print("Database schema is current")


if __name__ == "__main__":
    main()
