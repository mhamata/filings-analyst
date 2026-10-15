"""Phase 11 profiling collector and upstream shim (docs/desktop/PHASE-11-PROFILE.md).

The desktop app embeds its web build, so the harness cannot be injected into the
app's own index.html. Instead this process is the app's upstream
(``FA_DESKTOP_UPSTREAM``): the proxy forwards every ``/api`` request here, and

* ``GET /api/__perf/page?engine=..&round=..`` returns a small page that loads the
  harness, renames itself to ``/terminal`` and then loads the app's own
  index.html (whatever the proxy serves for ``/terminal``), so all three engines
  run the same embedded build from the same origin;
* ``GET /api/__perf/harness.js`` serves ``scripts/perf/harness.js``;
* ``GET /api/__perf/blank`` is an idle page for the app while browsers use its proxy;
* ``POST /api/__perf/results`` appends one JSON result line to ``--out``;
* ``GET /api/__perf/status?engine=..&round=..`` says whether that result arrived;
* every other ``/api`` request is forwarded unchanged to ``--api``.

Standard library only. Loopback only. Usage:
    python scripts/perf/collector.py --port 8572 --api http://127.0.0.1:8571 --out results.jsonl
"""

from __future__ import annotations

import argparse
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
}

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Filings Analyst</title>
<script src="/api/__perf/harness.js"></script>
<script>
// Load the app's own index.html (the build the proxy serves) after the harness.
(async () => {
  const html = await (await fetch("/terminal", { cache: "no-store" })).text();
  const doc = new DOMParser().parseFromString(html, "text/html");
  for (const attr of doc.documentElement.attributes) {
    document.documentElement.setAttribute(attr.name, attr.value);
  }
  for (const node of doc.head.querySelectorAll("meta[name], link, style")) {
    document.head.appendChild(document.importNode(node, true));
  }
  document.body.innerHTML = doc.body.innerHTML;
  for (const old of doc.querySelectorAll("script")) {
    const script = document.createElement("script");
    if (old.type) script.type = old.type;
    if (old.crossOrigin !== null) script.crossOrigin = old.crossOrigin;
    if (old.getAttribute("src")) script.src = old.getAttribute("src");
    else script.textContent = old.textContent;
    document.head.appendChild(script);
  }
  window.__PERF_APP_ASSETS = [...doc.querySelectorAll("script[src], link[href]")]
    .map((n) => n.getAttribute("src") || n.getAttribute("href"));
})();
</script></head><body></body></html>
"""

BLANK = "<!doctype html><html><head><meta charset=utf-8><title>idle</title></head><body>idle</body></html>"


class State:
    def __init__(self, out: Path, api: str):
        self.out = out
        self.api = urlsplit(api)
        self.lock = threading.Lock()
        self.seen: dict[tuple[str, str, str], bool] = {}


def make_handler(state: State):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quiet: the runner logs what matters
            return

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _perf(self, method: str) -> bool:
            parts = urlsplit(self.path)
            if not parts.path.startswith("/api/__perf/"):
                return False
            name = parts.path.removeprefix("/api/__perf/")
            query = {k: v[0] for k, v in parse_qs(parts.query).items()}
            if method == "GET" and name == "page":
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif method == "GET" and name == "blank":
                self._send(200, BLANK.encode(), "text/html; charset=utf-8")
            elif method == "GET" and name == "harness.js":
                self._send(200, (HERE / "harness.js").read_bytes(), "text/javascript; charset=utf-8")
            elif method == "GET" and name == "status":
                key = (query.get("engine", ""), query.get("round", ""), query.get("attempt", "1"))
                body = {"done": key in state.seen, "valid": state.seen.get(key, False)}
                self._send(200, json.dumps(body).encode(), "application/json")
            elif method == "POST" and name == "results":
                length = int(self.headers.get("Content-Length", "0"))
                record = json.loads(self.rfile.read(length))
                with state.lock:
                    with state.out.open("a") as handle:
                        handle.write(json.dumps(record, separators=(",", ":")) + "\n")
                    key = (str(record.get("engine")), str(record.get("round")), str(record.get("attempt", 1)))
                    state.seen[key] = bool(record.get("valid"))
                self._send(204, b"", "text/plain")
            else:
                self._send(404, b'{"detail":"unknown perf route"}', "application/json")
            return True

        def _forward(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
            conn = http.client.HTTPConnection(state.api.hostname, state.api.port, timeout=120)
            try:
                conn.request(method, self.path, body=body, headers=headers)
                response = conn.getresponse()
                self.send_response(response.status)
                for key, value in response.getheaders():
                    if key.lower() not in HOP_BY_HOP:
                        self.send_header(key, value)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while chunk := response.read1(65536):
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except (ConnectionError, OSError) as error:
                self._send(502, json.dumps({"detail": str(error)}).encode(), "application/json")
            finally:
                conn.close()

        def _handle(self, method: str) -> None:
            if not self._perf(method):
                self._forward(method)

        def do_GET(self):  # noqa: N802
            self._handle("GET")

        def do_POST(self):  # noqa: N802
            self._handle("POST")

        def do_PUT(self):  # noqa: N802
            self._handle("PUT")

        def do_PATCH(self):  # noqa: N802
            self._handle("PATCH")

        def do_DELETE(self):  # noqa: N802
            self._handle("DELETE")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8572)
    parser.add_argument("--api", default="http://127.0.0.1:8571")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(State(args.out, args.api)))
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
