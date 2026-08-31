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
from fa.config import settings
from fa.db import connect
from fa.edgar_client import EdgarClient
from fa.embeddings import get_embeddings
from fa.ingestion_jobs import (
    AttemptState,
    FilingAttempt,
    IngestionError,
    company_readiness,
    mark_filing_failed,
    release_filing_claim,
    try_claim_filing,
)
from fa.parse import html_to_text, split_items, split_press_release

log = logging.getLogger(__name__)

INGEST_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A", "8-K"}


def upsert_company(conn, cik: int, ticker: str, name: str,
                   fiscal_year_end: str | None) -> None:
    normalized_ticker = facts.normalize_ticker(ticker)
    conn.execute(
        """insert into companies (cik, ticker, name, fiscal_year_end)
           values (%s, %s, %s, %s)
           on conflict (cik) do update set name = excluded.name,
                                           fiscal_year_end = excluded.fiscal_year_end""",
        (cik, normalized_ticker, name, fiscal_year_end))
    conn.execute(
        """insert into company_tickers (ticker, cik, is_primary)
           values (
             %s,
             %s,
             (select ticker = %s from companies where cik = %s)
           )
           on conflict (ticker) do update set cik = excluded.cik,
                                              is_primary = excluded.is_primary""",
        (normalized_ticker, cik, normalized_ticker, cik),
    )


def register_filing(conn, cik: int, filing: dict) -> bool:
    """Durably stage one exact SEC filing record without overwriting history."""
    inserted = conn.execute(
        """insert into filings (accession, cik, form, filing_date, report_date,
                                items, primary_doc, acceptance_datetime)
           values (%s, %s, %s, %s, %s, %s, %s, %s)
           on conflict (accession) do nothing""",
        (filing["accession"], cik, filing["form"], filing["filing_date"],
         filing.get("report_date"), filing.get("items"), filing.get("primary_doc"),
         filing.get("acceptance_datetime")))
    if inserted.rowcount == 0 and filing.get("acceptance_datetime") is not None:
        # Rows created before freshness telemetry are backfilled only from the
        # exact SEC value; an existing timestamp is never overwritten.
        conn.execute(
            """update filings
               set acceptance_datetime = %s
               where accession = %s and acceptance_datetime is null""",
            (filing["acceptance_datetime"], filing["accession"]),
        )
    return inserted.rowcount > 0


def register_filings(conn, client: EdgarClient, cik: int, since: str) -> int:
    """Insert pending filing rows. Only earnings 8-Ks (Item 2.02) qualify."""
    registered = 0
    for filing in client.iter_filings(cik, INGEST_FORMS, since=since):
        if filing["form"] == "8-K" and "2.02" not in (filing["items"] or ""):
            continue
        registered += int(register_filing(conn, cik, filing))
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
    normalized_ticker = facts.normalize_ticker(ticker)
    client = EdgarClient()
    embedder = get_embeddings(api_key=api_key)
    splitter = SectionAwareSplitter()
    conn = connect()
    try:
        company = client.ticker_map()[normalized_ticker]
        submissions = client.submissions(company["cik"])
        upsert_company(conn, company["cik"], normalized_ticker, company["name"],
                       submissions.get("fiscalYearEnd"))
        registered = register_filings(conn, client, company["cik"], since)
        fact_rows = facts.load_companyfacts(conn, client, company["cik"])

        claimable = [r[0] for r in conn.execute(
            """select accession from filings
               where cik = %s
                 and (
                   status = 'pending'
                   or (status = 'failed'
                       and retryable
                       and attempt_count < %s
                       and (next_retry_at is null or next_retry_at <= now()))
                   or (status = 'processing'
                       and last_attempt_at < now() - interval '15 minutes')
                 )
               order by filing_date desc""",
            (company["cik"], settings.ingest_max_attempts)).fetchall()]
        if limit is not None:
            claimable = claimable[:limit]

        chunk_total = 0
        attempts: list[FilingAttempt] = []
        for accession in claimable:
            if not try_claim_filing(conn, accession):
                attempts.append(FilingAttempt(accession, AttemptState.BUSY))
                continue
            try:
                chunks = ingest_filing(conn, client, embedder, splitter, accession)
                chunk_total += chunks
                state = AttemptState.INGESTED if chunks else AttemptState.SKIPPED
                attempts.append(FilingAttempt(accession, state, chunks=chunks))
            except Exception as error:  # keep going; preserve retry eligibility
                conn.rollback()
                log.exception("failed %s", accession)
                structured_error = IngestionError.from_exception(error)
                mark_filing_failed(conn, accession, structured_error)
                attempts.append(
                    FilingAttempt(
                        accession,
                        AttemptState.FAILED,
                        error=structured_error,
                    )
                )
            finally:
                try:
                    release_filing_claim(conn, accession)
                except Exception:
                    # Closing the connection also releases session advisory
                    # locks; do not hide the ingestion outcome if an explicit
                    # unlock fails because the connection has already dropped.
                    log.warning("could not release ingestion claim for %s", accession,
                                exc_info=True)

        failures = sum(attempt.state is AttemptState.FAILED for attempt in attempts)
        ingested = sum(attempt.state is AttemptState.INGESTED for attempt in attempts)
        readiness = company_readiness(conn, company["cik"])
        return {"ticker": normalized_ticker, "filings_registered": registered,
                "filings_ingested": ingested, "failed": failures,
                "chunks": chunk_total, "fact_rows": fact_rows,
                "readiness": readiness.as_dict(),
                "attempts": [attempt.as_dict() for attempt in attempts]}
    finally:
        conn.close()
