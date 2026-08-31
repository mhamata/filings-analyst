-- Bound terminal recovery reactivation and serialize active skipped-filing work.
-- Rollback: after watcher processes stop, drop the named index and constraint,
-- then drop recovery_reactivations. Existing job outcome rows remain unchanged.

alter table ingestion_jobs
  add column if not exists recovery_reactivations int not null default 0;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'ingestion_jobs_recovery_reactivations_valid'
      and conrelid = 'ingestion_jobs'::regclass
  ) then
    alter table ingestion_jobs
      add constraint ingestion_jobs_recovery_reactivations_valid
      check (recovery_reactivations between 0 and 1);
  end if;
end
$$;

create unique index if not exists ingestion_jobs_one_live_ticker_recovery
  on ingestion_jobs (cik)
  where kind = 'ticker'
    and status in ('queued', 'retry_wait', 'running')
    and idempotency_key like 'watcher:ticker-recovery:%';
