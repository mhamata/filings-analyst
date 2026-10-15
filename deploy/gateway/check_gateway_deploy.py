"""Static checks for the fa-gateway deploy proposal in deploy/gateway/.

Run from anywhere with Python 3.11 or newer (tomllib); nothing here talks to Fly
or Docker:

    python deploy/gateway/check_gateway_deploy.py

It parses the three fly configs with tomllib, prints every way the proposal
differs from production's fly.toml, and exits 1 when any of these stops holding:

* the root Dockerfile, fly.toml and .dockerignore are unchanged from git HEAD;
* deploy/gateway/Dockerfile holds the root Dockerfile verbatim (apart from the
  `AS runtime` stage name) and adds only the Rust stage and the binary layer;
* Dockerfile.dockerignore starts with the root .dockerignore, unchanged;
* the proposal changes only the settings the runbook names;
* the shutdown windows nest: uvicorn 95 s <= gateway drain < kill_timeout.
"""

from __future__ import annotations

import hashlib
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "deploy" / "gateway"
UVICORN_GRACEFUL_SECONDS = 95.0
GATEWAY_BINARY = "/usr/local/bin/fa-gateway"
BEGIN_MARKER = "# ---- BEGIN production Dockerfile (verbatim except `AS runtime`) -------------\n"
END_MARKER = "# ---- END production Dockerfile"

# Every difference the runbook accounts for. Anything else fails the check.
EXPECTED_CHANGED = {"processes.app", "http_service.processes"}
EXPECTED_CHANGED_FINAL_ONLY = {"http_service.checks[0].interval", "http_service.checks[0].grace_period"}
EXPECTED_ADDED_PREFIXES = ("processes.gateway", "env.GATEWAY_", "checks.app_live.", "vm[2].")

failures: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("ok    " if condition else "FAIL  ") + message)
    if not condition:
        failures.append(message)


def flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    """Turn nested tables and arrays of tables into {"dotted.path[0].key": leaf}."""
    if isinstance(value, dict):
        flat: dict[str, Any] = {}
        for key, child in value.items():
            flat.update(flatten(child, f"{prefix}.{key}" if prefix else key))
        return flat
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        flat = {}
        for index, child in enumerate(value):
            flat.update(flatten(child, f"{prefix}[{index}]"))
        return flat
    return {prefix: value}


def diff(before: dict[str, Any], after: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    flat_before, flat_after = flatten(before), flatten(after)
    added = sorted(set(flat_after) - set(flat_before))
    removed = sorted(set(flat_before) - set(flat_after))
    changed = sorted(key for key in set(flat_before) & set(flat_after) if flat_before[key] != flat_after[key])
    return added, removed, changed


def option_value(command: str, option: str) -> str | None:
    """The value of `--option value` or `--option=value` in a process command."""
    words = shlex.split(command)
    for index, word in enumerate(words):
        if word == option and index + 1 < len(words):
            return words[index + 1]
        if word.startswith(option + "="):
            return word.split("=", 1)[1]
    return None


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_production_files_untouched() -> None:
    print("\n== Production files")
    for name in ("Dockerfile", "fly.toml", ".dockerignore"):
        print(f"      {name} sha256 {sha256(ROOT / name)}")
    result = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--quiet", "HEAD", "--", "Dockerfile", "fly.toml", ".dockerignore"],
        check=False,
    )
    check(result.returncode == 0, "Dockerfile, fly.toml and .dockerignore are byte-identical to git HEAD")


def check_dockerfile(production_dockerfile: str) -> None:
    print("\n== deploy/gateway/Dockerfile")
    text = (HERE / "Dockerfile").read_text()
    check(text.count(BEGIN_MARKER) == 1 and text.count(END_MARKER) == 1, "BEGIN and END markers appear once each")
    head, rest = text.split(BEGIN_MARKER, 1)
    block, tail = rest.split(END_MARKER, 1)
    restored = block.replace(" AS runtime\n", "\n", 1)
    check(restored == production_dockerfile, "the block between the markers is the root Dockerfile, verbatim except `AS runtime`")

    head_instructions = [line for line in head.splitlines() if line.strip() and not line.startswith("#")]
    check(head_instructions == ["ARG APP_BASE=runtime"], "before the block: only `ARG APP_BASE=runtime`")

    tail_instructions = [line for line in tail.splitlines()[1:] if line.strip() and not line.lstrip().startswith("#")]
    from_lines = [line for line in tail_instructions if line.startswith("FROM ")]
    check(len(from_lines) == 2, "after the block: exactly two stages (gateway-build, final)")
    builder_from = from_lines[0] if from_lines else ""
    check(re.fullmatch(r"FROM rust:1\.99(\.\d+)?-slim-bookworm(@sha256:[0-9a-f]{64})? AS gateway-build", builder_from) is not None,
          f"builder is a pinned rust 1.99 bookworm image: {builder_from!r}")
    check("bookworm" in production_dockerfile.split("FROM python:", 1)[1].split("\n", 1)[0],
          "Python base is also bookworm, so the binary's glibc matches")
    check(any("cargo build --release --locked -p fa-gateway" in line for line in tail_instructions),
          "cargo build uses --release --locked -p fa-gateway")

    final_index = next((i for i, line in enumerate(tail_instructions) if line == "FROM ${APP_BASE} AS final"), None)
    check(final_index is not None, "final stage is `FROM ${APP_BASE} AS final`")
    final_stage = tail_instructions[final_index + 1:] if final_index is not None else []
    expected_copy = f"COPY --from=gateway-build /out/fa-gateway {GATEWAY_BINARY}"
    check(final_stage == [expected_copy], f"final stage adds exactly one layer: {expected_copy}")


