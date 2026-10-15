#!/usr/bin/env python3
"""Calculation speed benchmark over the whole local corpus (phase 1 exit evidence 5).

Python vs Rust native vs Rust through the binding, on the same prebuilt
statement tables for every company in the local corpus copy. Database reads
and statement building are excluded from the TTM and analyze timings (statement
building is timed separately, as its own measure, because it is where the
per-row helpers run through the binding).

Subcommands (run from the repository root):

``export DIR``  (``FA_CORE=python``)
    Build every company's statements once with the golden capture's loader
    (``scripts/capture_calc_golden.py`` ``corpus_tables``; read-only, local host
    only, no new SQL) and write to DIR:

    * ``tables.pkl``: each company's numbered tables, pickled (the Python objects
      the app builds: dates, Decimals and tuples intact);
    * ``tables.jsonl``: the same tables in the golden encoding, for the Rust
      example ``rust/fa-core/examples/bench_calc.rs``;
    * ``build.pkl``: the exact ``statements.build_from_rows`` calls (rows,
      statement, horizon, keyword arguments) recorded during the load, for the
      statement-building measure;
    * ``export.json``: corpus identity and per-company row counts.

``measure DIR --out PATH``  (``FA_CORE=python`` or ``FA_CORE=rust``)
    Time, per company and repetition, on freshly unpickled tables:
    ``grid`` (``analytics._Grid(tables, 1)``), ``ttm`` (``analytics.ttm_facts(grid)``
    on that grid, as ``analyze`` calls it), ``analyze_off`` / ``analyze_on``
    (``analytics.analyze(tables, review=...)``) and ``build`` (replaying the
    recorded ``build_from_rows`` calls plus ``number_cells``). Under
    ``FA_CORE=rust`` the dispatched functions are served by Rust through the
    binding: ``analyze`` as one call, and inside Python's ``ttm_facts`` and
    statement building the per-row helpers (``trailing_window``,
    ``prior_quarter_label``, ``pick_canonical``, ``derive_q4`` ...).

``verify-native DIR RESULTS.jsonl``
    Compare the Rust example's ``--write-results`` output (computed from the
    JSON tables) with Python's ``analyze`` over the pickled tables, company by
    company, review off and on.

``summarize --python P --rust-binding B --rust-native N``
    Print the markdown tables used in docs/rust/CALC-BENCHMARK-2026-10-15.md.
"""
from __future__ import annotations

import argparse
import copy
import gc
import json
import os
from pathlib import Path
import pickle
import platform
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MEASURES = ("grid", "ttm", "analyze_off", "analyze_on", "build")


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _sysctl(name: str) -> str:
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def machine() -> dict:
    return {"hw.model": _sysctl("hw.model"), "cpu": _sysctl("machdep.cpu.brand_string"),
            "ncpu": _sysctl("hw.ncpu"), "memory_bytes": _sysctl("hw.memsize"),
            "os": platform.platform(), "loadavg": [round(x, 2) for x in os.getloadavg()]}


def identity(mode: str) -> dict:
    from fa import core_backend
    # The code under test (the bench scripts and example themselves may be uncommitted).
    dirty = _git("status", "--porcelain", "--", "fa", "api", "rust/fa-core/src", "rust/fa-core-py/src")
    native = core_backend.native_module()
    return {"started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "commit": _git("rev-parse", "HEAD") + ("+dirty" if dirty else ""),
            "python": platform.python_version(), "fa_core_mode": mode,
            "native_module": getattr(native, "__file__", None), "machine": machine()}


def _require_mode(*allowed: str) -> str:
    from fa import core_backend
    mode = core_backend.active_mode()
    if mode not in allowed:
        sys.exit(f"FA_CORE resolves to {mode!r}; this step needs {' or '.join(allowed)}")
    return mode


# ----------------------------------------------------------------- export --

