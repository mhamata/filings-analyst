"""Ingestion: a ticker in, five tables filled. Plain Python, idempotent.

Idempotency is the load-bearing property (PRD Section 7): everything keys on
the accession number, chunks are deleted and rewritten per document, and fact
rows upsert with conflict-ignore, so re-running ingestion is always safe. That
is what makes lazy per-company ingestion and an hourly watcher possible.
"""
from __future__ import annotations

import logging

from langchain_core.embeddings import Embeddings
from pgvector import Vector

from fa import facts
from fa.chunking import SectionAwareSplitter, embedding_input
from fa.db import connect
from fa.edgar_client import EdgarClient
from fa.embeddings import get_embeddings
from fa.parse import html_to_text, split_items, split_press_release

log = logging.getLogger(__name__)

INGEST_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A", "8-K"}


def upsert_company(conn, cik: int, ticker: str, name: str,
                   fiscal_year_end: str | None) -> None:
    conn.execute(
        """insert into companies (cik, ticker, name, fiscal_year_end)
           values (%s, %s, %s, %s)
           on conflict (cik) do update set ticker = excluded.ticker,
                                           name = excluded.name""",
        (cik, ticker.upper(), name, fiscal_year_end))


def register_filings(conn, client: EdgarClient, cik: int, since: str) -> int:
    """Insert pending filing rows. Only earnings 8-Ks (Item 2.02) qualify."""
    registered = 0
    for filing in client.iter_filings(cik, INGEST_FORMS, since=since):
        if filing["form"] == "8-K" and "2.02" not in (filing["items"] or ""):
            continue
        conn.execute(
            """insert into filings (accession, cik, form, filing_date, report_date,
                                    items, primary_doc)
               values (%s, %s, %s, %s, %s, %s, %s) on conflict do nothing""",
            (filing["accession"], cik, filing["form"], filing["filing_date"],
             filing["report_date"], filing["items"], filing["primary_doc"]))
        registered += 1
    conn.commit()
    return registered


def ingest_filing(conn, client: EdgarClient, embedder: Embeddings,
                  splitter: SectionAwareSplitter, accession: str) -> int:
    """One filing end to end: fetch, parse, chunk, embed, store. Returns chunks."""
    row = conn.execute(
        """select f.cik, f.form, f.filing_date, f.report_date, f.primary_doc, c.name
           from filings f join companies c using (cik) where accession = %s""",
        (accession,)).fetchone()
    if row is None:
        raise ValueError(f"unknown accession {accession}; register filings first")
    cik, form, filing_date, report_date, primary_doc, company = row

    if form == "8-K":
        filename = client.find_press_release(cik, accession)
        doc_type = "ex99"
        if not filename:  # an earnings 8-K with no press release exhibit
            conn.execute("update filings set status = 'skipped' where accession = %s",
                         (accession,))
            conn.commit()
            return 0
    else:
        filename, doc_type = primary_doc, "primary"

    html = client.document(cik, accession, filename)
    text = html_to_text(html)
    sections = (split_press_release(text) if doc_type == "ex99"
                else split_items(text, form))

    document_id = conn.execute(
        """insert into documents (accession, filename, doc_type, url, char_len)
           values (%s, %s, %s, %s, %s)
           on conflict (accession, filename) do update set char_len = excluded.char_len
           returning id""",
        (accession, filename, doc_type,
         client.document_url(cik, accession, filename), len(text))).fetchone()[0]
    conn.execute("delete from chunks where document_id = %s", (document_id,))

    documents = splitter.split_filing(sections, company=company, form=form,
                                      report_date=str(report_date) if report_date else None,
                                      filing_date=str(filing_date))
    vectors = embedder.embed_documents([embedding_input(d) for d in documents])

    with conn.cursor() as cursor:
        cursor.executemany(
            """insert into chunks (document_id, accession, cik, form, report_date,
                                   filing_date, section_label, section_title, ordinal,
                                   parent_start, parent_end, header, content,
                                   token_count, embedding)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(document_id, accession, cik, form, report_date, filing_date,
              d.metadata["section_label"], d.metadata["section_title"],
              d.metadata["ordinal"], d.metadata["parent_start"],
              d.metadata["parent_end"], d.metadata["header"], d.page_content,
              d.metadata["token_count"], Vector(vector))
             for d, vector in zip(documents, vectors)])
    conn.execute(
        "update filings set status = 'ingested', ingested_at = now() where accession = %s",
        (accession,))
    conn.commit()
    log.info("ingested %s %s: %d sections, %d chunks", company, accession,
             len(sections), len(documents))
    return len(documents)


def ingest_ticker(ticker: str, since: str = "2024-01-01",
                  limit: int | None = None, api_key: str | None = None) -> dict:
    """The lazy-ingestion entry point: everything for one company, cached forever.

    api_key optionally carries a session-scoped BYOK key for the embedding
    calls; it is used for this run only and never stored.
    """
    client = EdgarClient()
    embedder = get_embeddings(api_key=api_key)
    splitter = SectionAwareSplitter()
    conn = connect()
    try:
        company = client.ticker_map()[ticker.upper()]
        submissions = client.submissions(company["cik"])
        upsert_company(conn, company["cik"], ticker, company["name"],
                       submissions.get("fiscalYearEnd"))
        registered = register_filings(conn, client, company["cik"], since)
        fact_rows = facts.load_companyfacts(conn, client, company["cik"])

        pending = [r[0] for r in conn.execute(
            """select accession from filings
               where cik = %s and status = 'pending' order by filing_date desc""",
            (company["cik"],)).fetchall()]
        if limit:
            pending = pending[:limit]

        chunk_total, failures = 0, 0
        for accession in pending:
            try:
                chunk_total += ingest_filing(conn, client, embedder, splitter, accession)
            except Exception:  # keep going; mark and move on (PRD 7.8)
                conn.rollback()
                log.exception("failed %s", accession)
                conn.execute("update filings set status = 'failed' where accession = %s",
                             (accession,))
                conn.commit()
                failures += 1
        return {"ticker": ticker.upper(), "filings_registered": registered,
                "filings_ingested": len(pending) - failures, "failed": failures,
                "chunks": chunk_total, "fact_rows": fact_rows}
    finally:
        conn.close()
