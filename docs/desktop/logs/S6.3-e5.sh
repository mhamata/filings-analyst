#!/bin/bash
# E5 on this Mac. Every server started here is stopped here.
set -u
SP="$1"; REPO="$2"
APP="$SP/Applications/Filings Analyst.app"
BIN="$APP/Contents/MacOS/filings-analyst-desktop"
LOG="$SP/e5.log"; : > "$LOG"
export FA_DESKTOP_DATA_DIR="$SP/data" FA_DESKTOP_SELFTEST_LOG="$LOG"
rm -rf "$SP/data"
step() { echo "=== $* ($(date -u +%H:%M:%SZ))" | tee -a "$LOG"; }
run() { # name, env..., runs the installed binary with a timeout; records the exit code
  local name="$1"; shift
  env "$@" timeout 120 "$BIN" >> "$SP/e5-$name.stderr" 2>&1; local code=$?
  echo "EXIT $name $code" | tee -a "$LOG"
}
mkfeed() { # signature-file -> latest.json
  python3 - "$SP/feed/latest.json" "$1" <<'EOF'
import json, sys
path, sig = sys.argv[1:]
json.dump({"version": "0.1.1", "notes": "E5 test feed", "pub_date": "2026-10-15T12:00:00Z",
           "platforms": {"darwin-aarch64": {"signature": open(sig).read().strip(),
                                             "url": "http://127.0.0.1:8599/Filings%20Analyst.app.tar.gz"}}},
          open(path, "w"), indent=1)
EOF
}

step "version of the installed app"
run version0 FA_DESKTOP_SELFTEST=version

step "start the demo API on :8551"
(cd "$REPO" && APP_MODE=demo WEB_ENRICH=0 ALLOW_PUBLIC_INGEST=0 WATCHER_ENABLED=0 ../../../.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8551 > "$SP/e5-api.log" 2>&1) & API=$!
for i in $(seq 1 60); do curl -sf http://127.0.0.1:8551/api/health/live >/dev/null && break; sleep 0.5; done

step "load self-test, online, 0.1.0 (populates the cache)"
run load-online FA_DESKTOP_SELFTEST=load FA_DESKTOP_UPSTREAM=http://127.0.0.1:8551 FA_DESKTOP_SELFTEST_WAIT_MS=8000

step "serve the update feed on :8599"
python3 -m http.server 8599 --bind 127.0.0.1 --directory "$SP/feed" > "$SP/e5-feed.log" 2>&1 & FEED=$!
sleep 1

step "tampered signature: the 0.1.0 tarball's signature on the 0.1.1 tarball"
mkfeed "$SP/release-0.1.0/Filings Analyst.app.tar.gz.sig"
shasum -a 256 "$BIN" | tee -a "$LOG"
run update-tampered FA_DESKTOP_SELFTEST=update
shasum -a 256 "$BIN" | tee -a "$LOG"
run version-after-tampered FA_DESKTOP_SELFTEST=version

step "valid signature: update 0.1.0 -> 0.1.1"
mkfeed "$SP/feed/Filings Analyst.app.tar.gz.sig"
run update-valid FA_DESKTOP_SELFTEST=update
shasum -a 256 "$BIN" | tee -a "$LOG"
/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "$APP/Contents/Info.plist" | sed 's/^/Info.plist version: /' | tee -a "$LOG"
step "relaunch after the update"
run version-relaunch FA_DESKTOP_SELFTEST=version
run load-after-update FA_DESKTOP_SELFTEST=load FA_DESKTOP_UPSTREAM=http://127.0.0.1:8551 FA_DESKTOP_SELFTEST_WAIT_MS=3000

kill $FEED; wait $FEED 2>/dev/null

step "stop the demo API; offline relaunch"
kill $API 2>/dev/null; kill $(lsof -ti tcp:8551 -sTCP:LISTEN) 2>/dev/null; wait $API 2>/dev/null
sleep 1
curl -s -o /dev/null -w "API probe after stop: %{http_code}\n" http://127.0.0.1:8551/api/health/live | tee -a "$LOG"
run load-offline FA_DESKTOP_SELFTEST=load FA_DESKTOP_UPSTREAM=http://127.0.0.1:8551 FA_DESKTOP_SELFTEST_WAIT_MS=4000
step "done"
