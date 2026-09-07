#!/bin/sh
set -eu

PYTHON_BIN="${PYTHON_BIN:-python3}"

"$PYTHON_BIN" -c 'import sys; assert (3, 12) <= sys.version_info[:2] < (3, 15), "Filings Analyst requires Python 3.12, 3.13, or 3.14"'

if [ ! -d .venv ]; then
  "$PYTHON_BIN" -m venv .venv
fi

.venv/bin/python -m pip install --require-hashes --requirement requirements-dev.lock

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from safe local defaults. Add a real SEC_USER_AGENT before live SEC access."
fi

docker compose up -d db
.venv/bin/python scripts/wait_for_db.py
.venv/bin/python scripts/migrate.py

echo "Bootstrap complete. Run 'make run' for demo mode or configure .env for live mode."
