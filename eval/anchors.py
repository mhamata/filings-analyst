"""Anchor resolution (PRD 13.3): golden narrative questions reference a
verbatim phrase from the filing rather than a chunk id, because chunk ids
change on every re-ingest. The harness resolves anchors to current chunk ids
at run time. An anchor that resolves to zero chunks is itself a finding: the
parser dropped or mangled that passage.
"""
from __future__ import annotations

from fa.db import connect


def resolve_anchor(anchor: str, ticker: str | None = None,
                   section_label: str | None = None) -> list[int]:
    clauses = ["k.content ilike %s"]
    params: list = [f"%{anchor}%"]
    if ticker:
        clauses.append("c.ticker = %s")
        params.append(ticker.upper())
    if section_label:
        clauses.append("k.section_label = %s")
        params.append(section_label)
    conn = connect()
    try:
        rows = conn.execute(
            f"""select k.id from chunks k join companies c using (cik)
                where {' and '.join(clauses)} limit 50""", params).fetchall()
        return [row[0] for row in rows]
    finally:
        conn.close()
