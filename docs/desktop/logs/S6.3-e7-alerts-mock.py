"""Mock phase 8 alert inbox for the E7 notify self-test (records shown reports)."""
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG = sys.argv[2]
EVENTS = {"events": [{"event_id": "e7-selftest-1", "rule_id": "r1", "kind": "8k_items", "ticker": "AAPL",
                      "title": "AAPL filed an 8-K (E7 self-test)", "body": "Item 2.02 Results of Operations. Mock alert from the E7 self-test."}]}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def _record(self, body=""):
        with open(LOG, "a") as f:
            f.write(json.dumps({"method": self.command, "path": self.path, "x-requested-with": self.headers.get("X-Requested-With"),
                                "cookie": self.headers.get("Cookie"), "body": body}) + "\n")
    def do_GET(self):
        self._record()
        if self.path.startswith("/api/alerts/inbox"):
            data = json.dumps(EVENTS).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        self._record(body)
        self.send_response(204); self.end_headers()

HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
