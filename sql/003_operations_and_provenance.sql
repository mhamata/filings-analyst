-- Operational hardening and evidence provenance.
-- Rollback: drop the new views/tables and added columns only after exporting any
-- job, query, and Tier 2 provenance that must be retained. No existing column is
-- renamed or removed by this migration.

create table if not exists schema_migrations (
  name       text primary key,
  checksum   text not null,
  applied_at timestamptz not null default now()
);

create table if not exists corpus_versions (
  id         bigserial primary key,
  reason     text not null,
  metadata   jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

insert into corpus_versions (reason, metadata)
select 'baseline before version tracking', '{"source":"migration-003"}'::jsonb
where not exists (select 1 from corpus_versions);

alter table filings add column if not exists attempt_count int not null default 0;
alter table filings add column if not exists last_attempt_at timestamptz;
alter table filings add column if not exists next_retry_at timestamptz;
alter table filings add column if not exists error_code text;
alter table filings add column if not exists error_detail text;
alter table filings add column if not exists content_sha256 text;
alter table filings add column if not exists corpus_version_id bigint references corpus_versions(id);

alter table documents add column if not exists content_sha256 text;
alter table documents add column if not exists corpus_version_id bigint references corpus_versions(id);
alter table chunks add column if not exists corpus_version_id bigint references corpus_versions(id);

alter table pr_facts add column if not exists source_start int;
alter table pr_facts add column if not exists source_end int;
alter table pr_facts add column if not exists source_text_hash text;
alter table pr_facts add column if not exists extraction_version text;
alter table pr_facts add column if not exists model text;
alter table pr_facts add column if not exists prompt_hash text;
alter table pr_facts add column if not exists reconciliation_status text not null default 'pending';
alter table pr_facts add column if not exists reconciled_fact_id bigint references facts(id);
alter table pr_facts add column if not exists difference_ratio numeric;
alter table pr_facts add column if not exists reconciled_at timestamptz;
alter table pr_facts add column if not exists corpus_version_id bigint references corpus_versions(id);
alter table pr_facts add column if not exists metadata jsonb not null default '{}'::jsonb;

alter table queries add column if not exists corpus_version_id bigint references corpus_versions(id);
alter table queries add column if not exists source_state text;
alter table queries add column if not exists error_code text;
alter table queries add column if not exists timings jsonb;
alter table queries add column if not exists usage jsonb;
alter table queries add column if not exists prompt_version text;

create table if not exists ingestion_jobs (
  id              bigserial primary key,
  kind            text not null default 'ticker',
  ticker          text,
  cik             bigint,
  accession       text,
  since_date      date,
  filing_limit    int,
  idempotency_key text not null unique,
  status          text not null default 'queued',
  priority        int not null default 100,
  attempts        int not null default 0,
  max_attempts    int not null default 3,
  run_after       timestamptz not null default now(),
  lock_token      text,
  locked_at       timestamptz,
  error_code      text,
  error_detail    text,
  result          jsonb,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  finished_at     timestamptz
);

create table if not exists watcher_runs (
  id                  bigserial primary key,
  started_at          timestamptz not null default now(),
  finished_at         timestamptz,
  status              text not null default 'running',
  companies_checked   int not null default 0,
  filings_discovered  int not null default 0,
  jobs_enqueued       int not null default 0,
  jobs_succeeded      int not null default 0,
  jobs_failed         int not null default 0,
  error_detail        text,
  metadata            jsonb not null default '{}'::jsonb
);

create table if not exists operation_events (
  id          bigserial primary key,
  event_type  text not null,
  severity    text not null default 'info',
  entity_type text,
  entity_id   text,
  detail      jsonb not null default '{}'::jsonb,
  created_at  timestamptz not null default now()
);

create table if not exists session_usage (
  session_id      text not null,
  window_start    timestamptz not null,
  question_count  int not null default 0,
  token_count     bigint not null default 0,
  cost_usd        numeric not null default 0,
  updated_at      timestamptz not null default now(),
  primary key (session_id, window_start)
);

create unique index if not exists pr_facts_evidence_identity
  on pr_facts (cik, accession, metric, period_label, unit, source_chunk_id, source_start);
create index if not exists pr_facts_reconcile_pending
  on pr_facts (cik, end_date, metric) where reconciliation_status = 'pending';
create index if not exists ingestion_jobs_claim
  on ingestion_jobs (priority, run_after, id) where status in ('queued', 'retry_wait');
create index if not exists filings_retry
  on filings (next_retry_at, accession) where status = 'failed';
create index if not exists queries_corpus_version on queries (corpus_version_id, created_at desc);
create index if not exists operation_events_recent on operation_events (created_at desc);

create or replace view corpus_health as
select
  (select count(*) from companies) as companies,
  (select count(*) from filings where status = 'ingested') as ingested_filings,
  (select count(*) from filings where status = 'failed') as failed_filings,
  (select count(*) from chunks) as chunks,
  (select count(*) from facts) as tier1_facts,
  (select count(*) from pr_facts) as tier2_facts,
  (select count(*) from ingestion_jobs where status in ('queued', 'retry_wait')) as queued_jobs,
  (select max(filing_date) from filings where status = 'ingested') as newest_filing_date,
  (select max(id) from corpus_versions) as corpus_version;
