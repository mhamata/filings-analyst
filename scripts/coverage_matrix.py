#!/usr/bin/env python3
"""Read-only coverage matrix over the declared universe (phase 4, C1-C3).

For every company in the local corpus ``companies`` table (plus the 20
benchmark issuers of ``eval/benchmark_tasks_v1.jsonl``), every period in its
window (the 8 latest fiscal quarters and 3 latest fiscal years expected to have
been filed by the corpus cutoff, plus later periods due or accepted after it)
and every source, one cell classed as supported, unsupported, unavailable,
stale, conflicting or unassessed, with the rule that put it there.

Usage (from the repository root):

    python scripts/coverage_matrix.py --today 2026-10-15 --out-dir docs/coverage
    python scripts/coverage_matrix.py --today 2026-10-15 --tickers AAPL,DTE --out-dir /tmp/cm

Inputs, all read-only:

* the local corpus copy (DATABASE_URL from the main checkout's .env, which must
  point at a loopback host; the session runs with
  ``default_transaction_read_only = on``);
* the SEC submissions JSON files already in the EDGAR cache (read by path; this
  script never fetches and never creates lock files);
* the statement and analysis code path the golden and shadow scripts use
  (``scripts/capture_calc_golden.py`` ``corpus_tables``, then
  ``fa.analytics.analyze``) and ``fa.fiscal_identity.explain_identities``.

Outputs (deterministic for the same database, cache and code):
``COVERAGE-MATRIX-<today>.json`` (gzip-compressed when larger than 8 MB),
``COVERAGE-MATRIX-<today>.md`` and ``UNIVERSE-<today>.md``.

The classification rules are pure functions in fa/coverage.py (shared with the
API's coverage endpoint) and are unit-tested in tests/test_coverage_matrix.py
through this script's re-exports; the rule table is written into the JSON.
"""
from __future__ import annotations

import argparse
import calendar as calendar_module
from collections import Counter, defaultdict
import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = "fa-coverage-matrix-v1"
GENERATED_BY = "scripts/coverage_matrix.py"
BENCHMARK_TASKS = "eval/benchmark_tasks_v1.jsonl"
EDGAR_CACHE = Path("/Users/zazu/Desktop/Projects/Stock Filing app/.cache/edgar")
JSON_LIMIT_BYTES = 8_000_000

# The rules, the per-company build and the corpus reads live in fa/coverage.py
# (shared with the API's coverage endpoint); this script adds the universe
# loop and the published JSON and markdown. Re-exported here for the tests.
from fa.coverage import *  # noqa: E402,F401,F403
from fa.coverage import (  # noqa: E402,F401
    _absent_reason, _anniversary, _column, _fiscal_label, _iso_date, _kind, _period, _quarter_offset,
    _report_json,
)

def load_company_analysis(conn, ticker: str):
    """The golden/shadow loader (corpus_tables) and analyze, review off."""
    from fa import analytics
    from scripts import capture_calc_golden as golden
    recorded, tables = golden.corpus_tables(conn, ticker)
    analysis = analytics.analyze(copy.deepcopy(tables))
    return recorded, tables, analysis


# ----------------------------------------------------------------- output --

def _default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def dumps_payload(payload: dict, rows_key: str = "companies") -> str:
    """Indented header, then one compact, key-sorted JSON line per company."""
    head = json.dumps({key: value for key, value in payload.items() if key != rows_key},
                      indent=1, sort_keys=True, default=_default)
    rows = ",\n".join(json.dumps(row, sort_keys=True, separators=(",", ":"), default=_default)
                      for row in payload[rows_key])
    return head[:-2] + f',\n "{rows_key}": [\n' + rows + "\n ]\n}\n"


def write_json(path: Path, payload: dict, rows_key: str = "companies") -> Path:
    text = dumps_payload(payload, rows_key)
    data = text.encode()
    gz_path = path.with_name(path.name + ".gz")
    if len(data) <= JSON_LIMIT_BYTES:
        path.write_bytes(data)
        if gz_path.exists():
            gz_path.unlink()
        return path
    with open(gz_path, "wb") as raw, gzip.GzipFile(filename=path.name, mode="wb", fileobj=raw,
                                                   mtime=0, compresslevel=9) as handle:
        handle.write(data)
    if path.exists():
        path.unlink()
    return gz_path


