"""Process-wide read caches are reset around every test in every folder.

The session also reports the FA_CORE calculation-core counters
(fa/core_backend.py). In shadow mode any Python/Rust mismatch, and in rust or
shadow mode any Rust panic, fails the run after listing each function.
"""
from __future__ import annotations

import os

import pytest

from api.services import documents, financials
from fa import core_backend


@pytest.fixture(autouse=True)
def _fresh_read_caches():
    financials.clear_caches()
    documents.clear_caches()
    yield
    financials.clear_caches()
    documents.clear_caches()


def _core_backend_failures() -> dict[str, dict[str, int]]:
    failures = {"mismatches": core_backend.mismatch_counts(), "rust_failures": core_backend.rust_failure_counts()}
    return {kind: counts for kind, counts in failures.items() if counts}


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session, exitstatus):
    if _core_backend_failures() and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    mode = core_backend.active_mode()
    terminalreporter.section("FA_CORE calculation core")
    terminalreporter.write_line(f"requested FA_CORE={os.environ.get(core_backend.ENV_VAR)!r}; active mode: {mode}")
    if mode == "python":
        return
    counts = core_backend.counts()
    if core_backend.UNBOUND:
        terminalreporter.write_line(f"not bound in Rust yet (Python serves them): {sorted(core_backend.UNBOUND)}")
    for function in sorted(counts["calls"]):
        terminalreporter.write_line(
            f"{function}: " + ", ".join(f"{kind}={counts[kind].get(function, 0)}" for kind in core_backend.Counters.KINDS))
    totals = {kind: sum(values.values()) for kind, values in counts.items()}
    terminalreporter.write_line("total: " + ", ".join(f"{kind}={totals[kind]}" for kind in core_backend.Counters.KINDS))
    failures = _core_backend_failures()
    if failures:
        for kind, per_function in failures.items():
            listing = ", ".join(f"{function}={count}" for function, count in per_function.items())
            terminalreporter.write_line(f"FAILED: {kind}: {listing}", red=True, bold=True)
    else:
        terminalreporter.write_line("shadow mismatches: 0; rust failures: 0", green=True)