def export(directory: Path, limit: int | None) -> int:
    _require_mode("python")
    from fa import statements
    from scripts import capture_calc_golden as golden

    directory.mkdir(parents=True, exist_ok=True)
    conn = golden.corpus_connection(None)
    snapshot = golden.corpus_snapshot(conn)
    companies = conn.execute("select cik, ticker from companies order by ticker").fetchall()
    if limit:
        companies = companies[:limit]

    # Record the loader's build_from_rows calls exactly as made (rows pickled
    # before the call, so a builder that mutated them could not hide it).
    real_build = statements.build_from_rows
    recorded_calls: list[tuple] = []

    def recording_build(rows, statement, horizon=statements.Horizon(), **kwargs):
        recorded_calls.append((pickle.dumps(rows, protocol=pickle.HIGHEST_PROTOCOL), statement, horizon,
                               pickle.dumps(kwargs, protocol=pickle.HIGHEST_PROTOCOL)))
        return real_build(rows, statement, horizon, **kwargs)

    statements.build_from_rows = recording_build
    table_blobs, build_inputs, records = [], [], []
    started = time.perf_counter()
    with open(directory / "tables.jsonl", "w", encoding="utf-8") as jsonl:
        for cik, ticker in companies:
            recorded_calls.clear()
            recorded, tables = golden.corpus_tables(conn, ticker)
            conn.rollback()
            table_blobs.append((ticker, pickle.dumps(tables, protocol=pickle.HIGHEST_PROTOCOL)))
            jsonl.write(json.dumps({"ticker": ticker, "cik": int(cik), "tables": golden.encode(tables)},
                                   ensure_ascii=False, allow_nan=False) + "\n")
            # One rows pickle per company when every call saw the same rows.
            rows_blobs = {call[0] for call in recorded_calls}
            shared = len(rows_blobs) == 1
            calls = [(None if shared else call[0], call[1], call[2], call[3]) for call in recorded_calls]
            build_inputs.append((ticker, recorded_calls[0][0] if shared else None, calls))
            # Faithfulness: replaying the recorded calls gives the loader's tables.
            replayed = replay_build(build_inputs[-1], real_build)
            difference = golden.first_difference(golden.encode(tables), golden.encode(replayed))
            if difference is not None:
                sys.exit(f"{ticker}: replayed statement build differs at {difference}")
            records.append({"ticker": ticker, "cik": int(cik), "rows": recorded["row_count"],
                            "identities": recorded["identity_count"], "build_calls": len(calls),
                            "rows_shared": shared})
    statements.build_from_rows = real_build
    conn.close()
    with open(directory / "tables.pkl", "wb") as handle:
        pickle.dump(table_blobs, handle, protocol=pickle.HIGHEST_PROTOCOL)
    with open(directory / "build.pkl", "wb") as handle:
        pickle.dump(build_inputs, handle, protocol=pickle.HIGHEST_PROTOCOL)
    summary = {"identity": identity("python"), "corpus": snapshot, "as_of": golden.CORPUS_AS_OF.isoformat(),
               "horizon": golden.HORIZON, "companies": records, "seconds": round(time.perf_counter() - started, 1)}
    (directory / "export.json").write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(f"exported {len(records)} companies, {sum(r['rows'] for r in records):,} statement rows, "
          f"in {summary['seconds']} s -> {directory}")
    return 0


def replay_build(entry: tuple, build=None) -> dict:
    """Rebuild one company's numbered tables from its recorded build calls."""
    from fa import statements
    build = build or statements.build_from_rows
    _ticker, shared_rows, calls = entry
    rows = pickle.loads(shared_rows) if shared_rows is not None else None
    tables = {}
    for own_rows, statement, horizon, kwargs in calls:
        tables[statement] = build(rows if own_rows is None else pickle.loads(own_rows), statement, horizon,
                                  **pickle.loads(kwargs))
    statements.number_cells(tables)
    return tables


# ---------------------------------------------------------------- measure --

