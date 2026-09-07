"""Source identities and bounded reader/search responses for the workspace."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from api.runtime import Availability


class FilingIdentity(BaseModel):
    ticker: str
    company: str
    cik: int
    accession: str
    form: str
    filing_date: date
    report_date: date | None
    document_id: int
    filename: str
    doc_type: str
    source_url: str | None


class DocumentChoice(BaseModel):
    id: int
    filename: str
    doc_type: str
    source_url: str | None


class DocumentSection(BaseModel):
    label: str
    title: str
    block_count: int


class DocumentBlock(BaseModel):
    id: str
    kind: Literal["heading", "paragraph", "table"]
    text: str
    table_rows: list[list[str]] = Field(default_factory=list)
    chunk_ids: list[int] = Field(default_factory=list)


class DocumentCoverage(BaseModel):
    kind: Literal["full_source", "indexed_passages", "synthetic"]
    detail: str
    source_verified: bool


class DocumentOut(BaseModel):
    filing: FilingIdentity
    documents: list[DocumentChoice]
    sections: list[DocumentSection]
    selected_section: str
    blocks: list[DocumentBlock]
    coverage: DocumentCoverage
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    offset: int
    limit: int
    total_blocks: int
    has_more: bool
    focus_anchor: str | None = None
    focus_text: str | None = None


class DocumentFindMatch(BaseModel):
    index: int
    block_id: str
    block_offset: int
    page_offset: int
    excerpt: str


class DocumentFindOut(BaseModel):
    filing: FilingIdentity
    selected_section: str
    coverage: DocumentCoverage
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
    query: str
    total_blocks: int
    searched_blocks: int
    search_truncated: bool
    total_matches: int
    requested_match: int
    match: DocumentFindMatch | None


class FilingSearchHit(BaseModel):
    filing: FilingIdentity
    section_label: str
    section_title: str
    chunk_id: int
    anchor: str
    snippet: str
    score: float


class FilingSearchOut(BaseModel):
    results: list[FilingSearchHit]
    query: str
    tickers: list[str] | None
    form: str | None
    item: str | None
    offset: int
    limit: int
    has_more: bool
    source: str
    is_synthetic: bool
    availability: Availability
    message: str
