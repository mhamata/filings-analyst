"""Ingestion: a ticker in, five tables filled. Plain Python, idempotent.

Idempotency is the load-bearing property (PRD Section 7): everything keys on
the accession number, chunks are deleted and rewritten per document, and fact
rows upsert with conflict-ignore, so re-running ingestion is always safe. That
is what makes lazy per-company ingestion and an hourly watcher possible.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta

from urllib.parse import urlparse

from bs4 import BeautifulSoup
from langchain_core.embeddings import Embeddings
from pgvector import Vector

from fa import facts, ingest_backend
from fa.chunking import SectionAwareSplitter, embedding_input
from fa.config import settings
from fa.db import connect
from fa.edgar_client import EdgarClient
from fa.embeddings import get_embeddings
from fa.ingestion_jobs import (
    AttemptState,
    FilingAttempt,
    IngestionError,
    ProviderQuotaExhausted,
    company_readiness,
    is_provider_quota_exhausted,
    is_provider_access_denied,
    mark_filing_failed,
    mark_filing_skipped,
    release_filing_claim,
    try_claim_filing,
)
from fa.ingestion_budget import IngestionBudget, IngestionBudgetError, require_budget, validate_dispatch_provider
from fa.operations import advance_corpus_version
from fa.parse import html_to_text, split_items, split_press_release
from fa.public_ingestion import acquire_public_ingestion_lock, five_years_ago

log = logging.getLogger(__name__)

INGEST_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A", "8-K"}
PRESS_RELEASE_NOT_FOUND_ERROR_CODE = "PressReleaseExhibitNotFound"
PRESS_RELEASE_NOT_FOUND_ERROR_DETAIL = (
    "No indexable HTML earnings-release exhibit matched the SEC filing index"
)
DEFAULT_LOOKBACK_YEARS = 5


def default_ingestion_since() -> str:
    """Return the standard historical boundary for a complete corpus load."""
    return five_years_ago()


class IngestionIntegrityError(ValueError):
    """Provider or parser output cannot produce a complete filing index."""


def _validate_embedding_batch(
    documents: Sequence,
    vectors: Sequence[Sequence[float]],
) -> None:
    """Reject incomplete or malformed embeddings before any corpus mutation."""
    if not documents:
        raise IngestionIntegrityError("filing parser produced no indexable chunks")
    if len(vectors) != len(documents):
        raise IngestionIntegrityError(
            "embedding provider returned a different number of vectors than chunks"
        )
    for index, vector in enumerate(vectors):
        try:
            dimension = len(vector)
        except TypeError as error:
            raise IngestionIntegrityError(
                f"embedding {index} is not a vector"
            ) from error
        if dimension != settings.embed_dim:
            raise IngestionIntegrityError(
                f"embedding {index} has dimension {dimension}; "
                f"expected {settings.embed_dim}"
            )
        try:
            finite = all(math.isfinite(float(value)) for value in vector)
        except (TypeError, ValueError, OverflowError) as error:
            raise IngestionIntegrityError(
                f"embedding {index} contains a non-numeric value"
            ) from error
        if not finite:
            raise IngestionIntegrityError(
                f"embedding {index} contains a non-finite value"
            )


def website_domain(submissions: dict) -> str | None:
    """The company's own site from SEC submissions, as a bare domain. It
    becomes a credible web-background source for that company only."""
    raw = str(submissions.get("website")
              or submissions.get("investorWebsite") or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "https://" + raw
    host = (urlparse(raw).hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    return host or None


def upsert_company(conn, cik: int, ticker: str, name: str,
                   fiscal_year_end: str | None,
                   site_domain: str | None = None) -> None:
    normalized_ticker = facts.normalize_ticker(ticker)
    conn.execute(
        """insert into companies (cik, ticker, name, fiscal_year_end,
                                  website_domain)
           values (%s, %s, %s, %s, %s)
           on conflict (cik) do update set
               name = excluded.name,
               fiscal_year_end = excluded.fiscal_year_end,
               website_domain = coalesce(excluded.website_domain,
                                         companies.website_domain)""",
        (cik, normalized_ticker, name, fiscal_year_end, site_domain))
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


def _namespace(node, prefix: str) -> str | None:
    """Resolve the QName at its own element, including local namespace overrides."""
    for parent in (node, *node.parents):
        value = parent.attrs.get(f"xmlns:{prefix}") if getattr(parent, "attrs", None) else None
        if value is not None:
            return value
    return None


def _source_period_end(node) -> date | None:
    text = node.get_text(" ", strip=True)
    transform = node.get("format")
    if not transform:
        try:
            parsed = date.fromisoformat(text)
            return parsed if parsed.isoformat() == text else None
        except ValueError:
            return None
    prefix, _, name = transform.partition(":")
    namespace = _namespace(node, prefix)
    if not namespace or not re.fullmatch(r"https?://www\.xbrl\.org/inlineXBRL/transformation/\d{4}-\d{2}-\d{2}", namespace):
        return None
    formats = {"date-monthname-day-year-en": ("%B %d, %Y", "%b %d, %Y"),
               "datemonthdayyearen": ("%B %d, %Y", "%b %d, %Y"),
               "date-month-day-year": ("%m/%d/%Y", "%m-%d-%Y")}.get(name, ())
    for pattern in formats:
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            pass
    return None


def _fiscal_context_matches(context, cik: int, report_end: date) -> bool:
    # Dimensional or duplicate contexts cannot establish the issuer-wide report focus.
    if any(parent.name in {"del", "s", "strike"} for parent in (context, *context.parents)):
        return False
    tags = list(context.find_all(True))
    if any(tag.name.rsplit(":", 1)[-1] in {"segment", "scenario", "explicitmember", "typedmember"} for tag in tags):
        return False
    children = context.find_all(True, recursive=False)
    if sorted(tag.name for tag in children) != ["xbrli:entity", "xbrli:period"]:
        return False
    entity = next(tag for tag in children if tag.name == "xbrli:entity")
    period = next(tag for tag in children if tag.name == "xbrli:period")
    identifiers = entity.find_all(True, recursive=False)
    dates = period.find_all(True, recursive=False)
    if len(identifiers) != 1 or identifiers[0].name != "xbrli:identifier":
        return False
    if sorted(tag.name for tag in dates) not in (["xbrli:enddate", "xbrli:startdate"], ["xbrli:instant"]):
        return False
    identifier = identifiers[0]
    end = next(tag for tag in dates if tag.name in {"xbrli:enddate", "xbrli:instant"})
    for node in dates:
        try:
            parsed = date.fromisoformat(node.get_text(strip=True))
        except ValueError:
            return False
        if parsed.isoformat() != node.get_text(strip=True) or parsed > report_end:
            return False
    return (all(_namespace(tag, "xbrli") == "http://www.xbrl.org/2003/instance" for tag in (context, entity, period, identifier, *dates))
            and identifier.get("scheme") in {"http://www.sec.gov/CIK", "https://www.sec.gov/CIK"}
            and re.fullmatch(r"[0-9]{1,10}", identifier.get_text(strip=True)) is not None
            and int(identifier.get_text(strip=True)) == cik
            and end.get_text(strip=True) == report_end.isoformat())


def fiscal_label_for(form: str, report_date, fiscal_year_end: str | None = None,
                     *, source_html: str | None = None, cik: int | None = None) -> str | None:
    """Name only a fiscal focus explicitly bound to this filing's source context.

    The old fiscal_year_end parameter is retained for call compatibility, but
    month arithmetic cannot prove the issuer's year convention. Missing proof
    leaves the existing chunk header's exact report end visible without a FY.
    """
    if (form not in {"10-K", "10-K/A", "10-Q", "10-Q/A"} or not source_html
            or type(cik) is not int or not 0 < cik < 10_000_000_000):
        return None
    try:
        report_end = date.fromisoformat(str(report_date))
    except (TypeError, ValueError):
        return None
    if str(report_date) != report_end.isoformat():
        return None
    soup = BeautifulSoup(source_html, "html.parser")
    contexts = {}
    for context in soup.find_all("xbrli:context"):
        contexts.setdefault(context.get("id"), []).append(context)
    fields = {"DocumentFiscalYearFocus", "DocumentFiscalPeriodFocus", "DocumentPeriodEndDate", "DocumentType"}
    grouped = {}
    for node in soup.find_all(attrs={"name": True}):
        prefix, _, field = node["name"].partition(":")
        if field not in fields:
            continue
        namespace = _namespace(node, prefix)
        if not namespace or not re.fullmatch(r"https?://xbrl\.sec\.gov/dei/\d{4}(?:-\d{2}-\d{2})?", namespace):
            continue
        context_id = node.get("contextref")
        matches = contexts.get(context_id, [])
        if len(matches) != 1 or not _fiscal_context_matches(matches[0], cik, report_end):
            continue
        values = grouped.setdefault(context_id, {})
        inline_prefix, _, inline_name = node.name.partition(":")
        valid = (inline_name == "nonnumeric"
                 and _namespace(node, inline_prefix) in {"http://www.xbrl.org/2013/inlineXBRL", "http://www.xbrl.org/2008/inlineXBRL"}
                 and not any(key in node.attrs for key in ("continuedat", "xsi:nil", "escape"))
                 and not any(child.name.rsplit(":", 1)[-1] in {"exclude", "nonnumeric", "nonfraction"} for child in node.find_all(True))
                 and not any(parent.name in {"del", "s", "strike"} for parent in (node, *node.parents)))
        value = (_source_period_end(node) if field == "DocumentPeriodEndDate" else node.get_text(" ", strip=True)) if valid else None
        if field != "DocumentPeriodEndDate" and node.get("format"):
            value = None
        values.setdefault(field, set()).add(value)
    labels = set()
    for values in grouped.values():
        if set(values) != fields or any(len(value) != 1 or None in value for value in values.values()):
            return None
        year, focus, end, source_form = (next(iter(values[field])) for field in (
            "DocumentFiscalYearFocus", "DocumentFiscalPeriodFocus", "DocumentPeriodEndDate", "DocumentType"))
        if (not re.fullmatch(r"[0-9]{4}", year) or not 1900 <= int(year) <= 2200
                or end != report_end or source_form != form
                or focus not in ({"FY"} if form.startswith("10-K") else {"Q1", "Q2", "Q3"})):
            return None
        labels.add(f"FY{year}" if focus == "FY" else f"{focus} FY{year}")
    return next(iter(labels)) if len(labels) == 1 else None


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


def register_filings(conn, client: EdgarClient, cik: int, since: str, *,
                     allow_automatic_retry: bool = True) -> int:
    """Insert pending filing rows. Only earnings 8-Ks (Item 2.02) qualify."""
    registered_accessions: list[str] = []
    for filing in ingest_backend.iter_filings(client, cik, INGEST_FORMS, since):
        if filing["form"] == "8-K" and "2.02" not in (filing["items"] or ""):
            continue
        if register_filing(conn, cik, filing):
            registered_accessions.append(filing["accession"])
    if registered_accessions:
        corpus_version = advance_corpus_version(
            conn,
            "SEC filing registration",
            {"cik": cik, "filings_registered": len(registered_accessions)},
        )
        conn.execute(
            """update filings set corpus_version_id = %s
               where accession = any(%s)""",
            (corpus_version, registered_accessions),
        )
        if not allow_automatic_retry:
            # New manual registrations cannot become an unattended spend queue
            # if the reviewed run stops before reaching them. This is in the
            # registration transaction; existing rows are never reactivated.
            conn.execute("update filings set retryable = false, next_retry_at = null where accession = any(%s)",
                         (registered_accessions,))
    conn.commit()
    return len(registered_accessions)


def ingest_filing(conn, client: EdgarClient, embedder: Embeddings,
                  splitter: SectionAwareSplitter, accession: str, *,
                  budget: IngestionBudget | None = None,
                  allow_automatic_retry: bool = True) -> int:
    """One filing end to end: fetch, parse, chunk, embed, store. Returns chunks."""
    budget = require_budget(budget, model=settings.embed_model, provider=settings.embed_provider)
    row = conn.execute(
        """select f.cik, f.form, f.filing_date, f.report_date, f.primary_doc, c.name,
                  c.fiscal_year_end
           from filings f join companies c using (cik) where accession = %s""",
        (accession,)).fetchone()
    if row is None:
        raise ValueError(f"unknown accession {accession}; register filings first")
    cik, form, filing_date, report_date, primary_doc, company, *extra = row
    fiscal_year_end = extra[0] if extra else None

    if form == "8-K":
        filename = ingest_backend.find_press_release(client, cik, accession)
        doc_type = "ex99"
        if not filename:  # an earnings 8-K with no press release exhibit
            mark_filing_skipped(
                conn,
                accession,
                error_code=PRESS_RELEASE_NOT_FOUND_ERROR_CODE,
                error_detail=PRESS_RELEASE_NOT_FOUND_ERROR_DETAIL,
                allow_automatic_retry=allow_automatic_retry,
            )
            return 0
    else:
        filename, doc_type = primary_doc, "primary"

    html = client.document(cik, accession, filename)
    # FA_INGEST selects each stage's engine (fa/ingest_backend.py); python by default.
    stage_source = {"cik": cik, "accession": accession, "filename": filename, "form": form}
    text = ingest_backend.html_to_text(html, python=html_to_text, source=stage_source)
    sections = ingest_backend.split_sections(text, doc_type, form, split_items=split_items,
                                             split_press_release=split_press_release, source=stage_source)

    documents = ingest_backend.split_filing(
        splitter, sections, company=company, form=form,
        report_date=str(report_date) if report_date else None,
        filing_date=str(filing_date),
        fiscal_label=ingest_backend.fiscal_label(form, report_date, fiscal_year_end, source_html=html, cik=cik,
                                                 python=fiscal_label_for, source=stage_source),
        source=stage_source)
    if not documents:
        raise IngestionIntegrityError("filing parser produced no indexable chunks")
    embedding_texts = [embedding_input(d) for d in documents]
    validate_dispatch_provider(embedder, budget)
    budget.reserve(embedding_texts)
    vectors = embedder.embed_documents(embedding_texts)
    _validate_embedding_batch(documents, vectors)
    source_bytes = html if isinstance(html, bytes) else str(html).encode("utf-8")
    content_hash = hashlib.sha256(source_bytes).hexdigest()
    corpus_version = advance_corpus_version(
        conn,
        "SEC filing text ingestion",
        {"accession": accession, "chunks": len(documents)},
    )

    document_id = conn.execute(
        """insert into documents
               (accession, filename, doc_type, url, char_len,
                content_sha256, corpus_version_id)
           values (%s, %s, %s, %s, %s, %s, %s)
           on conflict (accession, filename) do update
             set char_len = excluded.char_len,
                 content_sha256 = excluded.content_sha256,
                 corpus_version_id = excluded.corpus_version_id
           returning id""",
        (accession, filename, doc_type,
         client.document_url(cik, accession, filename), len(text),
         content_hash, corpus_version)).fetchone()[0]
    conn.execute("delete from chunks where document_id = %s", (document_id,))

    with conn.cursor() as cursor:
        cursor.executemany(
            """insert into chunks (document_id, accession, cik, form, report_date,
                                   filing_date, section_label, section_title, ordinal,
                                   parent_start, parent_end, header, content,
                                   token_count, embedding, corpus_version_id)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(document_id, accession, cik, form, report_date, filing_date,
              d.metadata["section_label"], d.metadata["section_title"],
              d.metadata["ordinal"], d.metadata["parent_start"],
              d.metadata["parent_end"], d.metadata["header"], d.page_content,
              d.metadata["token_count"], Vector(vector), corpus_version)
             for d, vector in zip(documents, vectors)])
    conn.execute(
        """update filings
           set status = 'ingested', ingested_at = now(),
               content_sha256 = %s, corpus_version_id = %s
           where accession = %s""",
        (content_hash, corpus_version, accession),
    )
    conn.commit()
    log.info("ingested %s %s: %d sections, %d chunks", company, accession,
             len(sections), len(documents))
    return len(documents)


