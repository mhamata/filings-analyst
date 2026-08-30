-- Indexes (PRD 7.7). HNSW over IVFFlat because HNSW needs no training step and
-- stays accurate as rows arrive, which is exactly what daily ingestion does.
-- At query time, set local hnsw.ef_search = 100 for better recall.

create index if not exists chunks_embedding_hnsw on chunks
  using hnsw (embedding vector_cosine_ops) with (m = 16, ef_construction = 64);

create index if not exists chunks_tsv_gin  on chunks using gin (tsv);
create index if not exists chunks_cik_form on chunks (cik, form, report_date);

create index if not exists facts_lookup on facts (cik, concept, unit, end_date);
create index if not exists facts_frame  on facts (concept, frame);

create index if not exists filings_cik on filings (cik, form, filing_date desc);
