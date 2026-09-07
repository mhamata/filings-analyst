-- Staged optional migration: excluded from core sql/*.sql migration checks.
-- Promote and apply only during a separately approved recovery setup.
-- One explicitly approved attempt for one immutable audited filing snapshot.
-- No existing filing is re-armed by this migration. The executor records the
-- original row before its atomic claim; uncertain dispatches are not replayed.
-- Rollback: stop recovery executors before dropping this table. Retain an
-- export of the ledger because it contains retry and spending audit history.

create table if not exists ingestion_recovery_runs (
  recovery_id text primary key,
  audit_id text not null,
  manifest_id text not null,
  entry_id text not null unique,
  plan_id text not null unique,
  accession text not null references filings(accession),
  approval_reason text not null,
  original_filing jsonb not null,
  plan jsonb not null,
  status text not null check (status in ('claimed', 'reserved', 'succeeded', 'failed')),
  reservation jsonb not null default '{}'::jsonb,
  chunks_written int not null default 0 check (chunks_written >= 0),
  error_code text,
  created_at timestamptz not null default now(),
  reserved_at timestamptz,
  finished_at timestamptz
);

create index if not exists ingestion_recovery_accession
  on ingestion_recovery_runs (accession, created_at desc);