def measure(directory: Path, out: Path, reps: int, skip_build: bool) -> int:
    mode = _require_mode("python", "rust")
    from fa import analytics, core_backend, statements

    with open(directory / "tables.pkl", "rb") as handle:
        table_blobs = pickle.load(handle)
    build_inputs = []
    if not skip_build:
        with open(directory / "build.pkl", "rb") as handle:
            build_inputs = pickle.load(handle)
    tickers = [ticker for ticker, _ in table_blobs]
    per_company = {name: [[] for _ in tickers] for name in MEASURES}
    counts = {"ttm_facts": [0] * len(tickers), "derived_review_off": [0] * len(tickers),
              "derived_review_on": [0] * len(tickers)}
    counters: dict[str, dict] = {}
    mutated: list[str] = []
    meta = identity(mode)
    perf = time.perf_counter

    for rep in range(reps + 1):  # repetition 0 is an untimed warm-up
        timed = rep > 0
        core_backend.reset_counts()
        for company, (ticker, blob) in enumerate(table_blobs):
            tables = pickle.loads(blob)
            start = perf()
            grid = analytics._Grid(tables, 1)
            grid_time = perf() - start
            start = perf()
            ttm, _index = analytics.ttm_facts(grid)
            ttm_time = perf() - start
            if timed:
                per_company["grid"][company].append(grid_time)
                per_company["ttm"][company].append(ttm_time)
            else:
                counts["ttm_facts"][company] = len(ttm)
        if rep == 0:
            counters["grid+ttm"] = core_backend.counts()
        for name, review in (("analyze_off", False), ("analyze_on", True)):
            core_backend.reset_counts()
            for company, (ticker, blob) in enumerate(table_blobs):
                tables = pickle.loads(blob)
                start = perf()
                analysis = analytics.analyze(tables, review=review)
                elapsed = perf() - start
                if timed:
                    per_company[name][company].append(elapsed)
                else:
                    counts["derived_review_on" if review else "derived_review_off"][company] = len(analysis.derived)
                    # analyze must not change its input (it is timed on shared objects).
                    if pickle.dumps(tables, protocol=pickle.HIGHEST_PROTOCOL) != blob and ticker not in mutated:
                        mutated.append(ticker)
            if rep == 0:
                counters[name] = core_backend.counts()
        if build_inputs:
            core_backend.reset_counts()
            for company, entry in enumerate(build_inputs):
                _ticker, shared_rows, calls = entry
                rows = pickle.loads(shared_rows) if shared_rows is not None else None
                prepared = [(rows if own is None else pickle.loads(own), statement, horizon, pickle.loads(kwargs))
                            for own, statement, horizon, kwargs in calls]
                start = perf()
                tables = {statement: statements.build_from_rows(call_rows, statement, horizon, **kwargs)
                          for call_rows, statement, horizon, kwargs in prepared}
                statements.number_cells(tables)
                elapsed = perf() - start
                if timed:
                    per_company["build"][company].append(elapsed)
            if rep == 0:
                counters["build"] = core_backend.counts()
        gc.collect()
        print(f"rep {rep}{'' if timed else ' (warm-up)'} done", flush=True)

    measures = {name: {"per_rep_total": [sum(values[rep] for values in per_company[name] if len(values) > rep)
                                         for rep in range(reps)],
                       "per_company": per_company[name]}
                for name in MEASURES if any(per_company[name])}
    meta["finished_loadavg"] = [round(x, 2) for x in os.getloadavg()]
    report = {"identity": {**meta, "runner": f"python {platform.python_version()} FA_CORE={mode}", "reps": reps,
                           "companies": len(tickers)},
              "tickers": tickers, "measures": measures, "counts": counts, "counters": counters,
              "inputs_mutated_by_analyze": mutated}
    out.write_text(json.dumps(report) + "\n")
    print(f"wrote {out}: {len(tickers)} companies x {reps} reps, mode {mode}; inputs mutated: {mutated or 'none'}")
    return 0


# ---------------------------------------------------------- verify-native --

