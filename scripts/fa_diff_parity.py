#!/usr/bin/env python3
"""Heading-diff parity between the Python engine and rust/fa-ingest (fa-diff-cli).

The Python side runs the real api.services.changes.changes_view and captures the
engine input it builds (``ChangesInput.to_json()``) together with the Python
result's digest (the golden ``digest`` of ``ChangesOut.model_dump(mode="json")``).
The Rust CLI recomputes each case from the captured input; ``compare`` matches
the digests.

Usage (from the repository root):

    python scripts/fa_diff_parity.py tier-m --out M.jsonl            # the 67 tier M recordings, checked against the manifest
    python scripts/fa_diff_parity.py export --scope 10-K/1A --out K1A.jsonl [--tickers AAPL,F] [--workers 6]
    rust/target-diff/release/fa-diff-cli --input K1A.jsonl --out K1A.rust.jsonl
    python scripts/fa_diff_parity.py compare --python K1A.jsonl --rust K1A.rust.jsonl
    python scripts/fa_diff_parity.py show --cases K1A.jsonl --id 'AAPL/latest/10-K/1A'

``export`` reads the local corpus copy only, in read-only transactions
(``default_transaction_read_only=on``); every company is compared at its latest
filing and at every ingested filing of the scope's form selected by accession.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import contextlib
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import capture_ingest_golden as golden  # noqa: E402

SCOPES = {"10-K/1A": ("10-K", "1A"), "10-K/7": ("10-K", "7"), "10-Q/1A": ("10-Q", "1A")}


def run_case(ticker: str, accession: str | None, form: str, item: str, connection) -> dict:
    """changes_view on a live runtime over ``connection``: engine input, Python digest and engine time."""
    from api import runtime
    from api.services import changes, documents

    captured: dict = {}

    def engine(data):
        started = time.perf_counter()
        result = changes.build_changes(data)
        captured["python_s"] = time.perf_counter() - started
        captured["input"] = data.to_json()
        return result

    @contextlib.contextmanager
    def fake_connection():
        yield connection

    status = SimpleNamespace(effective_mode=runtime.AppMode.LIVE)
    with mock.patch.object(documents, "_connection", fake_connection), \
            mock.patch.object(runtime, "runtime_status", lambda: status), \
            mock.patch.object(runtime, "require_live_backend", lambda *args, **kwargs: None), \
            mock.patch.object(changes, "run_engine", engine):
        try:
            result = changes.changes_view(ticker, accession=accession, form=form, item=item)
        except LookupError as error:
            return {"error": type(error).__name__, "message": str(error)}
    dumped = result.model_dump(mode="json")
    return {"input": captured["input"], "python_s": captured["python_s"],
            "python": {"sha256": golden.digest(dumped), "reason": dumped["reason"], "rows": len(dumped["rows"]),
                       "counts": dumped["counts"]}}


def case_id(ticker: str, accession: str | None, form: str, item: str) -> str:
    return f"{ticker}/{accession or 'latest'}/{form}/{item}"


# ------------------------------------------------------------------ tier M --

def tier_m(args) -> int:
    manifest = json.loads(golden.MANIFEST_M.read_text())
    lines, bad = [], 0
    for entry in (case for case in manifest["cases"] if case["group"] == "heading_diff"):
        tag = entry["id"].split("/", 1)[1]
        ticker, _, rest = tag.partition("_")
        accession = None if rest == "latest" else rest
        calls = json.loads(golden.read_gz(golden.LOCAL_DIR / "heading_diff" / f"{tag}.json.gz"))
        record = run_case(ticker, accession, "10-K", "1A", golden.ReplayConnection(calls))
        if record["python"]["sha256"] != entry["result"]["sha256"]:
            bad += 1
            print(f"python replay differs from the manifest: {tag}", file=sys.stderr)
        record.update(id=case_id(ticker, accession, "10-K", "1A"), manifest_sha256=entry["result"]["sha256"])
        lines.append(record)
    write_jsonl(Path(args.out), lines)
    print(f"tier M heading_diff: {len(lines)} cases, python replay vs manifest differs in {bad}")
    return 1 if bad else 0


# ------------------------------------------------------------------ export --

def company_cases(conn, ticker: str, form: str, item: str) -> list[tuple]:
    rows = conn.execute("""select f.accession from filings f join companies co on co.cik = f.cik
                           where co.ticker = %s and f.form = %s and f.status = 'ingested' and f.report_date is not null
                           order by f.report_date, f.accession""", (ticker, form)).fetchall()
    return [(ticker, None, form, item), *((ticker, row[0], form, item) for row in rows)]


def export_company(job: tuple) -> list[dict]:
    ticker, form, item = job
    conn = golden.corpus_connection(None)
    try:
        out = []
        for ticker_, accession, form_, item_ in company_cases(conn, ticker, form, item):
            record = run_case(ticker_, accession, form_, item_, conn)
            conn.rollback()
            record["id"] = case_id(ticker_, accession, form_, item_)
            out.append(record)
        return out
    finally:
        conn.close()


def export(args) -> int:
    form, item = SCOPES[args.scope]
    conn = golden.corpus_connection(None)
    tickers = (args.tickers.split(",") if args.tickers else
               [row[0] for row in conn.execute("""select distinct co.ticker from companies co join filings f on f.cik = co.cik
                   where f.form = %s and f.status = 'ingested' order by co.ticker""", (form,)).fetchall()])
    conn.close()
    started = time.perf_counter()
    lines = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for records in pool.map(export_company, [(ticker, form, item) for ticker in tickers], chunksize=4):
            lines.extend(records)
    write_jsonl(Path(args.out), lines)
    summary = summarize(lines)
    print(json.dumps({"scope": args.scope, "companies": len(tickers), "cases": len(lines),
                      "wall_s": round(time.perf_counter() - started, 1), **summary}, indent=1))
    return 0


def summarize(lines: list[dict]) -> dict:
    ok = [line for line in lines if "python" in line]
    reasons = Counter(line["python"]["reason"] for line in ok)
    with_rows = [line for line in ok if line["python"]["rows"]]
    changed = [line for line in with_rows if any(line["python"]["counts"][key] for key in ("added", "removed", "reworded"))]
    distinct_pairs = {tuple(filing["accession"] for filing in line["input"]["pair"]) for line in with_rows}
    return {"lookup_errors": len(lines) - len(ok), "reasons": dict(reasons), "cases_with_rows": len(with_rows),
            "distinct_pairs_with_rows": len(distinct_pairs), "cases_with_changes": len(changed),
            "python_engine_s": round(sum(line["python_s"] for line in ok), 3)}


# ----------------------------------------------------------------- compare --

def compare(args) -> int:
    python = {line["id"]: line for line in read_jsonl(Path(args.python))}
    rust = {line["id"]: line for line in read_jsonl(Path(args.rust))}
    differ, missing, compared = [], 0, 0
    for case, line in python.items():
        if "python" not in line:
            continue
        other = rust.get(case)
        if other is None:
            missing += 1
            continue
        compared += 1
        if other["sha256"] != line["python"]["sha256"] or ("manifest_sha256" in line and other["sha256"] != line["manifest_sha256"]):
            differ.append(case)
    print(json.dumps({"compared": compared, "missing_in_rust": missing, "differ": len(differ),
                      "first_differences": differ[:20]}, indent=1))
    return 1 if differ or missing else 0


def show(args) -> int:
    from api.services import changes
    from api.workspace_schemas import FilingIdentity

    for line in read_jsonl(Path(args.cases)):
        if line["id"] != args.id:
            continue
        data = line["input"]
        result = changes.build_changes(changes.ChangesInput(
            ticker=data["ticker"], form=data["form"], item=data["item"], selected=data["selected"],
            synthetic=data["synthetic"], skipped=data["skipped"], max_chunks=data["max_chunks"],
            max_headings=data["max_headings"], pair=[FilingIdentity(**filing) for filing in data["pair"]],
            chunk_sets=data["chunks"]))
        print(json.dumps(result.model_dump(mode="json"), indent=1, ensure_ascii=False))
        return 0
    print(f"no case {args.id}", file=sys.stderr)
    return 1


# ---------------------------------------------------------------------- io --

def write_jsonl(path: Path, lines: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for line in lines:
            handle.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="mode", required=True)
    m = sub.add_parser("tier-m")
    m.add_argument("--out", required=True)
    e = sub.add_parser("export")
    e.add_argument("--scope", choices=sorted(SCOPES), required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--tickers")
    e.add_argument("--workers", type=int, default=6)
    c = sub.add_parser("compare")
    c.add_argument("--python", required=True)
    c.add_argument("--rust", required=True)
    s = sub.add_parser("show")
    s.add_argument("--cases", required=True)
    s.add_argument("--id", required=True)
    args = parser.parse_args()
    return {"tier-m": tier_m, "export": export, "compare": compare, "show": show}[args.mode](args)


if __name__ == "__main__":
    raise SystemExit(main())
