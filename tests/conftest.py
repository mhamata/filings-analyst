"""Process-wide read caches are reset around every test in every folder.

The session also reports the FA_CORE calculation-core counters
(fa/core_backend.py). In shadow mode any Python/Rust mismatch, and in rust or
shadow mode any Rust panic, fails the run after listing each function.
The FA_INGEST ingest-stage counters (fa/ingest_backend.py) are reported and
fail the run the same way.
"""
from __future__ import annotations

import os

import pytest

from api.services import documents, financials
from fa import core_backend, ingest_backend


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Research-account limits (per address and process-wide) are module state; each test starts clean."""
    from api.routes import work

    work.reset_limits()
    yield
    work.reset_limits()


@pytest.fixture(autouse=True)
def _fresh_read_caches():
    financials.clear_caches()
    documents.clear_caches()
    yield
    financials.clear_caches()
    documents.clear_caches()


def _core_backend_failures() -> dict[str, dict[str, int]]:
    failures = {"mismatches": core_backend.mismatch_counts(), "rust_failures": core_backend.rust_failure_counts()}
    failures |= {f"ingest_{kind}": ingest_backend.counts(kind) for kind in ("mismatches", "rust_failures")}
    return {kind: counts for kind, counts in failures.items() if counts}


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session, exitstatus):
    if _core_backend_failures() and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    _ingest_terminal_summary(terminalreporter)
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


def _ingest_terminal_summary(terminalreporter) -> None:
    terminalreporter.section("FA_INGEST ingest stages")
    terminalreporter.write_line(f"requested FA_INGEST={os.environ.get(ingest_backend.ENV_VAR)!r}, "
                                f"FA_INGEST_STAGES={os.environ.get(ingest_backend.STAGES_VAR)!r}, "
                                f"native module importable: {ingest_backend._native() is not None}")
    for stage, kinds in ingest_backend.summary().items():
        terminalreporter.write_line(f"{stage}: " + ", ".join(f"{kind}={value}" for kind, value in kinds.items()))
    failures = {kind: ingest_backend.counts(kind) for kind in ("mismatches", "rust_failures")}
    if any(failures.values()):
        for kind, per_stage in failures.items():
            if per_stage:
                terminalreporter.write_line(f"FAILED: ingest {kind}: {per_stage}", red=True, bold=True)
    else:
        terminalreporter.write_line("ingest shadow mismatches: 0; rust failures: 0", green=True)
