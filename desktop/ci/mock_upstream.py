"""A stdlib stand-in for the API in desktop CI (docs/desktop/PHASE-6-SPEC.md, E6/E7).

Windows CI has no demo API (its locked requirements are Linux wheels), so the
desktop self-tests run against this: `/api/runtime` answers like a demo
deployment, the phase 8 alert inbox returns one event and records the `shown`
report, and every other path is 404. Each request is appended to the log file
as one JSON line.

    python mock_upstream.py <port> <request-log.jsonl>
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1])
LOG = sys.argv[2]

RUNTIME = {
    "mode": "demo", "requested_mode": "demo", "availability": "ready", "label": "Demo data",
    "detail": "Desktop CI mock upstream (synthetic).", "is_synthetic": True, "live_ready": False,
    "require_user_key": False, "question_limit": 0, "can_ingest": False,
    "ingest_unavailable_reason": "CI mock", "ingestion_policy": "disabled", "web_enrich_default": False,
    "watcher_enabled": False, "filing_scope_supported": True,
}
INBOX = {"events": [{
    "event_id": "ci-e7-1", "rule_id": "ci", "kind": "8k_items", "ticker": "AAPL",
    "title": "AAPL filed an 8-K (CI self-test)", "body": "Mock alert from the desktop CI notifier self-test.",
}]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _record(self, body=""):
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "method": self.command, "path": self.path,
                "x-requested-with": self.headers.get("X-Requested-With"),
                "has-cookie": bool(self.headers.get("Cookie")), "body": body,
            }) + "\n")

    def _json(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._record()
        path = self.path.split("?", 1)[0]
        if path == "/api/runtime":
            self._json(200, RUNTIME)
        elif path == "/api/health/live":
            self._json(200, {"status": "ok"})
        elif path == "/api/alerts/inbox":
            self._json(200, INBOX)
        else:
            self._json(404, {"detail": "Not Found"})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        self._record(body)
        if self.path.startswith("/api/alerts/events/") and self.path.endswith("/shown"):
            self.send_response(204)
            self.end_headers()
        else:
            self._json(404, {"detail": "Not Found"})


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
