"""fa-gateway's native sessions stay byte-compatible with api/session.py.

The Rust gateway verifies and mints the ``fa_session`` cookie itself
(docs/rust/PHASE2-SPEC.md, decision 2; rust/fa-gateway/src/session.rs). Two kinds
of evidence keep the two implementations from drifting apart:

* Golden vectors. ``tests/fixtures/gateway_session_vectors.json`` is generated here
  from ``api.session`` and Starlette with a fixed secret: ids to tokens, cookie
  values and ``Cookie`` headers to the id Python accepts (tampered and malformed
  ones to none), forwarded-proto headers to the ``Secure`` flag, and the exact
  ``Set-Cookie`` value. This module regenerates the vectors and fails when the
  committed file differs, so a Python-side change cannot pass silently;
  ``rust/fa-gateway/tests/session_vectors.rs`` asserts the gateway against the same
  file, so a Rust-side change cannot either. After an intended change, regenerate
  with ``FA_REGENERATE_GATEWAY_VECTORS=1 pytest tests/api/test_gateway_session_vectors.py``.
* Interop. When the gateway's debug binary exists, it is started with the same
  secret in front of a stub app, and ``api.session.parse_token`` must accept the
  cookie it mints; Python-minted cookies must pass through the gateway untouched.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from starlette.requests import Request
from starlette.responses import Response

from api import session

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "tests" / "fixtures" / "gateway_session_vectors.json"
GATEWAY_BIN = Path(os.environ.get("FA_GATEWAY_BIN", ROOT / "rust" / "target-gateway" / "debug" / "fa-gateway"))
# Non-ASCII on purpose: the key is the secret's UTF-8 bytes, not a hex decoding.
SECRET = "fa-gateway golden vectors · secret ü"
IDS = ["0" * 32, "f" * 32, "0123456789abcdef0123456789abcdef"] + [
    hashlib.sha256(f"vector-{index}".encode()).hexdigest()[:32] for index in range(5)]


@pytest.fixture
def fixed_secret(monkeypatch):
    monkeypatch.setattr(session, "_SECRET", SECRET.encode("utf-8"))


def _request(headers: list[tuple[str, str]]) -> Request:
    """A Starlette request on plain http with these (latin-1) headers."""
    return Request({
        "type": "http", "method": "GET", "scheme": "http", "path": "/", "raw_path": b"/",
        "query_string": b"", "server": ("testserver", 80), "client": ("127.0.0.1", 1),
        "headers": [(name.encode("latin-1"), value.encode("latin-1")) for name, value in headers]})


def _accepted(read) -> dict:
    """The id Python accepts, or the error Python raises (the app answers that with a 500)."""
    try:
        return {"id": read()}
    except TypeError:
        return {"id": None, "python_error": "TypeError"}


def build_vectors(monkeypatch) -> dict:
    monkeypatch.setattr(session, "_SECRET", SECRET.encode("utf-8"))
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    valid = session.session_token(IDS[2])
    sid, signature = valid.split(".")
    elsewhere = hmac.new(b"another secret", sid.encode(), hashlib.sha256).hexdigest()
    untruncated = hmac.new(SECRET.encode("utf-8"), sid.encode(), hashlib.sha256).hexdigest()
    flipped = signature[:-1] + ("1" if signature[-1] == "0" else "0")

    values = [
        ("valid", valid),
        ("tampered last character", f"{sid}.{flipped}"),
        ("uppercase id", f"{sid.upper()}.{session._signature(sid.upper())}"),
        ("uppercase signature", f"{sid}.{signature.upper()}"),
        ("signature one short", valid[:-1]),
        ("signature one long", valid + "0"),
        ("signature of another id", f"{sid}.{session._signature(IDS[0])}"),
        ("signed with another secret", f"{sid}.{elsewhere[:32]}"),
        ("untruncated hmac", f"{sid}.{untruncated}"),
        ("id one short", f"{sid[:-1]}.{session._signature(sid[:-1])}"),
        ("id one long", f"{sid}a.{session._signature(sid + 'a')}"),
        ("non-hex id", f"g{sid[1:]}.{session._signature('g' + sid[1:])}"),
        ("no dot", sid + signature),
        ("empty", ""),
        ("only a dot", "."),
        ("leading dot", "." + signature),
        ("a second dot", valid + ".x"),
        ("leading space", " " + valid),
        ("non-ascii signature", f"{sid}.{signature[:-1]}é"),
        ("non-ascii id", f"é{sid[1:]}.{signature}"),
    ]
    quoted = '"\\%03o%s"' % (ord(valid[0]), valid[1:])
    header_cases = [
        ("alone", [f"fa_session={valid}"]),
        ("among other cookies", [f"theme=dark; fa_session={valid}; lang=en"]),
        ("a later junk value wins", [f"fa_session={valid}; fa_session=junk"]),
        ("a later valid value wins", [f"fa_session=junk; fa_session={valid}"]),
        ("a later header wins", [f"fa_session={valid}", "fa_session=junk"]),
        ("a later valid header wins", ["fa_session=junk", f"fa_session={valid}"]),
        ("quoted with an octal escape", [f"fa_session={quoted}"]),
        ("quoted plainly", [f'fa_session="{valid}"']),
        ("spaces around name and value", [f"  fa_session = {valid}  "]),
        ("latin-1 no-break spaces", [f" fa_session= {valid} "]),
        ("trailing separator", [f"fa_session={valid};"]),
        ("name without a value", ["fa_session"]),
        ("upper-case name", [f"FA_SESSION={valid}"]),
        ("empty value", ["fa_session="]),
        ("similar name", [f"fa_session_old={valid}"]),
        ("no cookie header", []),
        ("non-ascii signature", [f"fa_session={sid}.{signature[:-1]}é"]),
    ]
    secure_cases = [
        ([], None), (["https"], None), (["http"], None), (["https, http"], None), ([" https ,x"], None),
        (["HTTPS"], None), (["http, https"], None), (["http", "https"], None), (["https", "http"], None),
        ([" https"], None), (["https "], None), ([""], None),
        ([], "1"), ([], "true"), ([], " 1"), ([], "0"), (["http"], "1"),
    ]

    secure = []
    for forwarded, setting in secure_cases:
        if setting is None:
            monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
        else:
            monkeypatch.setenv("SESSION_COOKIE_SECURE", setting)
        request = _request([("x-forwarded-proto", value) for value in forwarded])
        secure.append({"x_forwarded_proto": forwarded, "session_cookie_secure": setting,
                       "secure": session._secure_cookie(request)})
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)

    set_cookie = []
    for session_id in IDS[:2]:
        for forwarded in ([], ["https"]):
            request = _request([("x-forwarded-proto", value) for value in forwarded])
            request.state.session_id = session_id
            request.state.session_is_new = True
            response = Response()
            session.set_session_cookie(request, response)
            set_cookie.append({"id": session_id, "x_forwarded_proto": forwarded,
                               "set_cookie": response.headers["set-cookie"]})

    return {
        "about": "Generated by tests/api/test_gateway_session_vectors.py from api/session.py and Starlette; "
                 "asserted by that test and by rust/fa-gateway/tests/session_vectors.rs. Strings stand for "
                 "latin-1 bytes. python_error marks input Python raises on (a 500); the gateway rejects it.",
        "secret": SECRET,
        "cookie_name": session.SESSION_COOKIE,
        "max_age": session.SESSION_MAX_AGE,
        "tokens": [{"id": session_id, "token": session.session_token(session_id)} for session_id in IDS],
        "cookie_values": [{"case": case, "value": value, **_accepted(lambda value=value: session.parse_token(value))}
                          for case, value in values],
        "cookie_headers": [{"case": case, "headers": headers,
                            **_accepted(lambda headers=headers: session.parse_token(
                                _request([("cookie", header) for header in headers]).cookies.get(session.SESSION_COOKIE)))}
                           for case, headers in header_cases],
        "secure": secure,
        "set_cookie": set_cookie,
    }


def test_the_committed_vectors_are_what_api_session_produces(monkeypatch):
    built = build_vectors(monkeypatch)
    if os.environ.get("FA_REGENERATE_GATEWAY_VECTORS") == "1":
        VECTORS.write_text(json.dumps(built, indent=1) + "\n", encoding="utf-8")
    assert json.loads(VECTORS.read_text(encoding="utf-8")) == built


def test_the_vectors_cover_rejection_as_well_as_acceptance(monkeypatch):
    built = build_vectors(monkeypatch)
    outcomes = {vector["id"] is None for vector in built["cookie_values"]}
    assert outcomes == {True, False}


def test_python_rejects_a_non_ascii_signature_as_the_gateway_does(monkeypatch):
    # api.session.parse_token used to raise TypeError here (a 500); it now rejects
    # the value, so Python and the gateway agree on every vector without an error.
    built = build_vectors(monkeypatch)
    raised = [vector["case"] for group in ("cookie_values", "cookie_headers")
              for vector in built[group] if vector.get("python_error")]
    assert raised == []
    non_ascii = [vector for vector in built["cookie_values"] if vector["case"] == "non-ascii signature"]
    assert non_ascii and all(vector["id"] is None for vector in non_ascii)


# --------------------------------------------------------------------------------
# Interop with the gateway binary
# --------------------------------------------------------------------------------

class _StubApp(BaseHTTPRequestHandler):
    """Records the Cookie headers each request path reached the app with."""
    seen: dict[str, list[str]] = {}

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        type(self).seen[self.path] = self.headers.get_all("Cookie") or []
        body = b'{"ok":true}'
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        return


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def gateway(tmp_path_factory):
    if not GATEWAY_BIN.exists():
        pytest.skip(f"{GATEWAY_BIN} is not built (cd rust && CARGO_TARGET_DIR=target-gateway cargo build -p fa-gateway)")
    stub = ThreadingHTTPServer(("127.0.0.1", 0), _StubApp)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    port = _free_port()
    log_path = tmp_path_factory.mktemp("gateway") / "gateway.log"
    env = {"PATH": os.environ.get("PATH", ""), "SESSION_SECRET": SECRET,
           "GATEWAY_LISTEN": f"127.0.0.1:{port}", "GATEWAY_UPSTREAM": f"http://127.0.0.1:{stub.server_port}",
           "GATEWAY_DRAIN_SECONDS": "1"}
    with log_path.open("wb") as log:
        process = subprocess.Popen([str(GATEWAY_BIN)], env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while True:
        try:
            if httpx.get(f"{base}/api/health/live", timeout=1.0, trust_env=False).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        if process.poll() is not None or time.monotonic() > deadline:
            process.kill()
            stub.shutdown()
            pytest.fail(f"the gateway did not start: {log_path.read_text(errors='replace')}")
        time.sleep(0.05)
    yield base, _StubApp.seen, log_path
    process.terminate()
    process.wait(timeout=10)
    stub.shutdown()


def _get(base: str, path: str, **headers: str) -> httpx.Response:
    return httpx.get(f"{base}{path}", headers={name.replace("_", "-"): value for name, value in headers.items()},
                     timeout=5.0, trust_env=False)


def _minted(response: httpx.Response) -> tuple[str, str]:
    """The single Set-Cookie header and the token in it."""
    (header,) = response.headers.get_list("set-cookie")
    return header, header.split(";")[0].removeprefix(f"{session.SESSION_COOKIE}=")


def test_python_accepts_the_cookie_the_gateway_mints(gateway, fixed_secret):
    base, _seen, _log = gateway
    _header, token = _minted(_get(base, "/api/runtime?case=accept"))
    assert session.parse_token(token) == token.split(".")[0]


def test_the_minted_cookie_has_pythons_exact_attributes(gateway):
    base, _seen, _log = gateway
    header, token = _minted(_get(base, "/api/runtime?case=attributes"))
    assert header == f"fa_session={token}; HttpOnly; Max-Age=2592000; Path=/; SameSite=lax"


def test_forwarded_https_gets_a_secure_cookie(gateway):
    base, _seen, _log = gateway
    header, _token = _minted(_get(base, "/api/runtime?case=secure", x_forwarded_proto="https"))
    assert header.endswith("; SameSite=lax; Secure")


def test_the_app_receives_the_minted_token_so_it_never_mints_a_second(gateway, fixed_secret, demo_client):
    base, seen, _log = gateway
    _header, token = _minted(_get(base, "/api/runtime?case=inject"))
    assert seen["/api/runtime?case=inject"] == [f"fa_session={token}"]
    # The real session middleware, handed that header, keeps the session.
    assert "set-cookie" not in demo_client.get("/api/health/live", headers={"cookie": f"fa_session={token}"}).headers


def test_a_python_minted_cookie_passes_through_without_a_new_one(gateway, fixed_secret):
    base, seen, _log = gateway
    token = session.session_token(session.new_session_id())
    response = _get(base, "/api/runtime?case=python-minted", cookie=f"theme=dark; fa_session={token}")
    assert (response.headers.get_list("set-cookie"), seen["/api/runtime?case=python-minted"]) == (
        [], [f"theme=dark; fa_session={token}"])


def test_a_tampered_cookie_is_replaced_and_never_reaches_the_app(gateway, fixed_secret):
    base, seen, _log = gateway
    token = session.session_token(session.new_session_id())
    tampered = token[:-1] + ("1" if token[-1] == "0" else "0")
    _header, fresh = _minted(_get(base, "/api/runtime?case=tampered", cookie=f"fa_session={tampered}"))
    assert (session.parse_token(fresh) is not None, seen["/api/runtime?case=tampered"]) == (
        True, [f"fa_session={fresh}"])


def test_the_gateway_log_never_holds_a_token_or_the_secret(gateway):
    base, _seen, log_path = gateway
    _header, token = _minted(_get(base, "/api/runtime?case=log"))
    time.sleep(0.2)
    text = log_path.read_text(encoding="utf-8", errors="replace")
    assert (token.split(".")[1] in text, SECRET in text, "access" in text) == (False, False, True)