def check_dockerignore() -> None:
    print("\n== deploy/gateway/Dockerfile.dockerignore")
    root_ignore = (ROOT / ".dockerignore").read_text()
    gateway_ignore = (HERE / "Dockerfile.dockerignore").read_text()
    check(gateway_ignore.startswith(root_ignore), "starts with the root .dockerignore, unchanged")
    added = {line.strip() for line in gateway_ignore[len(root_ignore):].splitlines()}
    check({"rust/target/", "rust/target-*/"} <= added, "excludes rust/target/ and rust/target-*/")


def check_workspace() -> None:
    print("\n== Rust workspace (copied whole by the builder stage)")
    workspace = tomllib.loads((ROOT / "rust" / "Cargo.toml").read_text())
    members = workspace["workspace"]["members"]
    check("fa-gateway" in members, f"fa-gateway is a workspace member: {members}")
    check(all((ROOT / "rust" / member / "Cargo.toml").is_file() for member in members), "every member manifest exists")
    check(workspace["workspace"]["package"]["edition"] == "2021", "workspace edition is 2021")


def print_diff(label: str, added: list[str], removed: list[str], changed: list[str],
               production: dict[str, Any], proposal: dict[str, Any]) -> None:
    flat_production, flat_proposal = flatten(production), flatten(proposal)
    print(f"\n== {label}: differences from production fly.toml")
    for key in changed:
        print(f"      changed  {key}: {flat_production[key]!r} -> {flat_proposal[key]!r}")
    for key in added:
        print(f"      added    {key} = {flat_proposal[key]!r}")
    for key in removed:
        print(f"      removed  {key} (was {flat_production[key]!r})")


def check_fly_config(label: str, production: dict[str, Any], proposal: dict[str, Any], final: bool) -> None:
    added, removed, changed = diff(production, proposal)
    print_diff(label, added, removed, changed, production, proposal)
    allowed_changes = EXPECTED_CHANGED | (EXPECTED_CHANGED_FINAL_ONLY if final else set())
    check(not removed, f"{label}: no production setting is removed")
    check(set(changed) <= allowed_changes, f"{label}: only the named settings change: {sorted(set(changed) - allowed_changes) or 'none extra'}")
    allowed_prefixes = EXPECTED_ADDED_PREFIXES if final else tuple(p for p in EXPECTED_ADDED_PREFIXES if p != "checks.app_live.")
    unexpected = [key for key in added if not key.startswith(allowed_prefixes)]
    check(not unexpected, f"{label}: only gateway settings are added: {unexpected or 'none extra'}")

    processes = proposal["processes"]
    expected_app = production["processes"]["app"].replace("--host 0.0.0.0", "--host=")
    check(processes["app"] == expected_app, f"{label}: app command differs only by `--host=` (dual-stack)")
    check(processes["gateway"] == GATEWAY_BINARY, f"{label}: gateway runs {GATEWAY_BINARY}")
    expected_targets = ["gateway"] if final else ["app", "gateway"]
    check(proposal["http_service"]["processes"] == expected_targets, f"{label}: http_service serves {expected_targets}")
    check(proposal["deploy"]["strategy"] == "rolling", f"{label}: [deploy] stays rolling (app-wide)")

    env = proposal["env"]
    drain = float(env["GATEWAY_DRAIN_SECONDS"])
    kill = float(proposal["kill_timeout"])
    check(UVICORN_GRACEFUL_SECONDS <= drain < kill,
          f"{label}: uvicorn {UVICORN_GRACEFUL_SECONDS:g} s <= gateway drain {drain:g} s < kill_timeout {kill:g} s")
    listen_host, listen_port = env["GATEWAY_LISTEN"].rsplit(":", 1)
    check(int(listen_port) == proposal["http_service"]["internal_port"], f"{label}: gateway listens on internal_port")
    if env.get("GATEWAY_TRUST_FLY_HEADERS") == "1":
        check(listen_host == "0.0.0.0", f"{label}: Fly headers are trusted only on an IPv4-only listener (not on 6PN)")
    upstream_port = env["GATEWAY_UPSTREAM"].rsplit(":", 1)[1]
    check(upstream_port == option_value(processes["app"], "--port"), f"{label}: GATEWAY_UPSTREAM port matches the app's --port")
    check(any(vm.get("processes") == ["gateway"] for vm in proposal["vm"]), f"{label}: a [[vm]] entry sizes the gateway")
    if final:
        app_check = proposal.get("checks", {}).get("app_live", {})
        check(app_check.get("processes") == ["app"] and app_check.get("path") == "/api/health/live",
              f"{label}: the app group keeps a liveness check outside [http_service]")


def main() -> int:
    production_dockerfile = (ROOT / "Dockerfile").read_text()
    production = tomllib.loads((ROOT / "fly.toml").read_text())
    final = tomllib.loads((HERE / "fly.toml").read_text())
    transition = tomllib.loads((HERE / "fly.transition.toml").read_text())
    print("ok    tomllib parsed fly.toml, deploy/gateway/fly.toml and deploy/gateway/fly.transition.toml")

    check_production_files_untouched()
    check_dockerfile(production_dockerfile)
    check_dockerignore()
    check_workspace()
    check_fly_config("deploy/gateway/fly.toml", production, final, final=True)
    check_fly_config("deploy/gateway/fly.transition.toml", production, transition, final=False)

    print(f"\n{len(failures)} failure(s)" if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