def source_state(paths: tuple[str, ...]) -> dict:
    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                                  check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    commit = git("rev-parse", "HEAD")
    if commit is None:
        # Run from an exported tree (git archive): the caller names the commit.
        return {"commit": os.environ.get("FA_SOURCE_COMMIT"), "dirty_paths": [],
                "checkout": "git archive of the commit (FA_SOURCE_COMMIT)"}
    dirty = git("status", "--porcelain", "--", *paths)
    return {"commit": commit, "dirty_paths": sorted(line[3:] for line in (dirty or "").splitlines()),
            "checkout": "git worktree"}


CODE_PATHS = ("fa/statements.py", "fa/analytics.py", "fa/fiscal_identity.py", "fa/facts.py", "fa/coverage.py",
              "fa/earnings.py", "scripts/capture_calc_golden.py", "scripts/coverage_matrix.py")


def _ticker_list(tickers: list[str], limit: int = 60) -> str:
    if len(tickers) <= limit:
        return ", ".join(tickers)
    return ", ".join(tickers[:limit]) + f", ... (+{len(tickers) - limit} more in the JSON)"


def render_markdown(payload: dict, json_name: str) -> str:
    summary, as_of = payload["summary"], payload["as_of"]
    lines = [
        f"# Coverage matrix, {as_of['today']}",
        "",
        f"Generated by `{GENERATED_BY}` (read-only) at source commit `{payload['source']['commit']}` "
        f"({payload['source']['checkout']})"
        + (f" with uncommitted changes in {', '.join(payload['source']['dirty_paths'])}"
           if payload["source"]["dirty_paths"] else ", clean for the code paths it records")
        + f", FA_CORE mode `{payload['fa_core_mode']}`. Full per-company, per-period, per-source cells: "
          f"[{json_name}]({json_name}). Status: **verified** as a read-only measurement of the local corpus "
          "copy; nothing in the product changed.",
        "",
        "## Answer first",
        "",
        f"For {summary['companies']} companies, each with 8 quarters and 3 fiscal years in its window, "
        f"{summary['cells_by_class']['window']['supported']:,} of "
        f"{sum(summary['cells_by_class']['window'].values()):,} window cells are supported. The largest "
        "gaps by cells (window only):",
        "",
        "| Class.rule | Source | Companies | Cells | Main causes |",
        "|---|---|---:|---:|---|",
        *[f"| `{name}` | {source} | {len(tickers)} | {sum(tickers.values()):,} | "
          + "; ".join(f"{why}: {n:,}" for why, n in sorted(summary['reasons'].get(name, {}).get(source, {}).items(),
                                                          key=lambda item: -item[1])[:3]) + " |"
          for name, source, tickers in sorted(
              ((name, source, tickers) for name, sources in summary["gaps"].items()
               for source, tickers in sources.items()), key=lambda row: -sum(row[2].values()))[:14]],
        "",
        "## As-of dates",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| Today (due-date reference) | {as_of['today']} |",
        f"| Corpus cutoff: latest SEC acceptance in `filings` | {as_of['corpus_cutoff_acceptance']} |",
        f"| Corpus max filing date (`filings`) / max fact filed (`facts`) | {as_of['corpus_max_filing_date']} / {as_of['corpus_max_fact_filed']} |",
        f"| Corpus size | {as_of['corpus_companies']} companies, {as_of['corpus_filings']:,} filings, {as_of['corpus_facts']:,} facts |",
        f"| SEC submissions cache fetched | {', '.join(f'{d}: {n}' for d, n in as_of['submissions_fetched'].items())} |",
        "",
        "## Window rule",
        "",
        "Per company, the period calendar is built from the SEC-listed original 10-Q and 10-K report dates "
        "in the cached submissions (10-K report date = fiscal year end = fiscal Q4), with projected ends "
        "one fiscal quarter apart (three calendar months for month-end filers, "
        f"{PROJECTION_STEP_DAYS} days otherwise) where consecutive reports are more than {MAX_QUARTER_GAP_DAYS} days "
        "apart, after the newest report, and before the CIK's first report (`before_first_report`). A "
        "projected end is a fiscal year end when it is within "
        f"{YEAR_END_TOLERANCE_DAYS} days of the `companies.fiscal_year_end` anniversary, and it snaps to an "
        f"XBRL column end within {SNAP_DAYS} days. A period is **expected by the cutoff** when its report "
        "was accepted at or before the corpus cutoff, or when its longest standard deadline "
        f"({LONG_DEADLINE_DAYS['quarter']} days for a 10-Q, {LONG_DEADLINE_DAYS['annual']} for a 10-K) had "
        f"passed by the cutoff date. The window is the {QUARTERS_IN_WINDOW} latest expected quarter ends "
        f"and the {YEARS_IN_WINDOW} latest expected fiscal year ends. **Post-cutoff** periods are later ends "
        "whose report was accepted after the cutoff, or (not listed in the cache) whose shortest standard "
        f"deadline ({SHORT_DEADLINE_DAYS['quarter']}/{SHORT_DEADLINE_DAYS['annual']} days) passed by today; "
        "all their corpus cells are `stale.corpus_cutoff`.",
        "",
        "Window shapes: " + ", ".join(f"{shape}: {n}" for shape, n in summary["window_shapes"].items())
        + f". Post-cutoff periods: {summary['post_cutoff_periods']}.",
        "",
        "## Classes and rules",
        "",
        "`missing` is not a separate class: `unavailable` has sub-rules `not_filed` (SEC lists no such "
        "source for the period by the cutoff) and `missing_in_corpus` (SEC lists it by the cutoff but the "
        "corpus does not hold it), plus `no_xbrl_value` and `pending_gate`.",
        "",
        "| Class.rule | Meaning |",
        "|---|---|",
    ]
    for (cls, rule), meaning in RULES.items():
        lines.append(f"| `{cls}.{rule}` | {meaning} |")
    lines += ["", "## Headline counts", "",
              "Cells in the window (8 quarters + 3 fiscal years per company, 8 period sources each, plus "
              "3 company-level sources) and in post-cutoff periods.", "",
              "| Scope | " + " | ".join(CLASSES) + " |", "|---|" + "---:|" * len(CLASSES)]
    for scope, counts in summary["cells_by_class"].items():
        lines.append(f"| {scope} | " + " | ".join(f"{counts[c]:,}" for c in CLASSES) + " |")
    lines += ["", "### Window cells per source", "",
              "| Source | " + " | ".join(CLASSES) + " |", "|---|" + "---:|" * len(CLASSES)]
    for source, counts in summary["cells_by_source"]["window"].items():
        lines.append(f"| {source} | " + " | ".join(f"{counts[c]:,}" for c in CLASSES) + " |")
    lines += ["", "### Companies with every window period supported, per source", "",
              "| Source | Companies | Of |", "|---|---:|---:|"]
    for source, entry in summary["full_window_supported"].items():
        lines.append(f"| {source} | {entry['count']} | {summary['companies']} |")
    lines += ["", "## Gap lists (window cells and company sources)", "",
              "Each line: class.rule, source, number of companies, then the companies (cells per company in "
              "parentheses when more than one). Full lists are in the JSON `summary.gaps`.", ""]
    for name, sources in summary["gaps"].items():
        lines.append(f"### `{name}`")
        lines.append("")
        for source, tickers in sources.items():
            items = [f"{t} ({n})" if n > 1 else t for t, n in tickers.items()]
            lines.append(f"- **{source}**: {len(tickers)} companies, {sum(tickers.values()):,} cells. "
                         + _ticker_list(items))
        lines.append("")
    lines += ["## Post-cutoff periods", "",
              "Periods newer than the window whose report was accepted after the cutoff or is due by today "
              "(every corpus cell `stale.corpus_cutoff`): "
              + "; ".join(f"{ticker} {', '.join(keys)}" for ticker, keys in
                          summary["post_cutoff_periods_by_company"].items()) + ".", ""]
    lines += ["## Benchmark issuers (20)", "",
              "Supported window cells out of 11 per source (Q = quarters, FY = years).", "",
              "| Ticker | CIK | Filing | Document | 8-K 2.02 | Income | Balance | Cash flow | Derived | Identity |",
              "|---|---:|---|---|---|---|---|---|---|---|"]
    for company in payload["companies"]:
        if not company["benchmark"]:
            continue
        window = [p for p in company["periods"] if not p["post_cutoff"]]
        row = []
        for source in PERIOD_SOURCES:
            quarters = sum(1 for p in window if p["kind"] == "quarter" and p["cells"][source]["class"] == "supported")
            years = sum(1 for p in window if p["kind"] == "annual" and p["cells"][source]["class"] == "supported")
            row.append(f"{quarters}Q {years}FY")
        lines.append(f"| {company['ticker']} | {company['cik']} | " + " | ".join(row) + " |")
    lines += ["", "## Limits", "",
              "- Measures the local corpus copy and the cached SEC submissions; it does not refresh either. "
              "Filings accepted after the cache fetch date are invisible except through the due-date rule.",
              "- Deadlines are the standard 10-Q/10-K deadlines by filer status; filer status and NT 10-K/10-Q "
              "extensions are not read, so `expected` uses the longest and `due by today` the shortest.",
              "- An 8-K Item 2.02 is assigned to the latest period end before its filing date (within "
              f"{RELEASE_MAX_DAYS} days); a mid-quarter 2.02 filing counts for the prior period.",
              "- `supported` for a statement column means the column is built; individual line values, "
              "definitions and arithmetic are not graded here. Operating disclosures and economic releases "
              "are `unassessed`.",
              "- Statement and derived-fact cells use `corpus_tables` with its fixed look-back date "
              "(`CORPUS_AS_OF` in scripts/capture_calc_golden.py) and the review-off analysis.",
              ""]
    return "\n".join(lines)


