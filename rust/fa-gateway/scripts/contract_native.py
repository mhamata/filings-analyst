#!/usr/bin/env python3
"""G2 contract run: scripts/run_api_contract.py's gateway mode with native sessions and the edge cache on.

The runner removes SESSION_SECRET from every process it starts, so in G1 Python owned
sessions. This wrapper gives uvicorn, the gateway and the pytest process one shared
secret (the gateway then verifies and mints ``fa_session``), and APP_MODE=demo to all
of them (the gateway's cache stays off under APP_MODE=auto). Edge limits stay at their
default, ``log``. Everything else is the runner's own isolation: no .env, no key, no
database URL, proxies pointed at a closed port.

    python rust/fa-gateway/scripts/contract_native.py \
        --gateway-bin rust/target-gateway/debug/fa-gateway \
        --log docs/rust/logs/g2-contract-gateway.log
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

import run_api_contract as runner  # noqa: E402

SECRET = "g2-contract-session-secret"
_isolated_env = runner.isolated_env


def isolated_env() -> dict[str, str]:
    env = _isolated_env()
    env.update({"SESSION_SECRET": SECRET, "APP_MODE": "demo", "GATEWAY_SESSIONS": "native",
                "GATEWAY_CACHE": "on", "GATEWAY_LIMITS": "log"})
    return env


runner.isolated_env = isolated_env


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gateway-bin", type=Path, default=ROOT / "rust/target-gateway/debug/fa-gateway")
    parser.add_argument("--log", type=Path, default=None)
    args = parser.parse_args()
    summary = runner.run_mode("gateway", args.gateway_bin, args.log)
    print(f"gateway (native sessions, cache on) {summary}", flush=True)
    clean = "failed" not in summary and "error" not in summary
    return 0 if clean and runner.passed(summary) > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
