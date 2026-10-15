#!/usr/bin/env python3
"""Run the black-box API contract tests in process, against uvicorn, and through
the gateway, and compare pass counts.

The tests are the ones listed in tests/api/contract_base_url.txt; the switch that
points them at a server lives in tests/api/conftest.py.

Modes:
  inprocess  the listed tests with TestClient, as today (FA_API_CONTRACT_ONLY=1)
  direct     against uvicorn, APP_MODE=demo, on 127.0.0.1:8530
  gateway    through fa-gateway on 127.0.0.1:8540 in front of that uvicorn
  all        the three above in turn; exits 1 unless the pass counts match

Every mode runs with PYTHON_DOTENV_DISABLED=1 (the main checkout's .env is never
read), without OPENAI_API_KEY, DATABASE_URL or ALLOW_PUBLIC_INGEST, and with
HTTP(S)_PROXY pointed at a closed local port, so nothing can reach a database,
OpenAI or the internet.

Usage:
  python scripts/run_api_contract.py all --log-dir docs/rust/logs
  python scripts/run_api_contract.py gateway --gateway-bin rust/target-gateway/release/fa-gateway
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_LIST = ROOT / "tests/api/contract_base_url.txt"
UPSTREAM_PORT = 8530
GATEWAY_PORT = 8540
DEFAULT_GATEWAY_BIN = ROOT / "rust/target-gateway/release/fa-gateway"
SUMMARY = re.compile(r"^(?:=+ )?(\d+ (?:passed|failed|error|deselected).*?) in [0-9.]+s", re.MULTILINE)


def isolated_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in ("OPENAI_API_KEY", "DATABASE_URL", "ALLOW_PUBLIC_INGEST", "SESSION_SECRET",
                 "FA_API_BASE_URL", "FA_API_CONTRACT_ONLY"):
        env.pop(name, None)
    env.update({
        "PYTHON_DOTENV_DISABLED": "1",
        "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
        "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
    })
    return env


def port_is_free(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def wait_live(url: str, seconds: float = 90.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{url}/api/health/live", timeout=2.0, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"{url} did not become live in {seconds:.0f}s")


class Process:
    """A background server whose output is kept for the log."""

    def __init__(self, name: str, command: list[str], env: dict[str, str]) -> None:
        self.name = name
        self.output = tempfile.NamedTemporaryFile(prefix=f"{name}-", suffix=".log", delete=False)
        self.process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=self.output, stderr=subprocess.STDOUT)

    def stop(self) -> str:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.output.close()
        text = Path(self.output.name).read_text(errors="replace")
        Path(self.output.name).unlink(missing_ok=True)
        return text


def start_uvicorn() -> Process:
    if not port_is_free(UPSTREAM_PORT):
        raise RuntimeError(f"port {UPSTREAM_PORT} is busy")
    env = isolated_env() | {"APP_MODE": "demo"}
    server = Process("uvicorn", [sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1",
                                 "--port", str(UPSTREAM_PORT)], env)
    wait_live(f"http://127.0.0.1:{UPSTREAM_PORT}")
    return server


def start_gateway(binary: Path) -> Process:
    if not binary.exists():
        raise RuntimeError(f"{binary} is missing; build it with cargo build --release -p fa-gateway")
    if not port_is_free(GATEWAY_PORT):
        raise RuntimeError(f"port {GATEWAY_PORT} is busy")
    env = isolated_env() | {"GATEWAY_LISTEN": f"127.0.0.1:{GATEWAY_PORT}",
                            "GATEWAY_UPSTREAM": f"http://127.0.0.1:{UPSTREAM_PORT}",
                            "GATEWAY_DRAIN_SECONDS": "5"}
    gateway = Process("gateway", [str(binary)], env)
    wait_live(f"http://127.0.0.1:{GATEWAY_PORT}")
    return gateway


def contract_files() -> list[str]:
    files: list[str] = []
    for line in CONTRACT_LIST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            path = line.split("::")[0]
            if path not in files:
                files.append(path)
    return files


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def run_mode(mode: str, gateway_bin: Path, log_path: Path | None) -> str:
    env = isolated_env()
    servers: list[Process] = []
    base_url = None
    try:
        if mode == "inprocess":
            env["FA_API_CONTRACT_ONLY"] = "1"
        else:
            servers.append(start_uvicorn())
            base_url = f"http://127.0.0.1:{UPSTREAM_PORT}"
            if mode == "gateway":
                servers.append(start_gateway(gateway_bin))
                base_url = f"http://127.0.0.1:{GATEWAY_PORT}"
            env["FA_API_BASE_URL"] = base_url
        command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rfE", *contract_files()]
        started = dt.datetime.now(dt.timezone.utc)
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
        pytest_output = result.stdout + result.stderr
    finally:
        server_logs = [(server.name, server.stop()) for server in reversed(servers)]
    match = None
    for match in SUMMARY.finditer(pytest_output):
        pass
    summary = match.group(1) if match else "no pytest summary"
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            f"# API contract run: {mode}",
            f"# started (UTC): {started.isoformat(timespec='seconds')}",
            f"# commit: {git_head()}",
            f"# base URL: {base_url or 'in process (TestClient)'}",
            f"# command: {' '.join(command)}",
            "# environment: PYTHON_DOTENV_DISABLED=1, no OPENAI_API_KEY/DATABASE_URL, proxies -> 127.0.0.1:9",
            f"# summary: {summary}",
            "",
            pytest_output,
        ]
        for name, text in server_logs:
            lines += [f"# ---- {name} output ----", text]
        log_path.write_text("\n".join(lines), encoding="utf-8")
    return summary


def passed(summary: str) -> int:
    found = re.search(r"(\d+) passed", summary)
    return int(found.group(1)) if found else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["inprocess", "direct", "gateway", "all"])
    parser.add_argument("--gateway-bin", type=Path, default=DEFAULT_GATEWAY_BIN)
    parser.add_argument("--log-dir", type=Path, default=None,
                        help="write g1-contract-<mode>.log files here")
    args = parser.parse_args()
    modes = ["inprocess", "direct", "gateway"] if args.mode == "all" else [args.mode]
    results = {}
    for mode in modes:
        log = args.log_dir / f"g1-contract-{mode}.log" if args.log_dir else None
        results[mode] = run_mode(mode, args.gateway_bin, log)
        print(f"{mode:10s} {results[mode]}", flush=True)
    counts = {mode: passed(summary) for mode, summary in results.items()}
    clean = all("failed" not in summary and "error" not in summary for summary in results.values())
    if len(modes) > 1 and (len(set(counts.values())) != 1 or not clean):
        print(f"MISMATCH: {counts}", file=sys.stderr)
        return 1
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
