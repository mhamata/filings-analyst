#!/usr/bin/env python3
"""Shadow-compare the Rust calculation core with Python over the whole local corpus.

Phase 1 exit evidence 3 (docs/rust/PHASE1-SPEC.md, "Exit evidence"). For every
company in the local corpus copy this runs the app's own calculation path with
``FA_CORE=shadow``, so each dispatched function runs in Rust and in Python and
any difference is counted:

1. **Statement building.** The golden capture's loader
   (``scripts/capture_calc_golden.py`` ``corpus_tables``: ``statements.fetch_rows``
   + ``fiscal_identity.load_identities`` + ``statements.build_from_rows`` with the
   app's ``Horizon(8, 5)`` + ``number_cells``). No new SQL is written here. This
   reaches the dispatched ``fiscal_year_end_month``, ``nominal_year_month``,
   ``fiscal_label``, ``pick_canonical`` and ``derive_q4``.
2. **The Financials view.** ``api/services/financials._statement_snapshot``
   (deepcopy, ``number_cells``, ``analytics.analyze(built)`` with review off, the
   evidence graph) and ``_with_trailing_statements`` (which reaches
   ``financial_values.trailing_year_start``). Only the database read
   (``_live_tables``) and the runtime probe are replaced, by the tables from step 1.
3. **The answer path's review analysis.** ``analytics.analyze(tables, review=True)``,
   as ``fa/graph.py`` calls it in review mode.
4. **The verifier.** ``analytics.recompute(fact, values)`` for every derived fact
   of the review-on result, with ``values`` built as ``fa/graph.py`` builds them
   (every F and D id mapped to ``float(value)``).

In shadow mode Rust runs first and Python's result is returned. Each difference
logs ``fa_core_shadow_mismatch`` and is counted per function. Dispatched calls
nested inside the Python ``analyze`` (``parse_label``, ``trailing_window``,
``recompute`` ...) are compared as well.

The database is read only through ``capture_calc_golden.corpus_connection``
(local host only, ``default_transaction_read_only=on``, URL never printed).

Usage (from the repository root)::

    FA_CORE=shadow python scripts/shadow_corpus.py [--limit N] [--tickers AAPL,MSFT] [--json PATH]

Exit status 1 when any shadow mismatch or Rust failure was counted, 2 when the
process is not in shadow mode.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import logging
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from types import SimpleNamespace

# FA_CORE is read once, when fa.core_backend is first imported.
os.environ.setdefault("FA_CORE", "shadow")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import runtime  # noqa: E402
from api.services import financials  # noqa: E402
from fa import analytics, core_backend, facts  # noqa: E402
from scripts import capture_calc_golden as golden  # noqa: E402

KINDS = core_backend.Counters.KINDS


class _CompanyTag(logging.Filter):
    """Stamp every log record with the company being processed."""

    current = "-"

    def filter(self, record: logging.LogRecord) -> bool:
        record.company = _CompanyTag.current
        return True


def _configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_CompanyTag())
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s [%(company)s] %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.WARNING)


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _native_identity() -> dict:
    native = core_backend.native_module()
    if native is None:
        return {"module": None}
    package = Path(native.__file__).parent
    library = next(iter(sorted(package.glob("fa_core_native*.so"))), None)
    if library is None:
        return {"module": str(package)}
    digest = hashlib.sha256(library.read_bytes()).hexdigest()[:16]
    built = datetime.fromtimestamp(library.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
    return {"module": str(library), "sha256_16": digest, "built_utc": built}


# ------------------------------------------------------------ app path --

class _AppPath:
    """The Financials view's calculation path with the database read replaced."""

    def __init__(self) -> None:
        self.company: dict | None = None
        self.tables: dict | None = None
        financials._live_tables = self._live_tables  # the only replaced reads
        live = SimpleNamespace(effective_mode=runtime.AppMode.LIVE, live_ready=True)
        runtime.runtime_status = lambda: live

    def _live_tables(self, ticker: str, *, include_disclosures: bool = True):
        assert self.company is not None and self.tables is not None
        return dict(self.company), self.tables, []

    def snapshot(self, company: dict, tables: dict):
        self.company, self.tables = company, tables
        try:
            data = financials._statement_snapshot(company["ticker"], include_disclosures=False)
            return data, financials._with_trailing_statements(data)
        finally:
            self.company = self.tables = None


