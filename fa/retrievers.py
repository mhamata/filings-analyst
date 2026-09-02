"""Retrieval: two custom retrievers, RRF fusion, optional rerank, parent expansion.

The composition mirrors PRD Section 10, one stage per class, each ablatable:

    dense (pgvector) --\
                        >-- RRF fusion --> cross-encoder rerank --> parents
    lexical (tsvector)--/

Both base retrievers subclass LangChain's BaseRetriever: our SQL, the
framework's contract, so anything that speaks Retriever can use them. Fusion
is our own twenty lines of reciprocal rank fusion (LangChain 1.x moved its
EnsembleRetriever to the legacy package; owning RRF is simpler and reads
better). Why RRF at all: cosine scores and ts_rank scores are not comparable,
so fusion uses only the ranks: each list contributes 1 / (k + rank).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from pgvector import Vector

from fa import db

_CHUNK_COLUMNS = """id, accession, document_id, ordinal, parent_start, parent_end,
                    section_label, header, content"""


def _row_to_document(row: tuple, score: float) -> Document:
    (chunk_id, accession, document_id, ordinal, parent_start, parent_end,
     section_label, header, content) = row
    return Document(page_content=content, metadata={
        "chunk_id": chunk_id, "accession": accession, "document_id": document_id,
        "ordinal": ordinal, "parent_start": parent_start, "parent_end": parent_end,
        "section_label": section_label, "header": header, "score": score,
    })


def _filter_clause(ciks: list[int] | None, forms: list[str] | None,
                   accessions: list[str] | None,
                   section_labels: list[str] | None = None) -> tuple[str, list[Any]]:
    clauses, params = [], []
    if ciks:
        clauses.append("cik = any(%s)")
        params.append(ciks)
    if forms:
        clauses.append("form = any(%s)")
        params.append(forms)
    if accessions is not None:
        clauses.append("accession = any(%s)")
        params.append(accessions)
    if section_labels:
        clauses.append("section_label = any(%s)")
        params.append(section_labels)
    return (" and ".join(clauses) or "true"), params


_ITERATIVE_SCAN_AVAILABLE: bool | None = None


def _enable_iterative_scan(conn) -> None:
    """Keep the HNSW scan going until the filtered result is full (pgvector 0.8+).

    Company, form, accession, and section filters are applied after the graph
    walk, so with ef_search = 100 a query scoped to one Item of one company
    could return a handful of rows or none, and production widened to the
    whole filing without recording it. A savepoint guards the SET so an older
    pgvector without the setting keeps the previous behavior.
    """
    global _ITERATIVE_SCAN_AVAILABLE
    if _ITERATIVE_SCAN_AVAILABLE is False:
        return
    try:
        conn.execute("savepoint hnsw_scan")
        conn.execute("set local hnsw.iterative_scan = relaxed_order")
        conn.execute("release savepoint hnsw_scan")
        _ITERATIVE_SCAN_AVAILABLE = True
    except Exception:
        try:
            conn.execute("rollback to savepoint hnsw_scan")
        except Exception:
            pass
        _ITERATIVE_SCAN_AVAILABLE = False


class DenseFilingRetriever(BaseRetriever):
    """Cosine search over pgvector, with metadata filters pushed into SQL."""
    model_config = {"arbitrary_types_allowed": True}

    embeddings: Embeddings
    k: int = 30
    ciks: list[int] | None = None
    forms: list[str] | None = None
    accessions: list[str] | None = None
    section_labels: list[str] | None = None

    def _get_relevant_documents(self, query: str, *,
                                run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        query_vector = Vector(self.embeddings.embed_query(query))
        where, params = _filter_clause(self.ciks, self.forms, self.accessions,
                                       self.section_labels)
        conn = db.connect()
        try:
            conn.execute("set local hnsw.ef_search = 100")  # recall over latency
            _enable_iterative_scan(conn)
            rows = conn.execute(
                f"""select {_CHUNK_COLUMNS}, 1 - (embedding <=> %s) as score
                    from chunks where {where}
                    order by embedding <=> %s limit %s""",
                [query_vector, *params, query_vector, self.k]).fetchall()
        finally:
            conn.close()
        return [_row_to_document(row[:-1], float(row[-1])) for row in rows]


# An AND query returning fewer hits than this is treated as too narrow and is
# topped up with an OR query over the same terms.
LEXICAL_MIN_AND_HITS = 5

# plainto_tsquery stems and ANDs the terms; rewriting its text form joins them
# with OR instead, so a chunk matching most of the words still ranks (cover
# density rewards more matched terms, closer together) without needing all.
_OR_TSQUERY = "replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery"


class LexicalFilingRetriever(BaseRetriever):
    """Keyword search over the tsvector column.

    Exists because filings are full of exact tokens ("Item 1A", product and
    segment names) that dense embeddings blur. websearch_to_tsquery accepts
    quoted phrases and never throws on odd punctuation, but it ANDs every
    term: a fifteen-word question matched almost nothing, which left the
    lexical leg of the hybrid empty on natural-language questions. Thin AND
    results are now topped up with an OR query over the same stemmed terms.
    """
    k: int = 30
    ciks: list[int] | None = None
    forms: list[str] | None = None
    accessions: list[str] | None = None
    section_labels: list[str] | None = None

    def _get_relevant_documents(self, query: str, *,
                                run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        where, params = _filter_clause(self.ciks, self.forms, self.accessions,
                                       self.section_labels)
        conn = db.connect()
        try:
            rows = list(conn.execute(
                f"""select {_CHUNK_COLUMNS},
                           ts_rank_cd(tsv, websearch_to_tsquery('english', %s), 1) as score
                    from chunks
                    where {where} and tsv @@ websearch_to_tsquery('english', %s)
                    order by score desc limit %s""",
                [query, *params, query, self.k]).fetchall())
            if len(rows) < min(self.k, LEXICAL_MIN_AND_HITS):
                seen = {row[0] for row in rows}
                broader = conn.execute(
                    f"""select {_CHUNK_COLUMNS},
                               ts_rank_cd(tsv, {_OR_TSQUERY}, 1) as score
                        from chunks
                        where {where} and tsv @@ {_OR_TSQUERY}
                        order by score desc limit %s""",
                    [query, *params, query, self.k]).fetchall()
                rows.extend(row for row in broader if row[0] not in seen)
                rows = rows[:self.k]
        finally:
            conn.close()
        return [_row_to_document(row[:-1], float(row[-1])) for row in rows]


class RrfFusionRetriever(BaseRetriever):
    """Reciprocal rank fusion over any set of retrievers.

    Scores are ignored on purpose; only ranks matter. A chunk near the top of
    both lists wins; a chunk only one method found still survives. k=60 is the
    standard constant (Cormack, Clarke, Buettcher 2009) and rarely needs tuning.
    """
    model_config = {"arbitrary_types_allowed": True}

    retrievers: list[BaseRetriever]
    rrf_k: int = 60
    top_n: int = 30

    def _get_relevant_documents(self, query: str, *,
                                run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        scores: dict[int, float] = {}
        best_document: dict[int, Document] = {}
        # Dense embedding search and lexical full-text search use independent
        # database connections and have no ordering dependency. map() preserves
        # the declared retriever order so fusion/tie behavior stays deterministic.
        if len(self.retrievers) <= 1:
            result_sets = [retriever.invoke(query) for retriever in self.retrievers]
        else:
            # ContextVars do not cross thread boundaries automatically. Give
            # each concurrent retrieval its own copied context so the shared,
            # thread-safe answer budget still observes remote embedding calls.
            contexts = [copy_context() for _ in self.retrievers]
            with ThreadPoolExecutor(max_workers=len(self.retrievers)) as executor:
                futures = [
                    executor.submit(context.run, retriever.invoke, query)
                    for context, retriever in zip(contexts, self.retrievers)
                ]
                result_sets = [future.result() for future in futures]
        for documents in result_sets:
            for rank, document in enumerate(documents, start=1):
                chunk_id = document.metadata["chunk_id"]
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (self.rrf_k + rank)
                best_document.setdefault(chunk_id, document)
        fused = sorted(scores, key=scores.get, reverse=True)[:self.top_n]
        documents = []
        for chunk_id in fused:
            document = best_document[chunk_id]
            document.metadata["score"] = scores[chunk_id]
            documents.append(document)
        return documents


def build_hybrid_retriever(embeddings: Embeddings, ciks: list[int] | None = None,
                           forms: list[str] | None = None, k_each: int = 30,
                           use_lexical: bool = True, top_n: int = 30,
                           section_labels: list[str] | None = None,
                           accessions: list[str] | None = None,
                           use_rerank: bool = False,
                           rerank_top_n: int = 10) -> BaseRetriever:
    """Build the measured retrieval stack used by both eval and production.

    Reranking remains an optional dependency. When it is configured but not
    installed, retrieval degrades to the measured hybrid stack instead of
    making the application unavailable.
    """
    dense = DenseFilingRetriever(embeddings=embeddings, k=k_each, ciks=ciks,
                                 forms=forms, accessions=accessions,
                                 section_labels=section_labels)
    if not use_lexical:
        base: BaseRetriever = dense
    else:
        lexical = LexicalFilingRetriever(
            k=k_each, ciks=ciks, forms=forms, accessions=accessions,
            section_labels=section_labels)
        base = RrfFusionRetriever(retrievers=[dense, lexical], top_n=top_n)
    if use_rerank:
        return OptionalRerankingRetriever(
            retriever=base, top_n=rerank_top_n)
    return base


class CrossEncoderReranker:
    """bge-reranker scores (query, passage) pairs jointly: slower, far more
    accurate, which is why it runs on 30 fused candidates and not the corpus.

    Lazy import: sentence-transformers pulls torch (gigabytes), so the stage is
    optional until the dependency is installed. The eval matrix has a rerank
    on/off row either way.
    """

    def __init__(self, model_name: str = "BAAI/bge-reranker-v2-m3"):
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as error:
            raise ImportError(
                "Reranking needs: pip install sentence-transformers") from error
        self.model = CrossEncoder(model_name, max_length=1024)

    def rerank(self, query: str, documents: list[Document], top_n: int = 8) -> list[Document]:
        if not documents:
            return []
        pairs = [(query, f"{d.metadata['header']}\n{d.page_content}") for d in documents]
        scores = self.model.predict(pairs, batch_size=16)
        for document, score in zip(documents, scores):
            document.metadata["score"] = float(score)
        return sorted(documents, key=lambda d: d.metadata["score"], reverse=True)[:top_n]


@lru_cache(maxsize=1)
def _configured_reranker() -> CrossEncoderReranker | None:
    try:
        return CrossEncoderReranker()
    except ImportError:
        return None


class OptionalRerankingRetriever(BaseRetriever):
    """Apply the configured cross-encoder without requiring its dependency."""
    model_config = {"arbitrary_types_allowed": True}

    retriever: BaseRetriever
    top_n: int = 10

    def _get_relevant_documents(self, query: str, *,
                                run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        documents = self.retriever.invoke(query)
        reranker = _configured_reranker()
        if reranker is None:
            return documents[:self.top_n]
        return reranker.rerank(query, documents, top_n=self.top_n)


# ------------------------------------------------------------ parent windows --

@dataclass
class ContextBlock:
    n: int                 # citation number the model will emit as [n]
    accession: str
    header: str
    text: str
    chunk_ids: list[int]
    url: str
    truncated: bool = False


def fetch_section_blocks(cik: int, section_labels: list[str],
                         budget_tokens: int = 16000,
                         accessions: list[str] | None = None) -> list[ContextBlock]:
    """The enumeration path: read an entire Item instead of retrieving top-k.

    Questions like "list every risk factor" cannot be answered from a handful
    of retrieved windows, however good the ranking. This loads all chunks of
    the matching sections from the most recent filing that has them, in
    document order, one block per section, up to the token budget. Chunks are
    stored with their section label, so this is one query, no embedding calls.
    """
    conn = db.connect()
    try:
        accession_clause = "and accession = any(%s)" if accessions is not None else ""
        params: list[Any] = [cik, section_labels]
        if accessions is not None:
            params.append(accessions)
        newest = conn.execute(
            f"""select accession from chunks
                where cik = %s and section_label = any(%s) {accession_clause}
                order by filing_date desc, accession desc limit 1""",
            params).fetchone()
        if not newest:
            return []
        rows = conn.execute(
            """select c.section_label, c.header, c.content, c.token_count, c.id, d.url
               from chunks c join documents d on d.id = c.document_id
               where c.accession = %s and c.section_label = any(%s)
               order by c.section_label, c.ordinal""",
            (newest[0], section_labels)).fetchall()
    finally:
        conn.close()

    blocks: list[ContextBlock] = []
    total_tokens = 0
    current_label = None
    for section_label, header, content, token_count, chunk_id, url in rows:
        if section_label != current_label:
            current_label = section_label
            blocks.append(ContextBlock(
                n=len(blocks) + 1, accession=newest[0],
                header=f"{header} | full section", text="", chunk_ids=[], url=url))
        block = blocks[-1]
        if total_tokens + token_count > budget_tokens:
            block.truncated = True
            break
        total_tokens += token_count
        block.text += ("\n\n" if block.text else "") + content
        block.chunk_ids.append(chunk_id)
    return [b for b in blocks if b.text]


def expand_parents(documents: list[Document], budget_tokens: int = 6000) -> list[ContextBlock]:
    """Children matched; parents get read (PRD 10.5).

    For each top child, load every chunk in its parent window, deduplicate
    overlapping windows, and emit numbered context blocks until the token
    budget is spent. Matching wants precision; the model wants context.
    """
    blocks: list[ContextBlock] = []
    used_windows: set[tuple] = set()
    total_tokens = 0
    conn = db.connect()
    try:
        for document in documents:
            window = (document.metadata["document_id"],
                      document.metadata["parent_start"], document.metadata["parent_end"])
            if window in used_windows:
                continue
            used_windows.add(window)
            rows = conn.execute(
                """select c.id, c.content, c.token_count, c.header, d.url
                   from chunks c join documents d on d.id = c.document_id
                   where c.document_id = %s and c.ordinal between %s and %s
                   order by c.ordinal""", window).fetchall()
            if not rows:
                continue
            window_tokens = sum(r[2] for r in rows)
            if total_tokens + window_tokens > budget_tokens and blocks:
                # A window that does not fit is skipped, not fatal: a smaller
                # relevant window further down the ranking can still fit.
                continue
            total_tokens += window_tokens
            blocks.append(ContextBlock(
                n=len(blocks) + 1,
                accession=document.metadata["accession"],
                header=rows[0][3],
                text="\n\n".join(r[1] for r in rows),
                chunk_ids=[r[0] for r in rows],
                url=rows[0][4]))
    finally:
        conn.close()
    return blocks