def ingest_ticker(ticker: str, since: str | None = None,
                  limit: int | None = None, api_key: str | None = None, *,
                  budget: IngestionBudget | None = None, public_run: bool = False,
                  progress: Callable[[str, str], None] | None = None) -> dict:
    """The lazy-ingestion entry point: everything for one company, cached forever.

    api_key optionally carries a session-scoped BYOK key for the embedding
    calls; it is used for this run only and never stored.
    """
    budget = require_budget(budget, model=settings.embed_model, provider=settings.embed_provider)
    normalized_ticker = facts.normalize_ticker(ticker)
    since = since or default_ingestion_since()
    client = EdgarClient()
    report = progress or (lambda label, detail: None)
    # SDK retries would dispatch work outside the pre-call reservation. A
    # later explicit retry must reserve again against the same run budget.
    embedder = get_embeddings(api_key=api_key, max_retries=0)
    splitter = SectionAwareSplitter()
    conn = connect()
    try:
        if public_run:
            acquire_public_ingestion_lock(conn)
        report("Discovering filings", f"Supported filings filed since {since}; earnings Item 2.02 for 8-Ks.")
        company = client.ticker_map()[normalized_ticker]
        submissions = client.submissions(company["cik"])
        upsert_company(conn, company["cik"], normalized_ticker, company["name"],
                       submissions.get("fiscalYearEnd"),
                       site_domain=website_domain(submissions))
        registered = register_filings(conn, client, company["cik"], since,
                                      **({"allow_automatic_retry": False} if public_run else {}))
        report("Loading financial facts", "Loading the available SEC companyfacts record; this is separate from filing-text coverage.")
        fact_rows = facts.load_companyfacts(conn, client, company["cik"])

        claimable = [r[0] for r in conn.execute(
            """select accession from filings
               where cik = %s and filing_date >= %s
                 and (
                   status = 'pending'
                   or ((status = 'failed'
                        or (status = 'skipped' and form = '8-K'))
                       and retryable
                       and attempt_count < %s
                       and (next_retry_at is null or next_retry_at <= now()))
                   or (status = 'processing'
                       and last_attempt_at < now() - interval '15 minutes')
                 )
               order by filing_date desc""",
            (company["cik"], since, settings.ingest_max_attempts)).fetchall()]
        if public_run:
            # Imported terminal registrations remain stopped for unattended
            # workers. A reviewed click selects them once without reactivating
            # the queue or overwriting any existing indexed source evidence.
            claimable = [r[0] for r in conn.execute(
                """select accession from filings f where cik = %s and filing_date >= %s
                     and (form in ('10-K','10-K/A','10-Q','10-Q/A')
                          or (form = '8-K' and items like '%%2.02%%'))
                     and not exists (select 1 from chunks ch where ch.accession = f.accession)
                     and ((status in ('pending','failed','skipped')
                           and (next_retry_at is null or next_retry_at <= now()))
                          or (status = 'processing'
                              and last_attempt_at < now() - interval '15 minutes'))
                   order by filing_date desc, accession""",
                (company["cik"], since)).fetchall()]
        candidate_count = len(claimable)
        if limit is not None:
            claimable = claimable[:limit]

        stopped_reason = "filing_limit" if len(claimable) < candidate_count else None
        chunk_total = 0
        attempts: list[FilingAttempt] = []
        for position, accession in enumerate(claimable, 1):
            report(f"Indexing filing {position} of {len(claimable)}", accession)
            claim_options = {"manual_scope": (company["cik"], since), "allow_automatic_retry": False} if public_run else {}
            if not try_claim_filing(conn, accession, **claim_options):
                attempts.append(FilingAttempt(accession, AttemptState.BUSY))
                continue
            try:
                chunks = ingest_filing(conn, client, embedder, splitter, accession, budget=budget,
                                       **({"allow_automatic_retry": False} if public_run else {}))
                chunk_total += chunks
                state = AttemptState.INGESTED if chunks else AttemptState.SKIPPED
                attempts.append(FilingAttempt(accession, state, chunks=chunks))
            except Exception as error:
                conn.rollback()
                structured_error = IngestionError.from_exception(error)
                mark_filing_failed(conn, accession, structured_error,
                                   **({"allow_automatic_retry": False} if public_run else {}))
                if public_run and (isinstance(error, IngestionBudgetError) or is_provider_quota_exhausted(error) or is_provider_access_denied(error)):
                    attempts.append(FilingAttempt(accession, AttemptState.FAILED, error=structured_error))
                    stopped_reason = ("embedding_budget" if isinstance(error, IngestionBudgetError)
                                      else "provider_access" if is_provider_access_denied(error) else "provider_quota")
                    break
                if isinstance(error, IngestionBudgetError):
                    raise error from None
                if is_provider_quota_exhausted(error):
                    # Stop before claiming other filings: their retry budgets
                    # cannot repair an account-wide provider quota block.
                    log.error("filing ingestion stopped accession=%s error_code=%s",
                              accession, structured_error.error_type)
                    raise ProviderQuotaExhausted() from None
                log.exception("failed %s", accession)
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
        coverage = public_scope_coverage(conn, company["cik"], since) if public_run else {}
        # The FA_INGEST shadow counters so far (one log line; nothing outside python mode is logged).
        ingest_backend.log_summary({"ticker": normalized_ticker})
        return {"ticker": normalized_ticker, "filings_registered": registered,
                "filings_ingested": ingested, "failed": failures,
                "chunks": chunk_total, "fact_rows": fact_rows,
                "readiness": readiness.as_dict(),
                "attempts": [attempt.as_dict() for attempt in attempts],
                "embedding_budget": budget.summary(),
                "since_date": since, "stopped_reason": stopped_reason,
                "remaining_filings": candidate_count - sum(a.state is not AttemptState.BUSY for a in attempts),
                **coverage}
    finally:
        conn.close()


def public_scope_coverage(conn, cik: int, since: str) -> dict:
    """Observed indexed text coverage, not a claim about all SEC publications.

    A status alone is insufficient. A failed registration with existing text
    stays a gap requiring operator review instead of replacing citation IDs.
    """
    total, indexed, protected = conn.execute(
        """select count(*),
                  count(*) filter (where status = 'ingested' and has_chunks),
                  count(*) filter (where status <> 'ingested' and has_chunks)
           from (select f.status, exists (
                     select 1 from chunks ch where ch.accession = f.accession) as has_chunks
                 from filings f where cik = %s and filing_date >= %s
                   and (form in ('10-K','10-K/A','10-Q','10-Q/A')
                        or (form = '8-K' and items like '%%2.02%%'))) scoped""",
        (cik, since)).fetchone()
    return {"scoped_filings": total, "indexed_filings": indexed,
            "scope_gaps": total - indexed, "protected_filings": protected}
