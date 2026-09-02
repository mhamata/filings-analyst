"""Chunking: section-aware parent/child splitting behind LangChain's interface.

Two sizes, two purposes (PRD Section 7.5). Child chunks of about 350 tokens are
what gets embedded and matched: small enough that one idea dominates the vector.
Parent windows of about 1,500 tokens are what the model reads: the child plus
its surroundings. Matching wants precision; the model wants context.

The contextual header is the cheap trick that matters most on this corpus.
"Revenue increased 12% driven by Services" appears in hundreds of filings;
prepending "Apple Inc. | 10-Q (period ended 2026-06-27) | Item 2: MD&A" before
embedding makes the vector carry the who, when, and where.

This module is also the first framework integration, done the project's way:
`SectionAwareSplitter` subclasses LangChain's `TextSplitter`, so it slots into
anything that expects that interface (and into the eval harness beside the
generic baseline), while every line of splitting logic stays code we own.
"""
from __future__ import annotations

import re

import tiktoken
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter, TextSplitter

from fa.config import settings
from fa.parse import Section

_encoding = tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_encoding.encode(text))


def make_header(company: str, form: str, report_date: str | None,
                filing_date: str, section_title: str,
                fiscal_label: str | None = None,
                subsection: str | None = None) -> str:
    """The contextual header prepended to every chunk before embedding.

    The fiscal label ("Q3 FY2026") is how the filer itself names the period,
    and the subsection heading ("Services") is what separates one MD&A
    paragraph from its neighbours that otherwise embed alike.
    """
    period = f"period ended {report_date}" if report_date else f"filed {filing_date}"
    if fiscal_label:
        period = f"{period}, {fiscal_label}"
    header = f"{company} | {form} ({period}) | {section_title}"
    if subsection:
        header = f"{header} | {subsection}"
    return header


_NUMERIC_CELL_RE = re.compile(r"\(?-?[\d,]+(?:\.\d+)?\)?%?")


def _is_subsection_heading(block: str) -> bool:
    """A short standalone line without terminal punctuation reads as a heading."""
    line = block.strip()
    if "\n" in line or " | " in line or not 3 < len(line) < 90:
        return False
    if line.endswith((".", ";", ",", ")")) or re.fullmatch(r"[\d\W]+", line):
        return False
    # Filers capitalize headings, though not always the first letter ("iPhone").
    return any(character.isupper() for character in line)


_MAX_HEADER_ROW_TOKENS = 60


def _table_header_rows(block: str) -> list[str]:
    """Leading short table rows with no purely numeric cell: the column headers.

    A table with no numeric cell at all (an exhibit index) has no column
    headers worth repeating, and a long text row is a body row, not a header.
    """
    lines = block.split("\n")
    if not any(
            cell.strip() and _NUMERIC_CELL_RE.fullmatch(cell.strip())
            for line in lines for cell in line.split("|")):
        return []
    headers: list[str] = []
    for line in lines[:3]:
        cells = [cell.strip() for cell in line.split("|")]
        if (" | " not in line
                or any(cell and _NUMERIC_CELL_RE.fullmatch(cell) for cell in cells)
                or count_tokens(line) > _MAX_HEADER_ROW_TOKENS):
            break
        headers.append(line)
    return headers


def embedding_input(document: Document) -> str:
    """What actually gets embedded: header plus content."""
    return f"{document.metadata['header']}\n\n{document.page_content}"


