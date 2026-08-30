-- Filings Analyst schema (PRD 7.7, addendum v1.1).
-- One database holds vectors, full-text search, structured facts, and logs, so
-- hybrid retrieval with metadata filters is a single SQL query. Runs on any
-- Postgres 15+ with pgvector: the local dev container now, Supabase at deploy.

create extension if not exists vector;

create table if not exists companies (
  cik             bigint primary key,
  ticker          text not null,
  name            text not null,
  fiscal_year_end text,                       -- MMDD, from the submissions JSON
  added_at        timestamptz default now()
);

create table if not exists filings (
  accession   text primary key,               -- 0000320193-25-000079
  cik         bigint not null references companies(cik),
  form        text not null,                  -- 10-K, 10-Q, 8-K, amendments
  filing_date date not null,
  report_date date,
  items       text,                           -- 8-K items, e.g. '2.02,9.01'
  primary_doc text,
  status      text not null default 'pending',-- pending | ingested | skipped | failed
  ingested_at timestamptz
);

create table if not exists documents (
  id        bigserial primary key,
  accession text not null references filings(accession),
  filename  text not null,
  doc_type  text not null,                    -- primary | ex99
  url       text not null,
  char_len  int,
  unique (accession, filename)
);

create table if not exists chunks (
  id            bigserial primary key,
  document_id   bigint not null references documents(id) on delete cascade,
  accession     text not null,
  cik           bigint not null,
  form          text not null,
  report_date   date,
  filing_date   date not null,
  section_label text,
  section_title text,
  ordinal       int not null,                 -- child position within the filing
  parent_start  int not null,                 -- ordinal range of the parent window
  parent_end    int not null,
  header        text not null,                -- contextual header, also indexed for BM25
  content       text not null,
  token_count   int not null,
  embedding     vector(1536) not null,        -- must match EMBED_DIM
  tsv           tsvector generated always as
                  (to_tsvector('english', coalesce(header, '') || ' ' || content)) stored,
  unique (document_id, ordinal)
);

-- Tier 1: every tagged XBRL fact from companyfacts (Section 8).
create table if not exists facts (
  id         bigserial primary key,
  cik        bigint not null,
  taxonomy   text not null,                   -- us-gaap, dei
  concept    text not null,                   -- Revenues, NetIncomeLoss, ...
  unit       text not null,                   -- USD, USD/shares, shares
  val        numeric not null,
  start_date date,                            -- null for instant (balance sheet) facts
  end_date   date not null,
  fy         int,
  fp         text,                            -- filer's fiscal labels, NOT the fact's period
  frame      text,                            -- SEC canonical calendar label, e.g. CY2026Q2
  form       text,
  filed      date,
  accession  text,
  unique nulls not distinct (cik, taxonomy, concept, unit, start_date, end_date, accession)
);

-- Tier 2: figures extracted from press releases before the 10-Q lands (Section 9).
create table if not exists pr_facts (
  id             bigserial primary key,
  cik            bigint not null,
  accession      text not null,
  metric         text not null,               -- normalized: revenue, net_income, ...
  period_label   text not null,               -- as printed in the release
  end_date       date,
  val            numeric not null,
  unit           text not null,
  confidence     real not null,
  source_chunk_id bigint references chunks(id),
  extracted_at   timestamptz default now()
);

create table if not exists queries (
  id         bigserial primary key,
  session_id text,
  question   text not null,
  route      text,
  answer     text,
  citations  jsonb,
  tickers    text[],
  latency_ms int,
  cost_usd   numeric,
  model      text,
  config     text,
  created_at timestamptz default now()
  -- Never add the user's API key to this table. Log outcomes, not credentials.
);

create table if not exists ratings (
  id         bigserial primary key,
  query_id   bigint references queries(id),
  value      smallint not null,               -- 1 up, -1 down
  comment    text,
  created_at timestamptz default now()
);
