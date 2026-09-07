"""Compare the existing engine's extracted risk headings without generating text.

The workspace keeps both accessions and every matched source chunk. Its counts
describe the engine's candidate headings, not all risks or a complete redline.
"""
from __future__ import annotations

import hashlib

from api import runtime
from api.change_schemas import ChangeCounts, ChangeHeading, ChangeRow, ChangesOut
from api.services import documents
from api.workspace_schemas import FilingIdentity
from fa import deltas
from fa.session_memory import similarity

MAX_CHUNKS = 2500
MAX_HEADINGS = 800
METHOD = (
    "Compares single-sentence risk-heading candidates extracted from indexed Item 1A passages. "
    "Matching uses word overlap: at least 85% is grouped as similar or unchanged, 50–85% as reworded. "
    "This is a heading comparison, not a complete redline; added or removed wording does not prove a risk appeared or disappeared."
)


def _live_pair(connection, ticker: str) -> list[FilingIdentity]:
    # Repeated filings for one fiscal period are not a year-over-year pair.
    rows = documents._query(connection, f"""
        select distinct on (f.report_date)
               co.ticker, co.name as company, co.cik, f.accession, f.form,
               f.filing_date, f.report_date, d.id as document_id, d.filename, d.doc_type, d.url
        from filings f join companies co on co.cik = f.cik
        join documents d on d.accession = f.accession and d.doc_type = 'primary'
        where f.cik = {documents._COMPANY_CIK} and f.form = '10-K'
          and f.status = 'ingested' and f.report_date is not null
        order by f.report_date desc, f.filing_date desc, f.accession desc, d.id asc limit 2
    """, (ticker, ticker))
    return [documents._identity(
        {key: row[key] for key in ("ticker", "company", "cik", "accession", "form", "filing_date", "report_date")},
        dict(id=row["document_id"], filename=row["filename"], doc_type=row["doc_type"], url=row["url"]),
        synthetic=False) for row in rows]


def _risk_chunks(connection, filing: FilingIdentity) -> list[dict]:
    return documents._query(connection, """
        select id, ordinal, header, content from chunks
        where document_id = %s and accession = %s and section_label = '1A'
        order by ordinal, id limit %s
    """, (filing.document_id, filing.accession, MAX_CHUNKS + 1))


def _selected_live_pair(connection, ticker: str, accession: str) -> list[FilingIdentity]:
    """An older reader selection cannot silently become the latest filing pair."""
    selected = documents._live_filing(connection, ticker, accession, None)
    if selected["form"] != "10-K" or selected.get("report_date") is None:
        raise LookupError("Select an indexed 10-K with a fiscal period to compare its risk headings.")
    primary = next((document for document in documents._live_documents(connection, accession)
                    if document["doc_type"] == "primary"), None)
    if primary is None:
        raise LookupError("The selected annual report has no indexed primary document.")
    pair = [documents._identity(selected, primary, synthetic=False)]
    rows = documents._query(connection, f"""
        select co.ticker, co.name as company, co.cik, f.accession, f.form,
               f.filing_date, f.report_date, d.id as document_id, d.filename, d.doc_type, d.url
        from filings f join companies co on co.cik = f.cik
        join documents d on d.accession = f.accession and d.doc_type = 'primary'
        where f.cik = {documents._COMPANY_CIK} and f.form = '10-K'
          and f.status = 'ingested' and f.report_date < %s and f.filing_date <= %s
        order by f.report_date desc, f.filing_date desc, f.accession desc, d.id asc limit 1
    """, (ticker, ticker, selected["report_date"], selected["filing_date"]))
    for row in rows:
        pair.append(documents._identity(
            {key: row[key] for key in ("ticker", "company", "cik", "accession", "form", "filing_date", "report_date")},
            dict(id=row["document_id"], filename=row["filename"], doc_type=row["doc_type"], url=row["url"]),
            synthetic=False))
    return pair


def _demo_pair(ticker: str, accession: str | None = None) -> tuple[list[FilingIdentity], list[list[dict]]]:
    sources = sorted((source for source in documents._demo_sources()
                      if source[0]["ticker"] == ticker and source[0]["form"] == "10-K"),
                     key=lambda source: source[0]["report_date"], reverse=True)
    if accession is not None:
        selected = next((source for source in sources if source[0]["accession"] == accession), None)
        if selected is None:
            raise LookupError("The selected annual report is unavailable for this company.")
        sources = [selected, *(source for source in sources
            if source[0]["report_date"] < selected[0]["report_date"]
            and source[0]["filing_date"] <= selected[0]["filing_date"])]
    sources = sources[:2]
    pair = [documents._identity(filing, document, synthetic=True) for filing, document, _text, _chunks in sources]
    chunks = [[chunk for chunk in values if chunk["section_label"] == "1A"]
              for _filing, _document, _text, values in sources]
    return pair, chunks


