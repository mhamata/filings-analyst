-- Preserve legacy conversation continuity and add indexes for runtime hot paths.
-- Rollback: stop every application/watcher process, drop the named triggers,
-- functions, and indexes. Hashed thread identifiers cannot be reversed.

create or replace function fa_stable_session_identifier(raw_identifier text)
returns text
language sql
immutable
parallel safe
as $$
  select case
    when coalesce(raw_identifier, '') ~ '^session:v1:[0-9a-f]{64}$'
      then raw_identifier
    else 'session:v1:' || encode(
      sha256(
        convert_to('filings-analyst/session/v1', 'UTF8')
        || decode('00', 'hex')
        || convert_to(coalesce(nullif(raw_identifier, ''), 'default'), 'UTF8')
      ),
      'hex'
    )
  end
$$;

create or replace function fa_normalize_query_session_identifier()
returns trigger
language plpgsql
as $$
begin
  new.session_id := fa_stable_session_identifier(new.session_id);
  return new;
end
$$;

drop trigger if exists queries_normalize_session_identifier on queries;
create trigger queries_normalize_session_identifier
before insert or update of session_id on queries
for each row execute function fa_normalize_query_session_identifier();

create or replace function fa_normalize_checkpoint_thread_identifier()
returns trigger
language plpgsql
as $$
begin
  new.thread_id := fa_stable_session_identifier(new.thread_id);
  return new;
end
$$;

do $$
declare
  checkpoint_table text;
begin
  foreach checkpoint_table in array array[
    'checkpoints',
    'checkpoint_blobs',
    'checkpoint_writes'
  ] loop
    if to_regclass('public.' || checkpoint_table) is null then
      continue;
    end if;
    execute format(
      'update %I set thread_id = fa_stable_session_identifier(thread_id) '
      'where thread_id !~ %L',
      checkpoint_table,
      '^session:v1:[0-9a-f]{64}$'
    );
    execute format(
      'drop trigger if exists %I on %I',
      checkpoint_table || '_normalize_thread_identifier',
      checkpoint_table
    );
    execute format(
      'create trigger %I before insert or update of thread_id on %I '
      'for each row execute function fa_normalize_checkpoint_thread_identifier()',
      checkpoint_table || '_normalize_thread_identifier',
      checkpoint_table
    );
  end loop;
end
$$;

create index if not exists ingestion_jobs_running_lease
  on ingestion_jobs (locked_at, id)
  where status = 'running';

create index if not exists pr_facts_reconcile_active
  on pr_facts (cik, metric, end_date, id)
  where reconciliation_status in ('pending', 'awaiting_tier1');

create index if not exists chunks_accession_ordinal
  on chunks (accession, ordinal);
