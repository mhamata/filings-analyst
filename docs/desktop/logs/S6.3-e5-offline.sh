#!/bin/bash
# E5 offline relaunch, rerun after the first run left the API up (its kill hit the subshell).
set -u
SP="$1"
BIN="$SP/Applications/Filings Analyst.app/Contents/MacOS/filings-analyst-desktop"
LOG="$SP/e5-offline.log"; : > "$LOG"
export FA_DESKTOP_DATA_DIR="$SP/data" FA_DESKTOP_SELFTEST_LOG="$LOG"
echo "=== listeners on :8551: $(lsof -ti tcp:8551 -sTCP:LISTEN | wc -l | tr -d ' ')" | tee -a "$LOG"
curl -s -o /dev/null -w "API probe: %{http_code}\n" --max-time 3 http://127.0.0.1:8551/api/health/live | tee -a "$LOG"
echo "=== cache entries before: $(sqlite3 "$SP/data/cache/http-cache-v1.sqlite" 'select count(*) from entries')" | tee -a "$LOG"
sqlite3 "$SP/data/cache/http-cache-v1.sqlite" "select key, status, fetched_at, length(body) from entries order by key" | tee -a "$LOG"
FA_DESKTOP_SELFTEST=load FA_DESKTOP_UPSTREAM=http://127.0.0.1:8551 FA_DESKTOP_SELFTEST_WAIT_MS=4000 timeout 120 "$BIN" > "$SP/e5-load-offline2.stderr" 2>&1
echo "EXIT load-offline $?" | tee -a "$LOG"
FA_DESKTOP_SELFTEST=version timeout 60 "$BIN" >> "$SP/e5-load-offline2.stderr" 2>&1
echo "EXIT version $?" | tee -a "$LOG"