class SectionAwareSplitter(TextSplitter):
    """Parent/child splitter that never separates a table row from its label.

    `split_text` fulfills the LangChain contract for one blob of text (that is
    what makes this a drop-in TextSplitter). `split_filing` is the real
    entry point: it takes parsed Sections and returns Documents whose metadata
    carries the contextual header, the section identity, and the parent window
    (as ordinal ranges) that retrieval will expand into.
    """

    def __init__(self,
                 child_tokens: int = settings.child_chunk_tokens,
                 overlap_tokens: int = settings.child_overlap_tokens,
                 parent_tokens: int = settings.parent_window_tokens):
        super().__init__(chunk_size=child_tokens, chunk_overlap=overlap_tokens,
                         length_function=count_tokens)
        self.child_tokens = child_tokens
        self.overlap_tokens = overlap_tokens
        self.parent_tokens = parent_tokens

    # ------------------------------------------------------------ child split --

    @staticmethod
    def _paragraph_blocks(text: str) -> list[str]:
        """Split on blank lines, but keep consecutive pipe-table rows together.

        A table row split from its neighbors loses its label; a whole table is
        one semantic block even when blank lines sneak inside it.
        """
        blocks: list[str] = []
        current: list[str] = []
        in_table = False
        for line in text.split("\n"):
            line_is_table = " | " in line
            if line.strip() == "" and not in_table:
                if current:
                    blocks.append("\n".join(current))
                    current = []
                continue
            if current and line_is_table != in_table:
                blocks.append("\n".join(current))
                current = []
            in_table = line_is_table
            current.append(line)
        if current:
            blocks.append("\n".join(current))
        return [b for b in blocks if b.strip()]

    def split_text(self, text: str) -> list[str]:
        """Pack paragraph blocks into chunks of at most child_tokens tokens."""
        return [chunk for chunk, _subsection in self.split_text_with_headings(text)]

    def split_text_with_headings(self, text: str) -> list[tuple[str, str]]:
        """Chunks paired with the subsection heading in force where each starts.

        Overlap carries the token tail of the previous chunk forward so a
        sentence cut at a boundary still matches something. The budget is
        enforced on the exact joined text (separators included), and the
        overlap seed shrinks to whatever room the next block leaves. A table
        too large for one chunk is split by tokens with its header rows
        repeated on every fragment, so no row loses its column labels.
        """
        chunks: list[tuple[str, str]] = []
        current = ""
        current_heading = ""
        heading = ""

        def overlap_seed(previous_chunk: str, room: int) -> str:
            if room <= 0 or not self.overlap_tokens:
                return ""
            tail_ids = _encoding.encode(previous_chunk)[-min(self.overlap_tokens, room):]
            return _encoding.decode(tail_ids)

        def flush() -> None:
            nonlocal current
            if current.strip():
                chunks.append((current.strip(), current_heading))
            current = ""

        for block in self._paragraph_blocks(text):
            if _is_subsection_heading(block):
                heading = block.strip()
            block_tokens = count_tokens(block)
            if block_tokens > self.child_tokens:
                # A huge paragraph or table: hard-split by tokens, no overlap
                # seed. Table fragments after the first repeat the header rows.
                flush()
                header_rows = _table_header_rows(block) if " | " in block else []
                header_text = "\n".join(header_rows)
                header_tokens = count_tokens(header_text) + 1 if header_text else 0
                # Headers are repeated only when they leave most of the budget
                # for rows; otherwise the table splits exactly as prose does.
                if header_tokens > self.child_tokens // 3:
                    header_text, header_tokens = "", 0
                body = block[len(header_text):].lstrip("\n") if header_text else block
                ids = _encoding.encode(body)
                width = self.child_tokens - header_tokens
                step = max(width - self.overlap_tokens, width // 2, 1)
                for start in range(0, len(ids), step):
                    fragment = _encoding.decode(ids[start:start + width])
                    if header_text:
                        fragment = f"{header_text}\n{fragment}"
                    chunks.append((fragment, heading))
                continue

            candidate = f"{current}\n\n{block}" if current else block
            if current and count_tokens(candidate) > self.child_tokens:
                chunks.append((current.strip(), current_heading))
                seed = overlap_seed(current, self.child_tokens - block_tokens - 2)
                candidate = f"{seed}\n\n{block}" if seed else block
                if count_tokens(candidate) > self.child_tokens:  # re-tokenization drift
                    candidate = block
                current_heading = heading
            elif not current:
                current_heading = heading
            current = candidate
        flush()
        return [(chunk, subsection) for chunk, subsection in chunks if chunk.strip()]

    # ---------------------------------------------------------- filing split --

    def split_filing(self, sections: list[Section], company: str, form: str,
                     report_date: str | None, filing_date: str,
                     fiscal_label: str | None = None) -> list[Document]:
        """Sections in, Documents out: children with headers and parent windows."""
        documents: list[Document] = []
        ordinal = 0
        for section in sections:
            section_title = f"{section.label}: {section.title}".strip(": ")
            children = self.split_text_with_headings(section.text)
            token_counts = [count_tokens(content) for content, _ in children]
            section_docs = [
                Document(
                    page_content=content,
                    metadata={
                        "header": make_header(
                            company, form, report_date, filing_date, section_title,
                            fiscal_label=fiscal_label,
                            subsection=subsection if subsection != section.title else None),
                        "section_label": section.label,
                        "section_title": section.title,
                        "subsection": subsection,
                        "form": form,
                        "ordinal": ordinal + i,
                        "token_count": token_counts[i],
                    })
                for i, (content, subsection) in enumerate(children)
            ]
            self._assign_parent_windows(section_docs, token_counts, ordinal)
            documents.extend(section_docs)
            ordinal += len(section_docs)
        return documents

    def _assign_parent_windows(self, documents: list[Document],
                               token_counts: list[int], first_ordinal: int) -> None:
        """Group consecutive children into windows of about parent_tokens tokens.

        Windows never cross a section boundary: a parent window is surrounding
        context, and context from a different Item is noise, not context.
        """
        i = 0
        while i < len(documents):
            j, total = i, 0
            while j < len(documents) and total + token_counts[j] <= self.parent_tokens:
                total += token_counts[j]
                j += 1
            j = max(j, i + 1)  # an oversized child is its own window
            for k in range(i, j):
                documents[k].metadata["parent_start"] = first_ordinal + i
                documents[k].metadata["parent_end"] = first_ordinal + j - 1
            i = j


def baseline_splitter(chunk_tokens: int = 512, overlap_tokens: int = 64) -> TextSplitter:
    """The generic splitter every tutorial reaches for: the eval control group.

    Recursive character splitting with token-based sizing, no notion of Items,
    tables, or headers. The chunking notebook and the eval harness measure what
    the section-aware splitter buys over this.
    """
    return RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        encoding_name="cl100k_base",
        chunk_size=chunk_tokens,
        chunk_overlap=overlap_tokens,
    )
