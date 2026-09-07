"""Fixed topic keywords find source passages without models or exposure inference."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone

from api import runtime
from api.economic_mentions_schemas import EconomicMentionsOut
from api.services import documents
from api.services.calendar_cache import cached_calendar_read
from api.workspace_schemas import FilingSearchHit

TOPICS = {
    "rates": ('"interest rates" OR "borrowing costs" OR "Federal Reserve"', r"\binterest rates?\b|\bborrowing costs?\b|\bFederal Reserve\b"),
    "inflation": ('inflation OR "consumer prices"', r"\binflation\w*\b|\bconsumer prices?\b"),
    "consumer": ('"consumer spending" OR "consumer demand" OR "consumer confidence"', r"\bconsumer (?:spending|demand|confidence)\b"),
    "employment": ('unemployment OR employment OR "labor market" OR wages', r"\bunemployment\b|\bemployment\b|\blabor market\w*\b|\bwages?\b"),
    "manufacturing": ('manufacturing OR "industrial production" OR "supply chain"', r"\bmanufactur\w*\b|\bindustrial production\b|\bsupply chains?\b"),
    "gdp": ('"gross domestic product" OR "economic growth" OR recession', r"\bgross domestic product\b|\beconomic growth\b|\brecession\w*\b"),
}


def _read_mentions(topic: str, tickers: tuple[str, ...]) -> list[dict]:
    query, pattern = TOPICS[topic]
    with documents._connection() as connection:
        return documents._query(connection, """with company_scope as (
            select requested.ticker,co.cik,co.name as company from unnest(%s::text[]) requested(ticker)
            join companies co on co.cik=coalesce(
                (select ct.cik from company_tickers ct where ct.ticker=requested.ticker limit 1),
                (select c.cik from companies c where c.ticker=requested.ticker limit 1))
        ), selected_filings as (
            select co.*,f.accession,f.form,f.filing_date,f.report_date
            from company_scope co cross join (values ('10-K'),('10-Q')) family(form)
            join lateral(select accession,form,filing_date,report_date from filings
                where cik=co.cik and status='ingested' and form in(family.form,family.form||'/A')
                order by filing_date desc,accession desc limit 1) f on true
        ), matches as (
            select f.*,d.id as document_id,d.filename,d.doc_type,d.url,ch.id as chunk_id,
                ch.section_label,ch.section_title,left(ch.content,8000) as content,
                ts_rank_cd(ch.tsv,websearch_to_tsquery('english',%s),1) as score,
                row_number() over(partition by f.ticker order by f.filing_date desc,
                    ts_rank_cd(ch.tsv,websearch_to_tsquery('english',%s),1) desc,ch.id) as match_rank
            from selected_filings f join documents d using(accession) join chunks ch on ch.document_id=d.id
            where d.doc_type='primary' and ch.cik=f.cik and ch.tsv @@ websearch_to_tsquery('english',%s)
                and ch.content ~* %s and (ch.section_label in ('1A','7A','II-1A','I-3')
                    or ch.section_title ~* 'Risk Factors|Quantitative and Qualitative Disclosures About Market Risk')
        ) select * from matches where match_rank<=3 order by ticker,match_rank
        """, (list(tickers), query, query, query, pattern.replace(r"\b", r"\y")))


def mention(row: dict, pattern: str) -> FilingSearchHit | None:
    # The full-text index includes headers; insist the displayed passage itself
    # contains the topic wording before showing it as a mention.
    match = re.search(pattern, row["content"], re.I)
    if not match:
        return None
    start, end = max(0, match.start()-180), min(len(row["content"]), match.end()+430)
    excerpt = row["content"][start:end].strip()
    filing = {key: row[key] for key in ("ticker", "company", "cik", "accession", "form", "filing_date", "report_date")}
    document = {"id": row["document_id"], "filename": row["filename"], "doc_type": row["doc_type"], "url": row["url"]}
    return FilingSearchHit(filing=documents._identity(filing, document, synthetic=False), section_label=row["section_label"] or "ALL",
        section_title=row["section_title"] or "Indexed passage", chunk_id=row["chunk_id"], anchor=f"chunk-{row['chunk_id']}",
        snippet=excerpt, score=float(row["score"]))


@cached_calendar_read(lambda result: result.availability is runtime.Availability.HEALTHY, maxsize=64)
def _live(topic: str, tickers: tuple[str, ...]) -> EconomicMentionsOut:
    checked = datetime.now(timezone.utc)
    query, pattern = TOPICS[topic]
    try:
        rows = _read_mentions(topic, tickers)
    except runtime.DataUnavailable:
        return EconomicMentionsOut(topic=topic, tickers=list(tickers), query=query, source="SEC · indexed keyword matches", is_synthetic=False,
            availability=runtime.Availability.UNAVAILABLE, checked_at=checked, message="Indexed filing mentions could not be read. Please retry.",
            coverage_note="No company exposure is inferred when indexed passages are unavailable.")
    hits, counts = [], defaultdict(int)
    for row in rows:
        hit = mention(row, pattern)
        if hit:
            counts[hit.filing.ticker] += 1
            if counts[hit.filing.ticker] <= 2:
                hits.append(hit)
    return EconomicMentionsOut(topic=topic, tickers=list(tickers), query=query, mentions=hits,
        source="SEC · indexed keyword matches", is_synthetic=False, availability=runtime.Availability.HEALTHY, checked_at=checked,
        missing_tickers=sorted(set(tickers) - {hit.filing.ticker for hit in hits}), more_available=any(count > 2 for count in counts.values()),
        message="Keyword mentions identify wording in filings. They do not establish economic exposure, sensitivity, direction or materiality for this release.",
        coverage_note="Up to 2 passages per company from the latest indexed annual and quarterly filing versions, including amendments, restricted to risk-factor and market-risk sections. Fixed keywords may miss relevant wording, and indexed coverage may be incomplete. No model, provider or ingestion is called.")


def economic_mentions_view(topic: str, tickers: tuple[str, ...]) -> EconomicMentionsOut:
    if runtime.runtime_status().effective_mode is runtime.AppMode.DEMO:
        return EconomicMentionsOut(topic=topic, tickers=list(tickers), query=TOPICS[topic][0], source="DEMO · SYNTHETIC", is_synthetic=True,
            availability=runtime.Availability.UNAVAILABLE, checked_at=datetime(2026, 9, 6, 12, tzinfo=timezone.utc),
            message="The demo's example company associations are not verified filing-topic matches.",
            coverage_note="Indexed economic-topic mentions are a live-only source; no synthetic exposure becomes filing evidence.")
    return _live(topic, tickers)
