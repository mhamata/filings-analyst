"""Resolve and validate stable narrative anchors against the local corpus.

Anchors are verbatim phrases rather than chunk IDs because chunk IDs change on
re-ingest. This module performs database-only validation: no model, embedding,
or web call is involved.

    python3 -m eval.anchors
    python3 -m eval.anchors --json
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from fa.db import connect

TARGET_MAX_MATCHES = 2
HARD_MAX_MATCHES = 3


def _anchor_matches(
    connection,
    anchor: str,
    ticker: str | None = None,
    section_label: str | None = None,
    *,
    forms: list[str] | None = None,
    accession: str | None = None,
) -> list[tuple]:
    clauses = ["k.content ilike %s"]
    params: list[Any] = [f"%{anchor}%"]
    if ticker:
        clauses.append("c.ticker = %s")
        params.append(ticker.upper())
    if section_label:
        clauses.append("k.section_label = %s")
        params.append(section_label)
    if forms:
        clauses.append("k.form = any(%s)")
        params.append(forms)
    if accession:
        clauses.append("k.accession = %s")
        params.append(accession)
    return connection.execute(
        f"""select k.id, k.accession, k.form, k.section_label
              from chunks k join companies c using (cik)
             where {' and '.join(clauses)}
             order by k.id
             limit 51""",
        params,
    ).fetchall()


def resolve_anchor(
    anchor: str,
    ticker: str | None = None,
    section_label: str | None = None,
    *,
    forms: list[str] | None = None,
    accession: str | None = None,
    connection=None,
) -> list[int]:
    """Resolve one scoped phrase to current chunk IDs."""
    own_connection = connection is None
    database = connection or connect()
    try:
        if own_connection:
            database.execute("set transaction read only")
        return [
            row[0] for row in _anchor_matches(
                database, anchor, ticker, section_label,
                forms=forms, accession=accession)
        ]
    finally:
        if own_connection:
            database.rollback()
            database.close()


def validate_narrative_anchors(
    records: list[dict],
    *,
    connection=None,
) -> list[dict]:
    """Return machine-readable resolution results for narrative golden rows."""
    own_connection = connection is None
    database = connection or connect()
    results: list[dict] = []
    try:
        if own_connection:
            database.execute("set transaction read only")
        for record in records:
            matches = _anchor_matches(
                database,
                record["anchor"],
                record["anchor_ticker"],
                record.get("anchor_section"),
                forms=record["forms"],
                accession=record.get("anchor_accession"),
            )
            issue = None
            if not matches:
                issue = "anchor resolved to zero chunks"
            elif len(matches) > HARD_MAX_MATCHES:
                issue = (
                    f"anchor resolved to {len(matches)} chunks; hard maximum is "
                    f"{HARD_MAX_MATCHES}")
            elif len(matches) > TARGET_MAX_MATCHES:
                issue = (
                    f"anchor resolved to {len(matches)} chunks; release target "
                    f"is at most {TARGET_MAX_MATCHES}")
            results.append({
                "id": record["id"],
                "ok": issue is None,
                "issue": issue,
                "match_count": len(matches),
                "chunk_ids": [row[0] for row in matches],
                "accessions": sorted({row[1] for row in matches}),
                "forms": sorted({row[2] for row in matches}),
                "sections": sorted({row[3] for row in matches
                                    if row[3] is not None}),
            })
    finally:
        if own_connection:
            database.rollback()
            database.close()
    return results


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true",
                        help="print machine-readable validation results")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    from eval.datasets import load_golden_sets

    records = load_golden_sets().narrative
    database = connect()
    try:
        database.execute("set transaction read only")
        results = validate_narrative_anchors(records, connection=database)
    finally:
        database.rollback()
        database.close()

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print("id       matches  accessions  status")
        for result in results:
            accessions = ",".join(result["accessions"]) or "-"
            status = "ok" if result["ok"] else result["issue"]
            print(
                f"{result['id']:<8} {result['match_count']:<8} "
                f"{accessions}  {status}")
        passed = sum(result["ok"] for result in results)
        print(f"\n{passed}/{len(results)} narrative anchors resolved")
    return 0 if all(result["ok"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