def render_universe(payload: dict) -> str:
    as_of = payload["as_of"]
    universe = payload["universe"]
    bench = universe["benchmark_issuers"]
    lines = [
        f"# Declared coverage universe, {as_of['today']}",
        "",
        f"Generated by `{GENERATED_BY}` from the local corpus copy (read-only). Machine-readable list: the "
        f"`universe` section of [{payload['json_name']}]({payload['json_name']}).",
        "",
        "## Definition",
        "",
        f"- **Corpus universe**: the {universe['companies_count']} rows of the local corpus `companies` table "
        "(cik, ticker, name, fiscal_year_end, added_at). The table was loaded by `scripts/ingest_sp500.py` "
        "from the current S&P 500 membership table during the corpus build "
        f"(rows added {universe['added_at_min']} to {universe['added_at_max']}); index membership is not "
        "stored per row and is not re-verified here.",
        f"- **Benchmark issuers**: the {len(bench)} issuers named in `{BENCHMARK_TASKS}` "
        f"({sum(1 for b in bench if b['in_companies'])} of them are rows of `companies`; "
        f"{sum(1 for b in bench if not b['in_companies'])} are not).",
        "",
        "## As-of dates",
        "",
        f"- Corpus max filed date: filings {as_of['corpus_max_filing_date']}, facts {as_of['corpus_max_fact_filed']}; "
        f"latest SEC acceptance in `filings`: {as_of['corpus_cutoff_acceptance']}.",
        f"- SEC submissions cache: {', '.join(f'{d}: {n} companies' for d, n in as_of['submissions_fetched'].items())}.",
        f"- Today: {as_of['today']}.",
        "",
        "## Benchmark issuers",
        "",
        "| Label | In `companies` | CIK | Name in corpus | Fiscal year end |",
        "|---|---|---:|---|---|",
    ]
    for entry in bench:
        lines.append(f"| {entry['label']} | {'yes' if entry['in_companies'] else 'no'} | {entry.get('cik') or ''} "
                     f"| {entry.get('name') or ''} | {entry.get('fiscal_year_end') or ''} |")
    lines += ["", f"## Companies ({universe['companies_count']})", "",
              "| Ticker | CIK | Name | FYE | Added (UTC) | Benchmark |", "|---|---:|---|---|---|---|"]
    for row in universe["companies"]:
        lines.append(f"| {row['ticker']} | {row['cik']} | {row['name']} | {row['fiscal_year_end']} | "
                     f"{(row['added_at'] or '')[:10]} | {'yes' if row['benchmark'] else ''} |")
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------- main --

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(),
                        help="due-date reference and file-name date (default: today)")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--tickers", help="comma-separated subset (default: every company)")
    options = parser.parse_args(argv)

    from fa import core_backend
    from scripts import capture_calc_golden as golden

    started = time.perf_counter()
    conn = golden.corpus_connection(None)
    cutoffs = corpus_cutoffs(conn)
    companies = company_rows(conn)
    bench_labels = benchmark_issuers(ROOT / BENCHMARK_TASKS)
    by_ticker = {row["ticker"]: row for row in companies}
    benchmark = set(bench_labels)
    if options.tickers:
        wanted = {ticker.strip().upper() for ticker in options.tickers.split(",") if ticker.strip()}
        companies = [row for row in companies if row["ticker"] in wanted]
    fact_accessions = periodic_fact_accessions(conn)

    results = []
    for index, company in enumerate(companies, 1):
        t0 = time.perf_counter()
        results.append(build_company(conn, company, cutoffs, options.today,
                                     fact_accessions.get(company["cik"], {}), benchmark,
                                     load_analysis=load_company_analysis, submissions_cache=EDGAR_CACHE))
        print(f"[{index}/{len(companies)}] {company['ticker']:<6} periods={len(results[-1]['periods'])} "
              f"derived={results[-1]['derived_facts']} {time.perf_counter() - t0:.2f}s", flush=True)

    fetched = Counter((r["submissions_cache"].get("fetched_at") or "not cached")[:10] for r in results)
    universe = {
        "companies_count": len(by_ticker),
        "added_at_min": min((row["added_at"] or "")[:10] for row in by_ticker.values()),
        "added_at_max": max((row["added_at"] or "")[:10] for row in by_ticker.values()),
        "companies": [{**row, "benchmark": row["ticker"] in benchmark} for row in by_ticker.values()],
        "benchmark_issuers": [{"label": label, "in_companies": label in by_ticker,
                               **({key: by_ticker[label][key] for key in ("cik", "name", "fiscal_year_end")}
                                  if label in by_ticker else {})} for label in bench_labels],
    }
    stamp = options.today.isoformat()
    json_name = f"COVERAGE-MATRIX-{stamp}.json"
    payload = {
        "schema": SCHEMA, "generated_by": GENERATED_BY,
        "command": "python scripts/coverage_matrix.py --today " + stamp + " --out-dir <dir>"
                   + (f" --tickers {options.tickers}" if options.tickers else ""),
        "source": source_state(CODE_PATHS),
        "fa_core_mode": core_backend.active_mode(),
        "as_of": {"today": stamp,
                  "corpus_cutoff_acceptance": cutoffs["acceptance"].isoformat(),
                  "corpus_max_filing_date": cutoffs["filing_date"].isoformat(),
                  "corpus_max_fact_filed": cutoffs["fact_filed"].isoformat(),
                  "corpus_companies": len(by_ticker), "corpus_filings": cutoffs["filings"],
                  "corpus_facts": cutoffs["facts"],
                  "statements_lookback_as_of": golden.CORPUS_AS_OF.isoformat(),
                  "submissions_fetched": dict(sorted(fetched.items()))},
        "parameters": {"quarters": QUARTERS_IN_WINDOW, "years": YEARS_IN_WINDOW,
                       "long_deadline_days": LONG_DEADLINE_DAYS, "short_deadline_days": SHORT_DEADLINE_DAYS,
                       "max_quarter_gap_days": MAX_QUARTER_GAP_DAYS, "projection_step_days": PROJECTION_STEP_DAYS,
                       "year_end_tolerance_days": YEAR_END_TOLERANCE_DAYS, "snap_days": SNAP_DAYS,
                       "release_max_days": RELEASE_MAX_DAYS},
        "rules": {f"{cls}.{rule}": meaning for (cls, rule), meaning in RULES.items()},
        "universe": universe,
        "summary": summarize(results),
        "companies": results,
    }
    options.out_dir.mkdir(parents=True, exist_ok=True)
    written = write_json(options.out_dir / json_name, payload)
    payload["json_name"] = written.name
    (options.out_dir / f"COVERAGE-MATRIX-{stamp}.md").write_text(render_markdown(payload, written.name))
    (options.out_dir / f"UNIVERSE-{stamp}.md").write_text(render_universe(payload))
    print(f"wrote {written} ({written.stat().st_size:,} bytes) in {time.perf_counter() - started:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
