"""Re-embed ingested filings after a parser, chunker, or header change.

Chunk ids change when a filing is re-chunked, and Tier 2 press-release facts
cite exact chunk ids and character offsets. The script therefore detaches those
citations first, re-ingests the filing (delete and rewrite its chunks, as
ingestion always has), and re-links each fact by locating its exact quote in
the new chunks. A quote that no longer sits inside one chunk is reported and
left detached rather than approximated.

Operator-only, and a preview by default:

    .venv/bin/python scripts/reembed.py --tickers AAPL,MSFT
    .venv/bin/python scripts/reembed.py --tickers AAPL,MSFT --apply
    .venv/bin/python scripts/reembed.py --all --apply --limit 50
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def match_quotes(detached: list[dict], chunks: list[tuple[int, str]]) -> tuple[list[dict], list[dict]]:
    """Assign each detached fact's exact quote to the new chunk that holds it.

    Pure so it can be tested without a database. Returns (relinked, unlinked);
    a relinked entry carries the new chunk id and exact offsets.
    """
    from fa.tier2 import locate_exact_quote

    relinked: list[dict] = []
    unlinked: list[dict] = []
    for fact in detached:
        placed = False
        for chunk_id, content in chunks:
            span = locate_exact_quote(content, fact["quote"])
            if span is not None:
                relinked.append({"id": fact["id"], "chunk_id": chunk_id,
                                 "start": span[0], "end": span[1]})
                placed = True
                break
        if not placed:
            unlinked.append(fact)
    return relinked, unlinked


def plan(conn, tickers: list[str] | None, limit: int | None) -> list[dict]:
    rows = conn.execute(
        """select f.accession, c.ticker, f.form, f.filing_date,
                  (select count(*) from pr_facts p
                    where p.accession = f.accession and p.source_chunk_id is not null)
           from filings f join companies c using (cik)
           where f.status = 'ingested' and (%s::text[] is null or c.ticker = any(%s))
           order by c.ticker, f.filing_date desc""",
        (tickers, tickers)).fetchall()
    planned = [{"accession": r[0], "ticker": r[1], "form": r[2],
                "filing_date": str(r[3]), "tier2_citations": int(r[4])} for r in rows]
    return planned[:limit] if limit else planned


def detach_tier2(conn, accession: str) -> list[dict]:
    rows = conn.execute(
        """select p.id, substring(ch.content from p.source_start + 1
                                  for p.source_end - p.source_start)
           from pr_facts p join chunks ch on ch.id = p.source_chunk_id
           where p.accession = %s and p.source_start is not null
             and p.source_end is not null""",
        (accession,)).fetchall()
    detached = [{"id": row[0], "quote": row[1]} for row in rows]
    conn.execute(
        """update pr_facts set source_chunk_id = null, source_start = null,
                               source_end = null
           where accession = %s""",
        (accession,))
    return detached


def relink_tier2(conn, accession: str, detached: list[dict]) -> tuple[int, int]:
    if not detached:
        return 0, 0
    chunks = conn.execute(
        "select id, content from chunks where accession = %s order by ordinal",
        (accession,)).fetchall()
    relinked, unlinked = match_quotes(detached, [(row[0], row[1]) for row in chunks])
    for item in relinked:
        conn.execute(
            """update pr_facts set source_chunk_id = %s, source_start = %s,
                                   source_end = %s
               where id = %s""",
            (item["chunk_id"], item["start"], item["end"], item["id"]))
    return len(relinked), len(unlinked)


def claim_for_reembed(conn, accession: str) -> bool:
    """Hold the same advisory lock the watcher takes, for an indexed filing.

    The watcher's claim is a compare-and-set on pending or failed rows; an
    indexed filing never qualifies. The re-embed holds only the lock, and
    only while the row is still 'ingested', so it can neither race a live
    ingestion nor be raced by one.
    """
    acquired = conn.execute(
        "select pg_try_advisory_lock(hashtextextended(%s, 0))", (accession,)
    ).fetchone()[0]
    if not acquired:
        return False
    status = conn.execute(
        "select status from filings where accession = %s", (accession,)).fetchone()
    if not status or status[0] != "ingested":
        conn.execute("select pg_advisory_unlock(hashtextextended(%s, 0))", (accession,))
        return False
    return True


def run(tickers: list[str] | None, *, apply: bool, limit: int | None) -> dict:
    from fa import ingest
    from fa.chunking import SectionAwareSplitter
    from fa.db import connect
    from fa.edgar_client import EdgarClient
    from fa.embeddings import get_embeddings
    from fa.ingestion_jobs import release_filing_claim

    conn = connect()
    try:
        planned = plan(conn, tickers, limit)
        summary = {"apply": apply, "filings": len(planned),
                   "tier2_citations": sum(p["tier2_citations"] for p in planned),
                   "reembedded": 0, "chunks": 0, "relinked": 0, "unlinked": 0,
                   "busy": [], "failed": []}
        if not apply:
            summary["plan"] = planned
            return summary
        client = EdgarClient()
        embedder = get_embeddings()
        splitter = SectionAwareSplitter()
        for item in planned:
            accession = item["accession"]
            if not claim_for_reembed(conn, accession):
                summary["busy"].append(accession)
                continue
            try:
                detached = detach_tier2(conn, accession)
                chunks = ingest.ingest_filing(conn, client, embedder, splitter, accession)
                relinked, unlinked = relink_tier2(conn, accession, detached)
                conn.commit()
                summary["reembedded"] += 1
                summary["chunks"] += chunks
                summary["relinked"] += relinked
                summary["unlinked"] += unlinked
                print(f"re-embedded {item['ticker']} {item['form']} {accession}: "
                      f"{chunks} chunks, tier 2 relinked {relinked}, unlinked {unlinked}")
            except Exception as error:
                conn.rollback()
                summary["failed"].append({"accession": accession, "error": str(error)[:200]})
                print(f"failed {accession}: {error}")
            finally:
                try:
                    release_filing_claim(conn, accession)
                except Exception:
                    pass
        return summary
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--tickers", help="comma-separated tickers to re-embed")
    scope.add_argument("--all", action="store_true", help="every ingested filing")
    parser.add_argument("--apply", action="store_true",
                        help="perform the re-embedding (default is a preview)")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)
    tickers = ([t.strip().upper() for t in args.tickers.split(",") if t.strip()]
               if args.tickers else None)
    summary = run(tickers, apply=args.apply, limit=args.limit)
    print(json.dumps(summary, indent=2, default=str))
    return 1 if summary.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