def _verifier_values(tables: dict, derived: list[dict]) -> dict[str, float]:
    """Every evidence id -> float(value), as fa/graph.py builds the verifier's map."""
    values: dict[str, float] = {}
    for table in tables.values():
        for line in table.get("lines", []):
            for cell in line["cells"].values():
                if cell and cell.get("evidence_id"):
                    try:
                        values[str(cell["evidence_id"]).upper()] = float(cell.get("value"))
                    except (TypeError, ValueError):
                        continue
    for fact in derived:
        if fact.get("evidence_id"):
            try:
                values[str(fact["evidence_id"]).upper()] = float(fact.get("value"))
            except (TypeError, ValueError):
                continue
    return values


def _delta(before: dict[str, dict[str, int]], after: dict[str, dict[str, int]]) -> dict[str, int]:
    return {kind: sum(after[kind].values()) - sum(before[kind].values()) for kind in KINDS}


def run_company(conn, app: _AppPath, cik: int, ticker: str) -> dict:
    record: dict = {"ticker": ticker, "cik": cik, "status": "ok"}
    before = core_backend.counts()
    started = time.perf_counter()
    try:
        recorded, tables = golden.corpus_tables(conn, ticker)
        found = facts.lookup_company(conn, ticker)
        record.update(resolved_cik=recorded["cik"], rows=recorded["row_count"],
                      identities=recorded["identity_count"],
                      max_filed=recorded["max_filed"].isoformat() if recorded["max_filed"] else None)
        built_at = time.perf_counter()
        company = {"ticker": ticker, "company": found[1], "cik": recorded["cik"], "statement_coverage": None}
        data, trailing = app.snapshot(company, tables)
        record.update(derived_review_off=len(data.calculations), ttm_view_calculations=len(trailing.ttm_calculations))
        viewed_at = time.perf_counter()
        review = analytics.analyze(copy.deepcopy(tables), review=True)
        record["derived_review_on"] = len(review.derived)
        values = _verifier_values(tables, review.derived)
        recomputed = sum(1 for fact in review.derived if analytics.recompute(fact, values) is not None)
        record.update(recompute_calls=len(review.derived), recompute_values=recomputed)
        finished = time.perf_counter()
        record["seconds"] = {"build": round(built_at - started, 3), "view": round(viewed_at - built_at, 3),
                             "review_and_verify": round(finished - viewed_at, 3)}
        if recorded["cik"] != cik:
            record["note"] = f"ticker resolves to cik {recorded['cik']}, companies row has {cik}"
    except Exception as error:  # a company the app path cannot serve is reported, not hidden
        record["status"] = "error"
        record["error"] = f"{type(error).__name__}: {error}"
        record["traceback"] = traceback.format_exc(limit=6)
    record["counters"] = _delta(before, core_backend.counts())
    record["wall_seconds"] = round(time.perf_counter() - started, 3)
    return record


def _company_line(record: dict) -> str:
    counters = record["counters"]
    if record["status"] != "ok":
        return f"{record['ticker']:<6} ERROR {record['error']}"
    return (f"{record['ticker']:<6} cik={record['cik']:<8} rows={record['rows']:<5} "
            f"derived={record['derived_review_off']}/{record['derived_review_on']} "
            f"recompute={record['recompute_calls']} calls={counters['calls']} compared={counters['compared']} "
            f"mismatches={counters['mismatches']} fallbacks={counters['fallbacks']} "
            f"rust_failures={counters['rust_failures']} {record['wall_seconds']:.2f}s")


