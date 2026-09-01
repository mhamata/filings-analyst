#!/bin/bash
# One scheduled watcher pass: discover new SEC filings, drain pending and
# skipped work, extract tier-2 press-release facts, and reconcile them
# against XBRL. Intended to run from launchd or cron every few hours.
#
# Reads configuration from the repository .env. Scheduled ingestion needs
# OPENAI_API_KEY there (embeddings and tier-2 extraction are paid work); the
# pass skips with a log line, rather than failing jobs, until it is added.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a
[ -f .env ] && source .env
set +a
if [ -z "${OPENAI_API_KEY:-}" ]; then
  echo "$(date -u +%FT%TZ) watcher skipped: add OPENAI_API_KEY to .env to enable scheduled ingestion"
  exit 0
fi
echo "$(date -u +%FT%TZ) watcher pass starting"
WATCHER_ENABLED=1 exec .venv/bin/python -m fa.watcher --once --max-jobs 100
