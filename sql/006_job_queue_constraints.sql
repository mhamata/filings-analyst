-- Durable worker invariants. These checks make lease ownership and terminal
-- state unambiguous even when jobs are inspected or updated outside Python.
-- Rollback: drop only the named constraints after all watcher workers stop.

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'ingestion_jobs_status_valid'
      and conrelid = 'ingestion_jobs'::regclass
  ) then
    alter table ingestion_jobs add constraint ingestion_jobs_status_valid
      check (status in ('queued', 'retry_wait', 'running', 'succeeded', 'dead'));
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'ingestion_jobs_attempt_budget_valid'
      and conrelid = 'ingestion_jobs'::regclass
  ) then
    alter table ingestion_jobs add constraint ingestion_jobs_attempt_budget_valid
      check (attempts >= 0 and max_attempts >= 1 and attempts <= max_attempts);
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'ingestion_jobs_lease_shape_valid'
      and conrelid = 'ingestion_jobs'::regclass
  ) then
    alter table ingestion_jobs add constraint ingestion_jobs_lease_shape_valid
      check (
        (status = 'running' and lock_token is not null and locked_at is not null)
        or
        (status <> 'running' and lock_token is null and locked_at is null)
      );
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'ingestion_jobs_finish_shape_valid'
      and conrelid = 'ingestion_jobs'::regclass
  ) then
    alter table ingestion_jobs add constraint ingestion_jobs_finish_shape_valid
      check (
        (status in ('succeeded', 'dead') and finished_at is not null)
        or
        (status not in ('succeeded', 'dead') and finished_at is null)
      );
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'ingestion_jobs_payload_valid'
      and conrelid = 'ingestion_jobs'::regclass
  ) then
    alter table ingestion_jobs add constraint ingestion_jobs_payload_valid
      check (
        length(idempotency_key) > 0
        and (filing_limit is null or filing_limit >= 1)
        and (
          kind <> 'ticker'
          or (ticker is not null and cik is not null and accession is not null)
        )
      );
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'watcher_runs_status_valid'
      and conrelid = 'watcher_runs'::regclass
  ) then
    alter table watcher_runs add constraint watcher_runs_status_valid
      check (status in ('running', 'succeeded', 'failed'));
  end if;
end
$$;
