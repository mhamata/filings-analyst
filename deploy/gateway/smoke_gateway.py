"""Black-box smoke checks for fa-gateway, against any base URL (standard library only).

Used by docs/rust/GATEWAY-DEPLOY-RUNBOOK.md before and after the switch, and runnable
against a local gateway. Without --allow-model-spend it sends nothing that can reach a
model: GETs, plus two POSTs to /api/answers that the app rejects before any work
(403 without the CSRF header, 422 for an empty body).

    python deploy/gateway/smoke_gateway.py --base-url URL [--via-machine ID]
        [--expect gateway|direct|any] [--save-cookie FILE | --check-cookie FILE]
        [--repeat N] [--sse-answer --allow-model-spend --question TEXT --ticker T]

--via-machine adds Fly's `fly-force-instance-id` header (external, verify), so one
public URL can reach a chosen gateway or app machine. The gateway marks every
response with `x-request-id`; the Python app never sets it, so --expect tells the
two paths apart. Cookie values are written only to the --save-cookie file (mode 0600)
and are never printed. Exits 1 when any required check fails.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import secrets
import ssl
import sys
import time
import urllib.parse
from dataclasses import dataclass, field

SESSION_COOKIE = "fa_session"
CSRF_HEADER = ("X-Requested-With", "filings-analyst")
# (path, statuses that pass). Data-dependent reads may be 404 for a company that is not loaded.
GET_MIX = [
    ("/api/health/live", {200}),
    ("/api/health/ready", {200}),
    ("/api/runtime", {200}),
    ("/api/symbols", {200, 304}),
    ("/api/filings/recent", {200}),
    ("/api/companies/AAPL/overview", {200, 404}),
    ("/api/calendar", {200}),
    ("/api/market/AAPL/quote", {200, 404, 503}),  # Yahoo, display only; its outages are the app's 503
    ("/", {200}),
]


@dataclass
class Reply:
    status: int
    headers: http.client.HTTPMessage
    body: bytes
    seconds: float

    def session_cookies(self) -> list[str]:
        return [value for value in self.headers.get_all("Set-Cookie") or [] if value.startswith(SESSION_COOKIE + "=")]


@dataclass
class Smoke:
    base_url: str
    via_machine: str | None
    expect: str
    cookie: str | None = None
    failures: list[str] = field(default_factory=list)
    timings: dict[str, list[float]] = field(default_factory=dict)

    def connection(self) -> http.client.HTTPConnection:
        parts = urllib.parse.urlsplit(self.base_url)
        if parts.scheme == "https":
            return http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=90, context=ssl.create_default_context())
        return http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=90)

    def headers(self, extra: dict[str, str] | None = None, cookie: str | None = None) -> dict[str, str]:
        headers = {"User-Agent": "fa-gateway-smoke/1", "Accept": "application/json"}
        if self.via_machine:
            headers["fly-force-instance-id"] = self.via_machine
        chosen = cookie if cookie is not None else self.cookie
        if chosen:
            headers["Cookie"] = f"{SESSION_COOKIE}={chosen}"
        headers.update(extra or {})
        return headers

    def request(self, method: str, path: str, body: bytes | None = None, extra: dict[str, str] | None = None,
                cookie: str | None = None) -> Reply:
        connection = self.connection()
        started = time.perf_counter()
        connection.request(method, path, body=body, headers=self.headers(extra, cookie))
        response = connection.getresponse()
        payload = response.read()
        connection.close()
        return Reply(response.status, response.headers, payload, time.perf_counter() - started)

    def check(self, condition: bool, message: str, required: bool = True) -> None:
        label = "ok  " if condition else ("FAIL" if required else "warn")
        print(f"{label}  {message}")
        if required and not condition:
            self.failures.append(message)

    def check_path_marker(self, path: str, reply: Reply) -> None:
        marked = reply.headers.get("x-request-id") is not None
        if self.expect == "gateway":
            self.check(marked, f"{path}: x-request-id present (served through the gateway)")
        elif self.expect == "direct":
            self.check(not marked, f"{path}: no x-request-id (served by the app directly)")

    def get_mix(self, repeat: int) -> None:
        for round_number in range(repeat):
            for path, passing in GET_MIX:
                reply = self.request("GET", path)
                self.timings.setdefault(path, []).append(reply.seconds)
                if round_number:
                    continue
                required = path != "/api/market/AAPL/quote"
                kind = reply.headers.get("Content-Type", "")
                self.check(reply.status in passing, f"GET {path}: {reply.status} {kind} in {reply.seconds * 1000:.0f} ms", required)
                self.check_path_marker(path, reply)

    def mint_and_save(self, path: str) -> None:
        reply = self.request("GET", "/api/runtime", cookie="")
        minted = reply.session_cookies()
        self.check(len(minted) == 1, f"a request without a cookie gets exactly one {SESSION_COOKIE} Set-Cookie")
        if not minted:
            return
        attributes = {part.strip().split("=", 1)[0].lower() for part in minted[0].split(";")[1:]}
        self.check({"httponly", "path", "max-age", "samesite"} <= attributes,
                   f"cookie attributes include HttpOnly, Path, Max-Age, SameSite: {sorted(attributes)}")
        self.check("secure" in attributes, "cookie is Secure (SESSION_COOKIE_SECURE=1)", required=False)
        value = minted[0].split(";", 1)[0].split("=", 1)[1]
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            handle.write(value)
        print(f"      saved the minted cookie to {path} (value not shown)")

    def check_saved_cookie(self, path: str) -> None:
        with open(path) as handle:
            saved = handle.read().strip()
        self.cookie = saved
        for probe in ("/api/runtime", "/api/symbols", "/"):
            reply = self.request("GET", probe)
            self.check(not reply.session_cookies(), f"GET {probe} with the saved cookie: accepted, no new {SESSION_COOKIE}")
        tampered = saved[:-1] + ("0" if saved[-1] != "0" else "1")
        reply = self.request("GET", "/api/runtime", cookie=tampered)
        self.check(len(reply.session_cookies()) == 1, f"control: a tampered cookie is replaced with a new {SESSION_COOKIE}")

    def answers_rejections(self) -> None:
        empty = b"{}"
        json_type = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        reply = self.request("POST", "/api/answers", body=empty, extra=json_type)
        code = _error_code(reply.body)
        self.check(reply.status == 403 and code == "csrf", f"POST /api/answers without CSRF: {reply.status} code={code} (no work done)")
        reply = self.request("POST", "/api/answers", body=empty, extra={**json_type, CSRF_HEADER[0]: CSRF_HEADER[1]})
        kind = reply.headers.get("Content-Type", "")
        self.check(reply.status == 422 and kind.startswith("application/json"),
                   f"POST /api/answers with an empty body: {reply.status} {kind} (rejected before the pipeline)")

    def sse_answer(self, question: str, ticker: str) -> None:
        body = json.dumps({"question": question, "conversation_id": "smoke-" + secrets.token_hex(8),
                           "context_ticker": ticker, "enrich": False}).encode()
        headers = self.headers({"Content-Type": "application/json", "Accept": "text/event-stream", CSRF_HEADER[0]: CSRF_HEADER[1]})
        connection = self.connection()
        started = time.perf_counter()
        connection.request("POST", "/api/answers", body=body, headers=headers)
        response = connection.getresponse()
        headers_at = time.perf_counter() - started
        self.check(response.status == 200 and response.headers.get("Content-Type", "").startswith("text/event-stream"),
                   f"POST /api/answers: {response.status} {response.headers.get('Content-Type')} headers in {headers_at * 1000:.0f} ms")
        events: list[tuple[str, float]] = []
        name = None
        while True:
            line = response.readline()
            if not line:
                break
            text = line.decode("utf-8").rstrip("\n")
            if text.startswith("event: "):
                name = text[len("event: "):]
            elif text == "" and name:
                events.append((name, time.perf_counter() - started))
                name = None
        connection.close()
        names = [event for event, _ in events]
        terminal = [event for event in names if event in ("done", "error")]
        gaps = [later - earlier for (_, earlier), (_, later) in zip(events, events[1:])]
        print(f"      events: {' '.join(names)}")
        print(f"      first status {events[0][1] * 1000:.0f} ms, last frame {events[-1][1]:.1f} s, largest gap {max(gaps, default=0):.1f} s" if events else "      no events")
        self.check(bool(names) and names[0] == "status", "the first frame is `status`")
        self.check(len(terminal) == 1 and names[-1] == terminal[0], "exactly one terminal frame, and it is the last")
        if "answer" in names and "done" in names:
            self.check(names.index("answer") < names.index("done"), "`answer` arrives before `done`")

    def report_timings(self) -> None:
        if not any(len(samples) > 1 for samples in self.timings.values()):
            return
        print("\nlatency per path (ms): n, p50, p95, max")
        everything: list[float] = []
        for path, samples in self.timings.items():
            everything.extend(samples)
            print(f"      {path:32} {len(samples):3}  {_percentile(samples, 50):7.1f}  {_percentile(samples, 95):7.1f}  {max(samples) * 1000:7.1f}")
        print(f"      {'all GETs':32} {len(everything):3}  {_percentile(everything, 50):7.1f}  {_percentile(everything, 95):7.1f}  {max(everything) * 1000:7.1f}")


def _error_code(body: bytes) -> str | None:
    try:
        return json.loads(body)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None


def _percentile(samples: list[float], percent: float) -> float:
    """Nearest-rank percentile, in milliseconds."""
    ordered = sorted(samples)
    rank = max(1, -(-len(ordered) * percent // 100))
    return ordered[int(rank) - 1] * 1000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--via-machine", help="Fly machine id, sent as fly-force-instance-id")
    parser.add_argument("--expect", choices=("gateway", "direct", "any"), default="any")
    cookie = parser.add_mutually_exclusive_group()
    cookie.add_argument("--save-cookie", metavar="FILE", help="mint a session and save its cookie (0600)")
    cookie.add_argument("--check-cookie", metavar="FILE", help="prove a saved cookie is still accepted")
    parser.add_argument("--repeat", type=int, default=1, help="rounds of the GET mix, for p50/p95")
    parser.add_argument("--sse-answer", action="store_true", help="ask one real question (spends model budget)")
    parser.add_argument("--allow-model-spend", action="store_true")
    parser.add_argument("--question", default="What was Apple's revenue in its latest fiscal year?")
    parser.add_argument("--ticker", default="AAPL")
    args = parser.parse_args()
    if args.sse_answer and not args.allow_model_spend:
        parser.error("--sse-answer spends model budget; add --allow-model-spend once that spend is approved")

    smoke = Smoke(args.base_url.rstrip("/"), args.via_machine, args.expect)
    print(f"base {smoke.base_url}  via {args.via_machine or '-'}  expect {args.expect}")
    if args.save_cookie:
        smoke.mint_and_save(args.save_cookie)
    if args.check_cookie:
        smoke.check_saved_cookie(args.check_cookie)
    smoke.get_mix(max(1, args.repeat))
    smoke.answers_rejections()
    if args.sse_answer:
        smoke.sse_answer(args.question, args.ticker)
    smoke.report_timings()
    print(f"\n{len(smoke.failures)} failure(s)" if smoke.failures else "\nall required checks passed")
    return 1 if smoke.failures else 0


if __name__ == "__main__":
    sys.exit(main())