def verify_native(directory: Path, results: Path) -> int:
    _require_mode("python")
    from fa import analytics
    from scripts import capture_calc_golden as golden

    with open(directory / "tables.pkl", "rb") as handle:
        table_blobs = dict(pickle.load(handle))
    compared = differing = 0
    with open(results, encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            tables = pickle.loads(table_blobs[record["ticker"]])
            for key, review in (("off", False), ("on", True)):
                expected = golden.decode(json.loads(json.dumps(golden.encode(analytics.analyze(copy.deepcopy(tables), review=review)),
                                                               ensure_ascii=False, allow_nan=False)))
                actual = golden.decode(record[key])
                difference = golden.first_difference(expected, actual)
                compared += 1
                if difference is not None:
                    differing += 1
                    print(f"{record['ticker']} review={review}: differs at {difference}")
    print(f"verify-native: {compared} analyses compared ({compared // 2} companies x review off/on), "
          f"{differing} differ")
    return 1 if differing or not compared else 0


# -------------------------------------------------------------- summarize --

def _ms(seconds: float) -> str:
    return f"{seconds * 1000:,.3f}" if seconds < 0.01 else f"{seconds * 1000:,.1f}"


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def summarize(python_path: Path, binding_path: Path, native_path: Path) -> int:
    runs = {"Python": json.loads(python_path.read_text()), "Rust via binding (FA_CORE=rust)": json.loads(binding_path.read_text()),
            "Rust native": json.loads(native_path.read_text())}
    tickers = runs["Python"]["tickers"]
    for name, run in runs.items():
        if run["tickers"] != tickers:
            sys.exit(f"{name} covers different companies")
    names = {"grid": "grid set-up", "ttm": "TTM (`ttm_facts`, grid prebuilt)", "analyze_off": "`analyze`, review off",
             "analyze_on": "`analyze`, review on", "build": "statement building (`build_from_rows` + `number_cells`)",
             "to_json_off": "native output encoding (`to_json`, review off)"}
    print("### Whole-corpus totals (seconds for all companies; median of repetitions, [min–max])\n")
    print("| Measure | " + " | ".join(runs) + " | Python ÷ binding | Python ÷ native |")
    print("|---|" + "---:|" * (len(runs) + 2))
    for key, label in names.items():
        cells, medians = [], {}
        for name, run in runs.items():
            measure = run["measures"].get(key)
            if not measure:
                cells.append("—")
                continue
            totals = measure["per_rep_total"]
            medians[name] = statistics.median(totals)
            cells.append(f"{medians[name]:.3f} [{min(totals):.3f}–{max(totals):.3f}]")
        python = medians.get("Python")
        ratio = lambda other: f"{python / medians[other]:.1f}×" if python and medians.get(other) else "—"  # noqa: E731
        print(f"| {label} | " + " | ".join(cells) + f" | {ratio('Rust via binding (FA_CORE=rust)')} | {ratio('Rust native')} |")
    print("\n### Per company (ms; each company's median over repetitions, then across the companies)\n")
    print("| Measure | Runner | p50 | p90 | max |")
    print("|---|---|---:|---:|---:|")
    for key, label in names.items():
        for name, run in runs.items():
            measure = run["measures"].get(key)
            if not measure:
                continue
            medians = [statistics.median(values) for values in measure["per_company"] if values]
            print(f"| {label} | {name} | {_ms(_quantile(medians, 0.5))} | {_ms(_quantile(medians, 0.9))} | {_ms(max(medians))} |")
    print("\n### Per-company speed-up (Python median ÷ runner median)\n")
    print("| Measure | Runner | min | p10 | p50 | max | companies where the runner is slower |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for key, label in names.items():
        base = runs["Python"]["measures"].get(key)
        if not base:
            continue
        for name, run in runs.items():
            if name == "Python" or key not in run["measures"]:
                continue
            ratios = [statistics.median(p) / statistics.median(r)
                      for p, r in zip(base["per_company"], run["measures"][key]["per_company"]) if p and r and statistics.median(r) > 0]
            slower = sum(1 for ratio in ratios if ratio < 1)
            print(f"| {label} | {name} | {min(ratios):.1f}× | {_quantile(ratios, 0.1):.1f}× | {_quantile(ratios, 0.5):.1f}× | "
                  f"{max(ratios):.1f}× | {slower} |")
    print("\n### Output cross-check (counts per company must agree)\n")
    for count in ("ttm_facts", "derived_review_off", "derived_review_on"):
        values = {name: run["counts"][count] for name, run in runs.items()}
        agree = len({tuple(v) for v in values.values()}) == 1
        print(f"- {count}: total {sum(values['Python']):,}; all runners agree per company: {agree}")
    print("\n### Binding counters during the timed warm-up (FA_CORE=rust)\n")
    for measure, counters in runs["Rust via binding (FA_CORE=rust)"].get("counters", {}).items():
        calls = counters.get("calls", {})
        print(f"- {measure}: calls {sum(calls.values()):,} {calls}; fallbacks {sum(counters.get('fallbacks', {}).values())}; "
              f"rust_failures {sum(counters.get('rust_failures', {}).values())}")
    for name, run in runs.items():
        print(f"\n{name}: {json.dumps(run['identity'], default=str)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("export"); p.add_argument("dir", type=Path); p.add_argument("--limit", type=int)  # noqa: E702
    p = sub.add_parser("measure"); p.add_argument("dir", type=Path); p.add_argument("--out", type=Path, required=True)  # noqa: E702
    p.add_argument("--reps", type=int, default=5); p.add_argument("--skip-build", action="store_true")  # noqa: E702
    p = sub.add_parser("verify-native"); p.add_argument("dir", type=Path); p.add_argument("results", type=Path)  # noqa: E702
    p = sub.add_parser("summarize")
    p.add_argument("--python", type=Path, required=True); p.add_argument("--rust-binding", type=Path, required=True)  # noqa: E702
    p.add_argument("--rust-native", type=Path, required=True)
    options = parser.parse_args(argv)
    if options.command == "export":
        return export(options.dir, options.limit)
    if options.command == "measure":
        return measure(options.dir, options.out, options.reps, options.skip_build)
    if options.command == "verify-native":
        return verify_native(options.dir, options.results)
    return summarize(options.python, options.rust_binding, options.rust_native)


if __name__ == "__main__":
    sys.exit(main())
