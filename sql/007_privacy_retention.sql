-- Privacy retention state for query telemetry.
-- Rollback: drop the partial index, constraint, and content_redacted_at column
-- only after stopping the retention command. Redacted content is irreversible.

alter table queries
  add column if not exists content_redacted_at timestamptz;

-- Backfill legacy browser IDs with the same domain-separated SHA-256 identity
-- used by fa.privacy. PostgreSQL's core sha256(bytea) keeps this migration
-- self-contained; no raw identifier is copied to another table.
update queries
set session_id = 'session:v1:' || encode(
  sha256(
    convert_to('filings-analyst/session/v1', 'UTF8')
    || decode('00', 'hex')
    || convert_to(coalesce(nullif(session_id, ''), 'default'), 'UTF8')
  ),
  'hex'
)
where session_id is null
   or session_id !~ '^session:v1:[0-9a-f]{64}$';

alter table queries
  alter column session_id set default
    'session:v1:a1e52b18c8413c4a8c57531f054e5b0d113bb8a7fada7ecd4bc7e6525654fedd';
alter table queries alter column session_id set not null;

alter table queries
  drop constraint if exists queries_session_identifier_format;
alter table queries
  add constraint queries_session_identifier_format check (
    session_id ~ '^session:v1:[0-9a-f]{64}$'
  );

alter table queries
  drop constraint if exists queries_redacted_content_cleared;
alter table queries
  add constraint queries_redacted_content_cleared check (
    content_redacted_at is null
    or (answer is null and coalesce(citations, '[]'::jsonb) = '[]'::jsonb)
  );

create index if not exists queries_content_retention_due
  on queries (created_at, id)
  where content_redacted_at is null;
