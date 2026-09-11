"""Read existing filing sources and indexed passages without network or writes.

The SEC client cache reader can adopt/quarantine files, so this service reads
and verifies the same cache format directly. A missing or corrupt source falls
back to explicitly partial indexed passages, never another filing.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import psycopg
from cachetools import LRUCache

from api import runtime
from api.workspace_schemas import (DocumentBlock, DocumentChoice, DocumentCoverage,
                                   DocumentFindMatch, DocumentFindOut, DocumentOut, DocumentSection, FilingIdentity,
                                   FilingSearchHit, FilingSearchOut)
from fa import db, demo_data, parse
from fa.config import settings
from fa.present.safety import SEC_HOSTS, safe_https_url

MAX_SOURCE_BYTES = 32 * 1024 * 1024
MAX_INDEXED_CHUNKS = 10000
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,11}$")


def valid_ticker(value: str) -> bool:
    return bool(_TICKER.fullmatch(value))


@contextmanager
def _connection():
    """Use the existing pool, force a bounded read-only transaction, then return it."""
    connection = None
    try:
        connection = db.connect()
        connection.execute("set transaction read only")
        connection.execute("set local statement_timeout = '5000ms'")
        yield connection
    except (psycopg.Error, OSError, RuntimeError) as error:
        raise runtime.DataUnavailable(
            "filing reader", "Indexed filing data is unavailable. Please retry.") from error
    finally:
        if connection is not None:
            try:
                connection.rollback()
            finally:
                connection.close()


def _query(connection, sql: str, parameters: tuple | list = ()) -> list[dict]:
    cursor = connection.execute(sql, parameters)
    rows = cursor.fetchall()
    if not rows:
        return []
    if isinstance(rows[0], dict):
        return rows
    names = [column.name for column in cursor.description]
    return [dict(zip(names, row)) for row in rows]


_COMPANY_CIK = """coalesce(
    (select ct.cik from company_tickers ct where ct.ticker = %s limit 1),
    (select co.cik from companies co where co.ticker = %s limit 1))"""


def _live_filing(connection, ticker: str, accession: str | None, form: str | None) -> dict:
    clause = "f.accession = %s" if accession is not None else "f.form = %s"
    rows = _query(connection, f"""
        select c.ticker, c.name as company, c.cik, f.accession, f.form,
               f.filing_date, f.report_date
        from filings f join companies c on c.cik = f.cik
        where f.cik = {_COMPANY_CIK} and {clause} and f.status = 'ingested'
          and exists (select 1 from documents d where d.accession = f.accession)
        order by f.filing_date desc, f.accession desc limit 1
    """, (ticker, ticker, accession if accession is not None else (form or "10-K")))
    if not rows:
        raise LookupError("That indexed filing is not available for this company.")
    return rows[0]


def _live_documents(connection, accession: str) -> list[dict]:
    return _query(connection, """
        select id, filename, doc_type, url, content_sha256, char_len
        from documents where accession = %s
        order by case when doc_type = 'primary' then 0 else 1 end, id
    """, (accession,))


def _live_chunks(connection, document_id: int) -> list[dict]:
    return _query(connection, """
        select id, section_label, section_title, ordinal, content
        from chunks where document_id = %s order by ordinal, id limit %s
    """, (document_id, MAX_INDEXED_CHUNKS + 1))


# Parsing a filing's HTML is the reader's whole cost (about 2 to 3 seconds for a
# 10-K), so verified text is kept per URL, recorded digest and cache-file
# identity. A rewritten cache or metadata file changes the key and is re-read.
_SOURCE_TEXTS: LRUCache = LRUCache(maxsize=48)
_SOURCE_TEXTS_GUARD = threading.Lock()


def clear_caches() -> None:
    """Forget parsed source texts (tests and operator tooling)."""
    with _SOURCE_TEXTS_GUARD:
        _SOURCE_TEXTS.clear()


def _file_identity(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _source_text(document: dict) -> str | None:
    """Only an integrity-checked local source can be called a full source."""
    url = safe_https_url(document.get("url"), expected_hosts=SEC_HOSTS)
    if not url:
        return None
    cache = Path(settings.cache_dir) / hashlib.sha256(url.encode()).hexdigest()
    metadata_path = cache.with_name(f"{cache.name}.meta.json")
    expected = document.get("content_sha256")
    key = (url, expected, _file_identity(cache), _file_identity(metadata_path))
    with _SOURCE_TEXTS_GUARD:
        if key in _SOURCE_TEXTS:
            return _SOURCE_TEXTS[key]
    text = _read_source_text(document, url, cache, metadata_path)
    if text is not None and expected:
        with _SOURCE_TEXTS_GUARD:
            _SOURCE_TEXTS[key] = text
    return text


def _read_source_text(document: dict, url: str, cache: Path, metadata_path: Path) -> str | None:
    try:
        if cache.stat().st_size > MAX_SOURCE_BYTES:
            return None
        with cache.open("rb") as stream:
            raw = stream.read(MAX_SOURCE_BYTES + 1)
        if not raw or len(raw) > MAX_SOURCE_BYTES:
            return None
        html = raw.decode("utf-8", errors="replace")
        expected = document.get("content_sha256")
        if expected and hashlib.sha256(html.encode("utf-8")).hexdigest() != expected:
            return None
        if metadata_path.exists():
            if metadata_path.stat().st_size > 65536:
                return None
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if (not isinstance(metadata, dict) or metadata.get("url") != url
                    or metadata.get("status") != 200
                    or metadata.get("sha256") != hashlib.sha256(raw).hexdigest()):
                return None
        elif not expected:
            # Legacy bytes with no digest cannot establish completeness/identity.
            return None
        return parse.html_to_text(html) or None
    except (OSError, UnicodeError, ValueError, TypeError):
        return None


def _identity(filing: dict, document: dict, *, synthetic: bool) -> FilingIdentity:
    return FilingIdentity(**filing, document_id=document["id"], filename=document["filename"],
                          doc_type=document["doc_type"], source_url=None if synthetic else
                          safe_https_url(document.get("url"), expected_hosts=SEC_HOSTS))


def _block(document_id: int, section: str, ordinal: int, text: str,
           *, chunk_ids: list[int] | None = None) -> DocumentBlock:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    is_table = bool(lines) and all(" | " in line for line in lines)
    heading = len(lines) == 1 and len(text) < 140 and (
        bool(parse.ITEM_RE.match(text)) or text.isupper())
    digest = hashlib.sha256(f"{section}\n{text}".encode()).hexdigest()[:12]
    return DocumentBlock(
        id=f"document-{document_id}-{ordinal}-{digest}",
        kind="table" if is_table else "heading" if heading else "paragraph",
        text=text,
        table_rows=[[cell.strip() for cell in line.split(" | ")] for line in lines] if is_table else [],
        chunk_ids=chunk_ids or [],
    )


def _text_blocks(document_id: int, label: str, text: str) -> list[DocumentBlock]:
    """Preserve text order and separate contiguous normalized table rows."""
    parts: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        run: list[str] = []
        table = None
        for line in paragraph.splitlines():
            is_table = " | " in line
            if run and is_table != table:
                parts.append("\n".join(run))
                run = []
            run.append(line)
            table = is_table
        if run:
            parts.append("\n".join(run))
    return [_block(document_id, label, index, part.strip())
            for index, part in enumerate(parts) if part.strip()]


def _normalize(text: str) -> str:
    return " ".join(text.split())


def _attach_chunks(blocks: list[DocumentBlock], chunks: list[dict]) -> None:
    """Attach a chunk only when its start has one unique source-text location."""
    starts: list[int] = []
    normalized: list[str] = []
    position = 0
    for block in blocks:
        starts.append(position)
        value = _normalize(block.text)
        normalized.append(value)
        position += len(value) + 1
    full = " ".join(normalized)
    for chunk in chunks:
        content = _normalize(chunk["content"])
        # Long fragments can repeat table headers. Do not pretend an ambiguous
        # prefix points to the exact source cell or paragraph.
        needle = content if content in full else content[:200]
        if len(needle) < 20 or full.count(needle) != 1:
            continue
        found = full.index(needle)
        for index in range(len(starts) - 1, -1, -1):
            if starts[index] <= found:
                blocks[index].chunk_ids.append(chunk["id"])
                break


def _sections(document: dict, filing: dict, chunks: list[dict], text: str | None,
              *, synthetic: bool, focus_chunk_id: int | None = None) -> tuple[list[DocumentSection], dict[str, list[DocumentBlock]], DocumentCoverage]:
    grouped: dict[str, list[DocumentBlock]] = {}
    titles: dict[str, str] = {}
    if text is not None:
        parsed = (parse.split_press_release(text) if document["doc_type"] == "ex99"
                  else parse.split_items(text, filing["form"]))
        # Keep the complete normalized source available even when heuristic Item
        # parsing omits a cover page, reserved Item or an unrecognized heading.
        sources = [parse.Section("ALL", "Full normalized document", text, 0)]
        sources.extend(section for section in parsed if section.label != "ALL")
        for section in sources:
            blocks = _text_blocks(document["id"], section.label, section.text)
            # Only the requested citation needs a crosswalk. Matching every
            # indexed chunk against a large source on each page is unbounded
            # quadratic work and provides no additional reader behavior.
            scoped = [chunk for chunk in chunks if chunk["id"] == focus_chunk_id and
                      (section.label == "ALL" or chunk["section_label"] == section.label)]
            _attach_chunks(blocks, scoped)
            grouped[section.label] = blocks
            titles[section.label] = section.title
        coverage = DocumentCoverage(
            kind="synthetic" if synthetic else "full_source", source_verified=not synthetic,
            detail=("Synthetic example document; no text or figure is a real filing." if synthetic else
                    "Integrity-checked cached SEC document, normalized to text. Tables preserve text rows; original layout is available at the source. Item boundaries are detected, not supplied by the SEC."))
    else:
        for chunk in chunks:
            label = chunk["section_label"] or "ALL"
            titles[label] = chunk["section_title"] or "Indexed passages"
            grouped.setdefault(label, []).append(_block(
                document["id"], label, chunk["ordinal"], chunk["content"], chunk_ids=[chunk["id"]]))
        coverage = DocumentCoverage(
            kind="indexed_passages", source_verified=False,
            detail="Only indexed passages are available locally. They may overlap or omit text; this is not the whole Item or filing. Open the SEC source for the original document.")
    sections = [DocumentSection(label=label, title=titles[label], block_count=len(blocks))
                for label, blocks in grouped.items()]
    return sections, grouped, coverage


def _resolve_item(item: str | None, sections: list[DocumentSection]) -> str:
    labels = [section.label for section in sections]
    if not labels:
        raise LookupError("No readable sections are available for this exact document.")
    if item is None:
        return next((label for label in labels if label != "ALL"), labels[0])
    wanted = item.upper()
    if wanted in labels:
        return wanted
    matches = [label for label in labels if label.endswith(f"-{wanted}")]
    if len(matches) == 1:
        return matches[0]
    raise LookupError("That Item is not available in this exact document. Choose one of its available sections.")


def _demo_sources() -> list[tuple[dict, dict, str, list[dict]]]:
    """Compact complete synthetic documents; real-looking SEC accessions are avoided."""
    sources = []
    for ticker, company in demo_data.COMPANIES.items():
        overview = demo_data.overview(ticker)
        filings = [("10-K", "2025", "2026-02-03", "2025-12-31"),
                   ("10-K", "2024", "2025-02-03", "2024-12-31"),
                   ("10-Q", "2026-Q2", "2026-08-03", "2026-06-30"),
                   ("10-Q", "2026-Q1", "2026-05-03", "2026-03-31"),
                   ("8-K", "2026-Q2", "2026-07-27", "2026-06-30")]
        for number, (form, period, filed, reported) in enumerate(filings, 1):
            filing = dict(ticker=ticker, company=company.name, cik=company.cik,
                          accession=f"demo-{ticker}-{form}-{period}", form=form,
                          filing_date=date.fromisoformat(filed), report_date=date.fromisoformat(reported))
            document = dict(id=company.cik * 10 + number, filename=f"synthetic-{form}-{period}.htm",
                            doc_type="ex99" if form == "8-K" else "primary", url=None)
            note = (f"Synthetic {period} {form} example for {company.name}. "
                    "This document illustrates the reader and source navigation. "
                    "It is not an SEC filing and does not reproduce the company's actual disclosure. ")
            # The shared body replaces the local copy so Report, Changes and
            # Reader all compare and open exactly the same fictional wording.
            descriptions = [
                ("1", "Business", f"The example business concerns {company.profile}. "
                 "Its operating segments, customers and revenue mix are described in the financial notes."),
                ("1A", "Risk Factors", demo_data.risk_factor_body(ticker, period)),
                ("7", "Management's Discussion and Analysis", "Management discusses revenue growth, operating cash flow, capital expenditures, liquidity and the company's revenue mix. "
                 "These qualitative passages are illustrative and should never be quoted as actual management commentary."),
                ("7A", "Market Risk", "Interest rates, foreign exchange and inflation affect liquidity, financing costs and consumer demand. "
                 "The filing reader keeps market-risk language separate from economic-calendar examples."),
                ("8", "Financial Statements", "Illustrative quarter figures for the reader's table behavior; they are not annual results.\n\n"
                 f"Metric | Synthetic {overview['period']} | Unit\nRevenue | {overview['revenue_b']} | USD billions\nDiluted EPS | {overview['eps']} | USD per share"),
            ]
            if form == "10-Q":
                descriptions = [("PI-1", "Financial Statements", descriptions[-1][2]),
                                ("PI-2", "Management's Discussion and Analysis", descriptions[2][2]),
                                ("PII-1A", "Risk Factors", descriptions[1][2])]
            elif form == "8-K":
                descriptions = [("PR-0", "Earnings Release", descriptions[-1][2] + "\n\n" + descriptions[2][2])]
            # Historical disclosure examples live in the reader too, so every
            # synthetic table source opens the exact fixture it quotes. Append
            # the section to preserve existing document/chunk identities.
            if form in {"10-K", "10-Q"}:
                from api.services.disclosure_demo import disclosure_text
                descriptions.append(("DISCLOSURES", "Synthetic Disclosure History", disclosure_text(period, ticker=ticker)))
            chunks = []
            pieces = []
            for ordinal, (label, title, body) in enumerate(descriptions):
                content = f"{title.upper()}\n\n{note}{body}"
                chunks.append(dict(id=document["id"] * 100 + ordinal + 1,
                                   section_label=label, section_title=title,
                                   ordinal=ordinal, content=content))
                pieces.append(content)
            sources.append((filing, document, "\n\n".join(pieces), chunks))
    return sources


def _demo_sections(document: dict, chunks: list[dict]):
    grouped = {}
    sections = []
    for chunk in chunks:
        blocks = _text_blocks(document["id"], chunk["section_label"], chunk["content"])
        blocks[0].chunk_ids = [chunk["id"]]
        grouped[chunk["section_label"]] = blocks
        sections.append(DocumentSection(label=chunk["section_label"], title=chunk["section_title"], block_count=len(blocks)))
    return sections, grouped, DocumentCoverage(kind="synthetic", source_verified=False,
        detail="Complete synthetic example sections for demonstrating the reader; not a real filing or real management commentary.")


def _document_material(ticker: str, accession: str | None, *, form: str | None = None,
                       item: str | None = None, document_id: int | None = None,
                       chunk_id: int | None = None) -> dict:
    # Reader pages and Find share one resolver and block builder. Find must not
    # search a different source, renumber paragraphs, or fetch additional text.
    synthetic = runtime.runtime_status().effective_mode is runtime.AppMode.DEMO
    capped = False
    if synthetic:
        candidates = [source for source in _demo_sources() if source[0]["ticker"] == ticker and
                      (source[0]["accession"] == accession if accession is not None else source[0]["form"] == (form or "10-K"))]
        if not candidates:
            raise LookupError("That synthetic filing is not available for this company.")
        filing, document, _text, chunks = sorted(candidates, key=lambda source: source[0]["filing_date"], reverse=True)[0]
        if document_id is not None and document_id != document["id"]:
            raise LookupError("That document does not belong to this filing.")
        documents = [document]
        sections, grouped, coverage = _demo_sections(document, chunks)
    else:
        runtime.require_live_backend("filing reader")
        with _connection() as connection:
            filing = _live_filing(connection, ticker, accession, form)
            documents = _live_documents(connection, filing["accession"])
            if not documents:
                raise LookupError("No indexed document is available for this exact filing.")
            if chunk_id is not None and document_id is None:
                matched = _query(connection, "select document_id from chunks where id = %s and accession = %s", (chunk_id, filing["accession"]))
                if not matched:
                    raise LookupError("That passage does not belong to this filing.")
                document_id = matched[0]["document_id"]
            document = next((value for value in documents if document_id is None or value["id"] == document_id), None)
            if document is None:
                raise LookupError("That document does not belong to this filing.")
            chunks = _live_chunks(connection, document["id"])
        capped = len(chunks) > MAX_INDEXED_CHUNKS
        chunks = chunks[:MAX_INDEXED_CHUNKS]
        sections, grouped, coverage = _sections(document, filing, chunks, _source_text(document),
                                               synthetic=False, focus_chunk_id=chunk_id)
    focus = next((chunk for chunk in chunks if chunk["id"] == chunk_id), None)
    if chunk_id is not None and focus is None:
        raise LookupError("That passage does not belong to this document or is outside the bounded reader inventory.")
    requested_item = item if item is not None else focus["section_label"] if focus else None
    selected = _resolve_item(requested_item, sections)
    blocks = grouped[selected]
    focus_index = next((index for index, block in enumerate(blocks) if chunk_id in block.chunk_ids), None) if chunk_id else None
    message = coverage.detail
    if focus is not None and focus_index is None:
        message += " The requested indexed passage has no unique anchor in this section; use its text to search within the document."
    if capped:
        message += " The indexed passage inventory was capped; the cached full source, when present, remains available."
    return dict(
        filing=_identity(filing, document, synthetic=synthetic),
        documents=[DocumentChoice(id=value["id"], filename=value["filename"], doc_type=value["doc_type"],
                                  source_url=None if synthetic else safe_https_url(value.get("url"), expected_hosts=SEC_HOSTS)) for value in documents],
        sections=sections, selected_section=selected, blocks=blocks, coverage=coverage,
        source="DEMO · SYNTHETIC" if synthetic else "SEC · CACHED SOURCE" if coverage.source_verified else "SEC · INDEXED PASSAGES",
        is_synthetic=synthetic, availability=runtime.Availability.HEALTHY if synthetic or coverage.source_verified else runtime.Availability.DEGRADED,
        message=message, focus_index=focus_index,
        focus_anchor=blocks[focus_index].id if focus_index is not None else None,
        focus_text=focus["content"] if focus else None,
    )


def document_view(ticker: str, accession: str | None, *, form: str | None = None,
                  item: str | None = None, document_id: int | None = None,
                  chunk_id: int | None = None, offset: int = 0, limit: int = 100) -> DocumentOut:
    material = _document_material(ticker, accession, form=form, item=item,
                                  document_id=document_id, chunk_id=chunk_id)
    focus_index = material.pop("focus_index")
    blocks = material.pop("blocks")
    if focus_index is not None:
        offset = focus_index // limit * limit
    return DocumentOut(**material, blocks=blocks[offset:offset + limit], offset=offset,
                       limit=limit, total_blocks=len(blocks), has_more=offset + limit < len(blocks))


def document_find(ticker: str, accession: str, *, document_id: int, item: str,
                  query: str, match_index: int = 0) -> DocumentFindOut:
    """Find literal phrases in existing Item blocks; return only one destination.

    Counts describe matching blocks, not individual occurrences. The rare source
    exceeding the reader's existing offset bound is explicitly marked partial.
    """
    material = _document_material(ticker, accession, document_id=document_id, item=item)
    blocks = material["blocks"]
    searchable = blocks[:100100]  # Last supported Reader page starts at 100000.
    query = query.strip()
    needle = query.lower()
    total_matches = 0
    selected = None
    for offset, block in enumerate(searchable):
        found = block.text.lower().find(needle) if needle else -1
        if found < 0:
            continue
        if total_matches == match_index:
            start = max(0, found - 100)
            end = min(len(block.text), max(found + len(query), start + 450))
            excerpt = ("…" if start else "") + block.text[start:end] + ("…" if end < len(block.text) else "")
            selected = DocumentFindMatch(index=total_matches, block_id=block.id,
                block_offset=offset, page_offset=offset // 100 * 100, excerpt=excerpt)
        total_matches += 1
    truncated = len(searchable) < len(blocks)
    message = material["message"]
    if truncated:
        message += " Find is limited to the first 100,100 blocks supported by Reader pagination."
    return DocumentFindOut(**{key: material[key] for key in (
        "filing", "selected_section", "coverage", "source", "is_synthetic")},
        availability=runtime.Availability.DEGRADED if truncated else material["availability"],
        message=message, query=query, total_blocks=len(blocks), searched_blocks=len(searchable),
        search_truncated=truncated, total_matches=total_matches, requested_match=match_index, match=selected)


def _snippet(content: str, query: str) -> str:
    compact = _normalize(content)
    terms = re.findall(r"[A-Za-z0-9]+", query.lower())
    positions = [compact.lower().find(term) for term in terms if len(term) > 2]
    found = min((position for position in positions if position >= 0), default=0)
    start = max(0, found - 120)
    end = min(len(compact), start + 550)
    return ("…" if start else "") + compact[start:end] + ("…" if end < len(compact) else "")


def _item_matches(label: str, item: str | None) -> bool:
    return item is None or label == item or label.endswith(f"-{item}")


def _demo_search(query: str, tickers: list[str] | None, form: str | None, item: str | None) -> list[FilingSearchHit]:
    hits = []
    terms = re.findall(r"[A-Za-z0-9]+", query.lower())
    for filing, document, _text, chunks in _demo_sources():
        if (tickers is not None and filing["ticker"] not in tickers) or (form and filing["form"] != form):
            continue
        for chunk in chunks:
            content = chunk["content"]
            if not _item_matches(chunk["section_label"], item):
                continue
            score = sum(content.lower().count(term) for term in terms)
            if terms and not all(term in content.lower() for term in terms):
                continue
            hits.append(FilingSearchHit(filing=_identity(filing, document, synthetic=True),
                section_label=chunk["section_label"], section_title=chunk["section_title"],
                chunk_id=chunk["id"], anchor=f"chunk-{chunk['id']}", snippet=_snippet(content, query), score=float(score)))
    return sorted(hits, key=lambda hit: (-hit.score, -hit.filing.filing_date.toordinal(), hit.chunk_id))


def _live_search(connection, query: str, tickers: list[str] | None, form: str | None,
                 item: str | None, offset: int, limit: int) -> list[FilingSearchHit]:
    where = ["f.status = 'ingested'"]
    parameters: list = [query]
    if query:
        where.append("ch.tsv @@ websearch_to_tsquery('english', %s)")
        parameters.append(query)
    if tickers is not None:
        # Resolve aliases once on this read-only connection, then apply the
        # existing chunk CIK index before ranking. Filtering only through the
        # company join can scan broad phrase matches and time out for All forms.
        ciks = _search_company_ciks(connection, tickers)
        if not ciks:
            return []
        where.append("ch.cik = any(%s)")
        parameters.append(ciks)
    if form:
        where.append("f.form = %s")
        parameters.append(form)
    if item:
        where.append("(ch.section_label = %s or ch.section_label like %s)")
        parameters.extend([item, f"%-{item}"])
    parameters.extend([limit + 1, offset])
    rows = _query(connection, f"""
        select co.ticker, co.name as company, co.cik, f.accession, f.form,
               f.filing_date, f.report_date, d.id as document_id, d.filename,
               d.doc_type, d.url, ch.id as chunk_id, ch.section_label,
               ch.section_title, ch.content,
               ts_rank_cd(ch.tsv, websearch_to_tsquery('english', %s), 1) as score
        from chunks ch join documents d on d.id = ch.document_id
        join filings f on f.accession = d.accession and f.cik = ch.cik
        join companies co on co.cik = f.cik
        where {' and '.join(where)}
        order by score desc, f.filing_date desc, ch.id asc limit %s offset %s
    """, parameters)
    hits = []
    for row in rows:
        filing = {key: row[key] for key in ("ticker", "company", "cik", "accession", "form", "filing_date", "report_date")}
        document = dict(id=row["document_id"], filename=row["filename"], doc_type=row["doc_type"], url=row["url"])
        hits.append(FilingSearchHit(filing=_identity(filing, document, synthetic=False),
            section_label=row["section_label"] or "ALL", section_title=row["section_title"] or "Indexed passage",
            chunk_id=row["chunk_id"], anchor=f"chunk-{row['chunk_id']}",
            snippet=_snippet(row["content"], query), score=float(row["score"])))
    return hits


def _search_company_ciks(connection, tickers: list[str]) -> list[int]:
    """Keep primary-ticker and alias scope identical to the existing search."""
    if not tickers:
        return []
    rows = _query(connection, """
        select co.cik from companies co where co.ticker = any(%s)
        union select ct.cik from company_tickers ct where ct.ticker = any(%s)
    """, (tickers, tickers))
    return sorted({row["cik"] for row in rows})


def search_view(query: str, *, tickers: list[str] | None = None, form: str | None = None,
                item: str | None = None, offset: int = 0, limit: int = 20) -> FilingSearchOut:
    query = query.strip()
    synthetic = runtime.runtime_status().effective_mode is runtime.AppMode.DEMO
    if not synthetic:
        runtime.require_live_backend("filing search")
    # Empty-query ranking has no relevance signal and otherwise scans/sorts the
    # complete corpus. The search screen starts with a prompt, not a slow query.
    if not query:
        hits = []
    elif synthetic:
        hits = _demo_search(query, tickers, form, item)[offset:offset + limit + 1]
    else:
        if tickers == []:
            hits = []
        else:
            with _connection() as connection:
                hits = _live_search(connection, query, tickers, form, item, offset, limit)
    return FilingSearchOut(results=hits[:limit], query=query, tickers=tickers, form=form, item=item,
        offset=offset, limit=limit, has_more=len(hits) > limit,
        source="DEMO · SYNTHETIC" if synthetic else "SEC · INDEXED PASSAGES",
        is_synthetic=synthetic, availability=runtime.Availability.HEALTHY,
        message=("Enter keywords to search indexed filing passages." if not query else
                 "Synthetic example passages; not actual SEC disclosures." if synthetic else
                 "Keyword search over indexed filing passages only; coverage may be incomplete. No model or external search is called."))
