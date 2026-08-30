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

import tiktoken
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter, TextSplitter

from fa.config import settings
from fa.parse import Section

_encoding = tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_encoding.encode(text))


def make_header(company: str, form: str, report_date: str | None,
                filing_date: str, section_title: str) -> str:
    """The contextual header prepended to every chunk before embedding."""
    period = f"period ended {report_date}" if report_date else f"filed {filing_date}"
    return f"{company} | {form} ({period}) | {section_title}"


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
        """Pack paragraph blocks into chunks of at most child_tokens tokens.

        Overlap carries the token tail of the previous chunk forward so a
        sentence cut at a boundary still matches something. The budget is
        enforced on the exact joined text (separators included), and the
        overlap seed shrinks to whatever room the next block leaves.
        """
        chunks: list[str] = []
        current = ""

        def overlap_seed(previous_chunk: str, room: int) -> str:
            if room <= 0 or not self.overlap_tokens:
                return ""
            tail_ids = _encoding.encode(previous_chunk)[-min(self.overlap_tokens, room):]
            return _encoding.decode(tail_ids)

        for block in self._paragraph_blocks(text):
            block_tokens = count_tokens(block)
            if block_tokens > self.child_tokens:
                # A huge paragraph or table: hard-split by tokens, no overlap seed.
                if current.strip():
                    chunks.append(current.strip())
                    current = ""
                ids = _encoding.encode(block)
                step = self.child_tokens - self.overlap_tokens
                for i in range(0, len(ids), step):
                    chunks.append(_encoding.decode(ids[i:i + self.child_tokens]))
                continue

            candidate = f"{current}\n\n{block}" if current else block
            if current and count_tokens(candidate) > self.child_tokens:
                chunks.append(current.strip())
                seed = overlap_seed(current, self.child_tokens - block_tokens - 2)
                candidate = f"{seed}\n\n{block}" if seed else block
                if count_tokens(candidate) > self.child_tokens:  # re-tokenization drift
                    candidate = block
            current = candidate
        if current.strip():
            chunks.append(current.strip())
        return [c for c in chunks if c.strip()]

    # ---------------------------------------------------------- filing split --

    def split_filing(self, sections: list[Section], company: str, form: str,
                     report_date: str | None, filing_date: str) -> list[Document]:
        """Sections in, Documents out: children with headers and parent windows."""
        documents: list[Document] = []
        ordinal = 0
        for section in sections:
            header = make_header(company, form, report_date, filing_date,
                                 f"{section.label}: {section.title}".strip(": "))
            children = self.split_text(section.text)
            token_counts = [count_tokens(c) for c in children]
            section_docs = [
                Document(
                    page_content=content,
                    metadata={
                        "header": header,
                        "section_label": section.label,
                        "section_title": section.title,
                        "form": form,
                        "ordinal": ordinal + i,
                        "token_count": token_counts[i],
                    })
                for i, content in enumerate(children)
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
