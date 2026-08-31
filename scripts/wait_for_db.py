"""Wait for a configured Postgres server without logging its credentials."""
from __future__ import annotations

import os
import time

import psycopg
from dotenv import load_dotenv


def main() -> None:
    load_dotenv()
    database_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL or TEST_DATABASE_URL is required")

    deadline = time.monotonic() + 60
    last_error = "Postgres is unavailable"
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(database_url, connect_timeout=3) as connection:
                connection.execute("select 1")
            print("Postgres is ready")
            return
        except psycopg.Error as error:
            last_error = type(error).__name__
            time.sleep(1)
    raise SystemExit(f"Postgres did not become ready within 60 seconds ({last_error})")


if __name__ == "__main__":
    main()