def _heading(heading: deltas.Heading, filing: FilingIdentity) -> ChangeHeading:
    return ChangeHeading(text=heading.text, accession=filing.accession,
                         document_id=filing.document_id, chunk_id=heading.chunk_id,
                         source_url=filing.source_url)


def _row(status: str, newest: deltas.Heading | None, older: deltas.Heading | None,
         latest: FilingIdentity, prior: FilingIdentity, score: float | None = None) -> ChangeRow:
    identity = f"{latest.accession}:{prior.accession}:{status}:{newest.text if newest else ''}:{older.text if older else ''}"
    return ChangeRow(id=hashlib.sha256(identity.encode()).hexdigest()[:16], status=status,
                     latest=_heading(newest, latest) if newest else None,
                     prior=_heading(older, prior) if older else None, similarity=score)


def _compare(latest: FilingIdentity, prior: FilingIdentity,
             newest: list[deltas.Heading], older: list[deltas.Heading]) -> tuple[list[ChangeRow], ChangeCounts]:
    added, removed, reworded, kept = deltas.compare(newest, older)
    rows = [_row("added", heading, None, latest, prior) for heading in added]
    rows.extend(_row("removed", None, heading, latest, prior) for heading in removed)
    rows.extend(_row("reworded", current, previous, latest, prior, score)
                for previous, current, score in reworded)
    excluded_latest = {id(heading) for heading in added} | {id(current) for _, current, _ in reworded}
    excluded_prior = {id(heading) for heading in removed} | {id(previous) for previous, _, _ in reworded}
    # compare() returns a count for retained headings. Recover only its retained
    # pairings from the remaining headings, preserving its greedy order/ties.
    remaining = [heading for heading in older if id(heading) not in excluded_prior]
    for current in newest:
        if id(current) in excluded_latest:
            continue
        best = max(range(len(remaining)), key=lambda index: similarity(current.normalized, remaining[index].normalized))
        previous = remaining.pop(best)
        score = similarity(current.normalized, previous.normalized)
        rows.append(_row("unchanged", current, previous, latest, prior, round(score, 3)))
    counts = ChangeCounts(added=len(added), removed=len(removed), reworded=len(reworded), unchanged=kept,
                          latest_headings=len(newest), prior_headings=len(older))
    return rows, counts


def changes_view(ticker: str, accession: str | None = None) -> ChangesOut:
    synthetic = runtime.runtime_status().effective_mode is runtime.AppMode.DEMO
    if synthetic:
        pair, chunk_sets = _demo_pair(ticker, accession) if accession else _demo_pair(ticker)
    else:
        runtime.require_live_backend("filing changes")
        with documents._connection() as connection:
            pair = _selected_live_pair(connection, ticker, accession) if accession else _live_pair(connection, ticker)
            chunk_sets = [_risk_chunks(connection, filing) for filing in pair]
    result = ChangesOut(ticker=ticker, latest=pair[0] if pair else None, prior=pair[1] if len(pair) > 1 else None,
        comparison_available=False, reason="insufficient_filings", counts=None, rows=[],
        source="DEMO · SYNTHETIC" if synthetic else "SEC · INDEXED HEADINGS", is_synthetic=synthetic,
        availability=runtime.Availability.DEGRADED, coverage="synthetic" if synthetic else "indexed_headings",
        message=("No earlier indexed annual fiscal period is available for this selected filing." if accession else
                 "Changes need two indexed 10-Ks for different fiscal periods."), method=METHOD)
    if len(pair) < 2:
        return result
    if any(len(chunks) > MAX_CHUNKS for chunks in chunk_sets):
        return result.model_copy(update={"reason": "limit_exceeded", "message": "This comparison exceeds the bounded passage limit. Open the two filings to review their risk factors."})
    if any(not chunks for chunks in chunk_sets):
        return result.model_copy(update={"reason": "missing_section", "message": "Item 1A passages are not indexed for both filings. No change counts can be inferred from missing text."})
    newest, older = [deltas.headings_of(chunks, filing.accession) for filing, chunks in zip(pair, chunk_sets)]
    if not newest or not older:
        return result.model_copy(update={"reason": "no_headings", "message": "The heading extractor could not identify comparable risk headings in both filings. Open their Item 1A text to review the wording."})
    if max(len(newest), len(older)) > MAX_HEADINGS:
        return result.model_copy(update={"reason": "limit_exceeded", "message": "This comparison exceeds the bounded heading limit. Open the two filings to review their risk factors."})
    rows, counts = _compare(pair[0], pair[1], newest, older)
    return result.model_copy(update={"comparison_available": True, "reason": "ready", "counts": counts, "rows": rows,
        "availability": runtime.Availability.HEALTHY,
        "message": ("Synthetic heading changes for demonstrating the workspace; not real SEC disclosures." if synthetic else
                    ("Compared the selected 10-K with the preceding indexed fiscal period filed by its filing date. " if accession else
                     "Compared the two latest indexed 10-K fiscal periods. ") +
                    "Counts describe extracted Item 1A heading candidates only; indexed text may be incomplete and intervening filings may be missing.")})