def _function_table(totals: dict[str, dict[str, int]]) -> list[str]:
    names = sorted({name for kind in KINDS for name in totals[kind]})
    header = f"{'function':<38}" + "".join(f"{kind:>15}" for kind in KINDS)
    lines = [header, "-" * len(header)]
    for name in names:
        lines.append(f"{name:<38}" + "".join(f"{totals[kind].get(name, 0):>15,}" for kind in KINDS))
    lines.append("-" * len(header))
    lines.append(f"{'TOTAL':<38}" + "".join(f"{sum(totals[kind].values()):>15,}" for kind in KINDS))
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, help="only the first N companies (ticker order)")
    parser.add_argument("--tickers", help="comma-separated tickers instead of the whole corpus")
    parser.add_argument("--json", type=Path, help="also write the summary and per-company records as JSON")
    options = parser.parse_args(argv)

    _configure_logging()
    mode = core_backend.active_mode()
    if mode != "shadow":
        print(f"FA_CORE resolves to {mode!r}; this benchmark needs shadow mode", file=sys.stderr)
        return 2

    started_utc = datetime.now(timezone.utc)
    started = time.perf_counter()
    conn = golden.corpus_connection(None)
    snapshot = golden.corpus_snapshot(conn)
    companies = conn.execute("select cik, ticker from companies order by ticker").fetchall()
    if options.tickers:
        wanted = {ticker.strip().upper() for ticker in options.tickers.split(",") if ticker.strip()}
        companies = [row for row in companies if row[1] in wanted]
    if options.limit:
        companies = companies[:options.limit]

    head = _git("rev-parse", "HEAD")
    # The code under test; this script itself may be uncommitted while it is being reviewed.
    dirty = _git("status", "--porcelain", "--", "fa", "api", "rust")
    identity = {
        "started_utc": started_utc.isoformat(timespec="seconds"),
        "commit": head + ("+dirty" if dirty else ""),
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "fa_core_mode": mode,
        "native": _native_identity(),
        "corpus": {**snapshot, "where": "local corpus copy (read-only, 127.0.0.1:5433/postgres)",
                   "statement_look_back_as_of": golden.CORPUS_AS_OF.isoformat(), "horizon": golden.HORIZON},
        "companies_selected": len(companies),
    }
    print("# shadow_corpus", json.dumps(identity, sort_keys=True))
    if dirty:
        print("# uncommitted changes under fa/ api/ rust/:\n" + "\n".join(f"#   {line}" for line in dirty.splitlines()))

    core_backend.reset_counts()
    app = _AppPath()
    records = []
    for index, (cik, ticker) in enumerate(companies, 1):
        _CompanyTag.current = ticker
        record = run_company(conn, app, int(cik), ticker)
        records.append(record)
        print(f"[{index:>3}/{len(companies)}] {_company_line(record)}", flush=True)
        conn.rollback()  # end the read-only transaction between companies
    _CompanyTag.current = "-"
    conn.close()

    wall = time.perf_counter() - started
    totals = core_backend.counts()
    failures = [record for record in records if record["status"] != "ok"]
    flagged = [record for record in records
               if record["counters"]["mismatches"] or record["counters"]["rust_failures"] or record["counters"]["fallbacks"]]
    ok = [record for record in records if record["status"] == "ok"]
    summary = {
        **identity,
        "wall_seconds": round(wall, 1),
        "companies_ok": len(ok),
        "companies_error": len(failures),
        "statement_rows": sum(record.get("rows", 0) for record in ok),
        "derived_review_off": sum(record["derived_review_off"] for record in ok),
        "derived_review_on": sum(record["derived_review_on"] for record in ok),
        "recompute_calls": sum(record["recompute_calls"] for record in ok),
        "ttm_view_calculations": sum(record["ttm_view_calculations"] for record in ok),
        "counters": totals,
        "totals": {kind: sum(totals[kind].values()) for kind in KINDS},
    }

    print()
    print("## Per-function counters (whole run)")
    for line in _function_table(totals):
        print(line)
    print()
    print("## Companies")
    print(f"selected {len(records)}; app path completed {len(ok)}; errors {len(failures)}")
    print(f"statement rows {summary['statement_rows']:,}; derived facts review off {summary['derived_review_off']:,}, "
          f"review on {summary['derived_review_on']:,}; verifier recompute calls {summary['recompute_calls']:,}; "
          f"trailing view calculations {summary['ttm_view_calculations']:,}")
    print()
    print("## Per-company failures (app-path exceptions)")
    for record in failures:
        print(f"{record['ticker']} (cik {record['cik']}): {record['error']}")
        print("  " + record["traceback"].replace("\n", "\n  "))
    if not failures:
        print("none")
    print()
    print("## Companies with a mismatch, Rust failure or fallback")
    for record in flagged:
        print(f"{record['ticker']}: {record['counters']}")
    if not flagged:
        print("none")
    print()
    totals_line = summary["totals"]
    verdict = "PASS" if not totals_line["mismatches"] and not totals_line["rust_failures"] else "FAIL"
    print(f"## Result: {verdict}  mismatches={totals_line['mismatches']} rust_failures={totals_line['rust_failures']} "
          f"fallbacks={totals_line['fallbacks']} compared={totals_line['compared']:,} calls={totals_line['calls']:,} "
          f"wall={summary['wall_seconds']}s python={identity['python']} commit={identity['commit']}")

    if options.json:
        options.json.write_text(json.dumps({"summary": summary, "companies": records}, indent=1, default=str) + "\n")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
