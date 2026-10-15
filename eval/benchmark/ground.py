"""Read-only corpus inventory that grounds the graded benchmark task set.

    python -m eval.benchmark.ground --out eval/benchmark/corpus-grounding-v1.json

Reads the local corpus (``DATABASE_URL``; read-only session, no writes, no
model calls, no network beyond the database). For each benchmark issuer it
records what the corpus actually holds: fiscal year end, the latest annual and
quarterly filings with their status, whether their text is indexed (chunk
counts by section), a handful of XBRL concepts that decide industry and
definition handling, and cases where the same concept and period carry
different values in different filings (restatement or recast candidates).

The output is evidence for *where to look*, not an expected answer. A task's
expected answer still needs a person to verify it against the filing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import psycopg

ISSUERS = [
    # non-calendar fiscal years and 52/53-week calendars
    "AAPL", "MSFT", "NVDA", "LULU", "COST", "MU", "STX", "HPE", "DHI", "HD", "LOW",
    "WMT", "NKE", "FDX", "DE", "JNJ", "TGT",
    # banks
    "JPM", "GS", "FITB", "RF", "SYF", "TFC",
    # utilities
    "DTE", "XEL", "AWK", "PCG", "NEE",
    # REITs
    "O", "PLD", "SPG", "AMT", "VMRK",
    # insurers
    "MET", "PRU", "PGR", "TRV", "CB",
    # recasts, calendar changes and acquired-company filings
    "GPN", "KMB", "GE", "CVS", "FERG", "AMCR",
    # issuer-extension revenue and other matrix issuers
    "XOM", "APA", "TSLA", "F", "GOLD", "HOOD",
]

CONCEPTS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RegulatedAndUnregulatedOperatingRevenue",
    "OperatingLeaseLeaseIncome",
    "InterestIncomeExpenseNet",
    "NoninterestIncome",
    "PremiumsEarnedNet",
    "NetIncomeLoss",
    "NetCashProvidedByUsedInOperatingActivities",
    "EarningsPerShareDiluted",
]


def database_url() -> str:
    """DATABASE_URL from the environment, else from the main checkout's .env."""
    url = os.environ.get("DATABASE_URL", "")
    if url:
        return url
    env_path = Path(os.environ.get("FA_MAIN_ENV", "/Users/zazu/Desktop/Projects/Stock Filing app/.env"))
    match = re.search(r"^DATABASE_URL=(.*)$", env_path.read_text(), re.M)
    if not match:
        raise SystemExit("DATABASE_URL not found")
    return match.group(1).strip().strip("'\"")


def latest_filing(conn, cik: str, forms: tuple[str, ...]) -> dict | None:
    row = conn.execute(
        """select accession, form, report_date, filing_date, status
             from filings where cik = %s and form = any(%s) and status = 'ingested'
            order by report_date desc nulls last, filing_date desc limit 1""",
        (cik, list(forms))).fetchone()
    if row is None:
        row = conn.execute(
            """select accession, form, report_date, filing_date, status
                 from filings where cik = %s and form = any(%s)
                order by report_date desc nulls last, filing_date desc limit 1""",
            (cik, list(forms))).fetchone()
    if row is None:
        return None
    accession, form, report_date, filing_date, status = row
    sections = dict(conn.execute(
        "select coalesce(section_label, '?'), count(*) from chunks where accession = %s group by 1",
        (accession,)).fetchall())
    return {
        "accession": accession, "form": form,
        "report_date": report_date.isoformat() if report_date else None,
        "filing_date": filing_date.isoformat() if filing_date else None,
        "status": status, "chunk_sections": dict(sorted(sections.items())),
        "chunk_count": sum(sections.values()),
    }


def issuer_inventory(conn, ticker: str) -> dict:
    row = conn.execute("select cik, name, fiscal_year_end from companies where ticker = %s",
                       (ticker,)).fetchone()
    if row is None:
        return {"ticker": ticker, "present": False}
    cik, name, fye = row
    status = dict(conn.execute(
        "select form || ':' || status, count(*) from filings where cik = %s group by 1", (cik,)).fetchall())
    annual_dates = [r[0].isoformat() for r in conn.execute(
        """select distinct report_date from filings where cik = %s and form = '10-K'
            and report_date is not null order by 1 desc limit 4""", (cik,)).fetchall()]
    concepts = {}
    for concept in CONCEPTS:
        hit = conn.execute(
            """select max(end_date), count(*) from facts where cik = %s and concept = %s
                 and form in ('10-K', '10-Q')""", (cik, concept)).fetchone()
        if hit and hit[1]:
            concepts[concept] = {"latest_end": hit[0].isoformat(), "rows": hit[1]}
    differing = conn.execute(
        """select concept, start_date, end_date, count(distinct val), array_agg(distinct accession)
             from facts
            where cik = %s and concept = any(%s) and form in ('10-K', '10-Q', '10-K/A', '8-K')
              and start_date is not null
            group by concept, start_date, end_date having count(distinct val) > 1
            order by end_date desc limit 5""",
        (cik, ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "NetIncomeLoss",
               "NetCashProvidedByUsedInOperatingActivities"])).fetchall()
    return {
        "ticker": ticker, "present": True, "cik": cik, "name": name, "fiscal_year_end": fye,
        "filing_status_counts": dict(sorted(status.items())),
        "annual_report_dates": annual_dates,
        "latest_10k": latest_filing(conn, cik, ("10-K",)),
        "latest_10q": latest_filing(conn, cik, ("10-Q",)),
        "concepts": concepts,
        "differing_values": [
            {"concept": c, "start": s.isoformat(), "end": e.isoformat(), "distinct_values": n,
             "accessions": sorted(a)} for c, s, e, n, a in differing],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    with psycopg.connect(database_url()) as conn:
        conn.read_only = True
        version = conn.execute(
            "select id, created_at from corpus_versions order by created_at desc limit 1").fetchone()
        result = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": "local read-only corpus copy (filings-analyst-db, 127.0.0.1:5433)",
            "latest_corpus_version": {"id": str(version[0]), "created_at": version[1].isoformat()} if version else None,
            "issuers": [issuer_inventory(conn, t) for t in ISSUERS],
        }
    Path(args.out).write_text(json.dumps(result, indent=1, default=str) + "\n")
    present = sum(1 for i in result["issuers"] if i["present"])
    print(f"wrote {args.out}: {present}/{len(ISSUERS)} issuers present")


if __name__ == "__main__":
    main()
