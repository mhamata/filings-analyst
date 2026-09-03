"""What changed between two filings' disclosures, deterministically.

"What changed in Apple's risk factors this year?" is a comparison of two
texts, not a search. The risk-factor item of the latest 10-K and of the one
before it are read whole from the chunk store, split into their headings
(the single-sentence lines that lead each risk), and set against each
other by word overlap: headings with no close counterpart in the prior
filing are new, prior headings with no counterpart were removed, and pairs
that overlap partially were reworded. The blocks holding each changed
heading go to the generator with the filing they came from, so every
sentence about a change quotes and cites the text it rests on. The same
procedure serves the MD&A and any other item the store labels.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from fa import db
from fa.session_memory import similarity

KEPT = 0.85
REWORDED = 0.5
MAX_NEW = 12
MAX_REMOVED = 8
MAX_REWORDED = 6
_PAGE_HEADER_RE = re.compile(r"\|\s*(?:20\d{2}\s+)?Form\s+10-[KQ]\s*\|", re.IGNORECASE)
_ITEM_RE = re.compile(r"^\s*item\s+\d", re.IGNORECASE)


@dataclass
class Heading:
    text: str
    normalized: str
    chunk_id: int
    accession: str


@dataclass
class Deltas:
    latest_accession: str
    prior_accession: str
    section_labels: list[str]
    new: list[Heading]
    removed: list[Heading]
    reworded: list[tuple[Heading, Heading, float]]
    kept: int
    latest_total: int
    prior_total: int
    blocks: list[dict] = field(default_factory=list)

    def summary(self) -> str:
        """The CHANGES DETECTED block the generator receives."""
        lines = [f"CHANGES DETECTED between the latest filing ({self.latest_accession}) and the one before it "
                 f"({self.prior_accession}), section {', '.join(self.section_labels)}: {self.latest_total} risk "
                 f"headings now against {self.prior_total} before; {self.kept} unchanged, {len(self.reworded)} "
                 f"reworded, {len(self.new)} new, {len(self.removed)} removed. Quote each heading verbatim and cite "
                 f"the block that carries it; say what the addition or removal implies in one plain sentence; do "
                 f"not summarise the unchanged risks. These counts are for your orientation only: do not state "
                 f"them as figures in the answer, because no passage carries them."]
        by_chunk = {chunk_id: block["n"] for block in self.blocks for chunk_id in block.get("chunk_ids", [])}
        for label, items in (("NEW", self.new), ("REMOVED", self.removed)):
            for heading in items:
                marker = f" [{by_chunk[heading.chunk_id]}]" if heading.chunk_id in by_chunk else ""
                lines.append(f"  {label}: \"{heading.text}\"{marker}")
        for old, new, score in self.reworded:
            new_marker = f" [{by_chunk[new.chunk_id]}]" if new.chunk_id in by_chunk else ""
            old_marker = f" [{by_chunk[old.chunk_id]}]" if old.chunk_id in by_chunk else ""
            lines.append(f"  REWORDED (overlap {score:.2f}): now \"{new.text}\"{new_marker}; before \"{old.text}\"{old_marker}")
        return "\n".join(lines)


def latest_filings(conn, cik: int, form: str, count: int = 2) -> list[tuple[str, str]]:
    rows = conn.execute(
        """select accession, report_date from filings
           where cik = %s and form = %s and status = 'ingested' and report_date is not null
           order by report_date desc limit %s""", (cik, form, count)).fetchall()
    return [(row[0], row[1].isoformat() if hasattr(row[1], "isoformat") else str(row[1])) for row in rows]


def section_chunks(conn, accession: str, section_labels: list[str]) -> list[dict]:
    rows = conn.execute(
        """select c.id, c.ordinal, c.header, c.content, d.url from chunks c
           join documents d on d.id = c.document_id
           where c.accession = %s and c.section_label = any(%s) order by c.section_label, c.ordinal""",
        (accession, section_labels)).fetchall()
    return [{"id": r[0], "ordinal": r[1], "header": r[2], "content": r[3], "url": r[4]} for r in rows]


def headings_of(chunks: list[dict], accession: str) -> list[Heading]:
    """The single-sentence paragraphs that lead each risk: 30 to 320
    characters, one sentence, no table pipes, no page header, no item line."""
    out: list[Heading] = []
    seen: set[str] = set()
    previous_tail = "."
    for chunk in chunks:
        paragraphs = re.split(r"\n\s*\n", chunk["content"] or "")
        # A chunk that opens mid-sentence continues the previous chunk's
        # paragraph; that first paragraph is a fragment, not a heading.
        if paragraphs and not previous_tail.rstrip().endswith((".", "?", "!", ":")):
            paragraphs = paragraphs[1:]
        previous_tail = (chunk["content"] or "").rstrip()[-1:] or "."
        for paragraph in paragraphs:
            text = " ".join(paragraph.split())
            if not (30 <= len(text) <= 320) or "|" in text or _PAGE_HEADER_RE.search(text) or _ITEM_RE.match(text):
                continue
            if not text[0].isupper() or not text.endswith((".", "?")):
                continue
            # One sentence: no sentence break inside (allow abbreviations like U.S.).
            inner = re.sub(r"\b(?:U\.S|Inc|Corp|Co|Ltd|No|vs|etc|e\.g|i\.e)\.", "X", text[:-1])
            if re.search(r"[.!?]\s+[A-Z]", inner):
                continue
            normalized = " ".join(text.casefold().replace("’", "'").split())
            if normalized in seen:
                continue
            seen.add(normalized)
            out.append(Heading(text, normalized, int(chunk["id"]), accession))
    return out


def compare(latest: list[Heading], prior: list[Heading]) -> tuple[list[Heading], list[Heading], list[tuple[Heading, Heading, float]], int]:
    """New, removed, reworded, and the count kept, by best word overlap."""
    new: list[Heading] = []
    reworded: list[tuple[Heading, Heading, float]] = []
    kept = 0
    matched_prior: set[int] = set()
    for heading in latest:
        best, best_score = None, 0.0
        for index, candidate in enumerate(prior):
            if index in matched_prior:
                continue
            score = similarity(heading.normalized, candidate.normalized)
            if score > best_score:
                best, best_score = index, score
        if best is not None and best_score >= KEPT:
            kept += 1
            matched_prior.add(best)
        elif best is not None and best_score >= REWORDED:
            reworded.append((prior[best], heading, round(best_score, 3)))
            matched_prior.add(best)
        else:
            new.append(heading)
    removed = [candidate for index, candidate in enumerate(prior) if index not in matched_prior]
    return new, removed, reworded, kept


def _block_for(chunk: dict, accession: str, n: int, label: str, header_prefix: str) -> dict:
    return {"n": n, "accession": accession, "header": f"{header_prefix} | {label}", "text": chunk["content"],
            "chunk_ids": [int(chunk["id"])], "url": chunk.get("url") or "", "truncated": False}


def detect(cik: int, section_labels: list[str], form: str = "10-K") -> Deltas | None:
    """Read the two latest filings' sections and set them against each other."""
    conn = db.connect()
    try:
        filings = latest_filings(conn, cik, form, 2)
        if len(filings) < 2:
            return None
        (latest_acc, _latest_date), (prior_acc, _prior_date) = filings
        latest_chunks = section_chunks(conn, latest_acc, section_labels)
        prior_chunks = section_chunks(conn, prior_acc, section_labels)
    finally:
        conn.close()
    if not latest_chunks or not prior_chunks:
        return None
    latest_headings = headings_of(latest_chunks, latest_acc)
    prior_headings = headings_of(prior_chunks, prior_acc)
    new, removed, reworded, kept = compare(latest_headings, prior_headings)
    new, removed, reworded = new[:MAX_NEW], removed[:MAX_REMOVED], reworded[:MAX_REWORDED]
    by_id = {int(chunk["id"]): chunk for chunk in latest_chunks + prior_chunks}
    blocks: list[dict] = []
    used: set[int] = set()

    def add(heading: Heading, label: str) -> None:
        if heading.chunk_id in used or heading.chunk_id not in by_id:
            return
        used.add(heading.chunk_id)
        chunk = by_id[heading.chunk_id]
        prefix = str(chunk.get("header") or "").split("|")[0].strip() or "Filing"
        blocks.append(_block_for(chunk, heading.accession, len(blocks) + 1, label, prefix))

    for heading in new:
        add(heading, "new in the latest filing")
    for old, current, _score in reworded:
        add(current, "reworded in the latest filing")
        add(old, "wording in the prior filing")
    for heading in removed:
        add(heading, "present in the prior filing only")
    return Deltas(latest_acc, prior_acc, list(section_labels), new, removed, reworded, kept,
                  len(latest_headings), len(prior_headings), blocks)


CHANGE_RE = re.compile(
    r"\b(?:what\s+(?:has\s+)?changed|changes?\b|new\s+risks?|added|dropped|removed|compared?\s+(?:to|with)\s+"
    r"(?:last|the\s+prior|the\s+previous|a\s+year)\b|since\s+last\s+year|year[- ]over[- ]year|differ\w*|"
    r"evolv\w*|updated?|still\s+(?:list|include|mention))\b", re.IGNORECASE)
SUBJECT_RE = re.compile(
    r"\brisk\s+factors?\b|\brisks?\b|\bmd&a\b|\bmanagement'?s\s+discussion\b|"
    r"\bdisclosures?\b|\blanguage\b|\bwording\b|\bitem\s+1a\b", re.IGNORECASE)


def is_change_question(question: str) -> bool:
    text = question or ""
    return bool(SUBJECT_RE.search(text) and CHANGE_RE.search(text))


def sections_for(question: str) -> list[str]:
    text = (question or "").casefold()
    if "md&a" in text or "management's discussion" in text or "management’s discussion" in text:
        return ["7"]
    return ["1A"]
