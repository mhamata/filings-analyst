-- Team spaces: a creation log that outlives the spaces it counts
-- (docs/collaboration/S9-SECURITY-REVIEW.md F3).
--
-- The daily space-creation limit used to count space_created trail events,
-- which a space purge deletes, so deleting spaces reset the count. Each
-- creation now also writes one row here. A row goes only with its research
-- account (cascade from work_owners) or when a later creation by the same
-- account prunes rows older than two days; the limit looks back one day.
-- Additive: 017-020 are unchanged.

create table if not exists space_creations (
  owner_id uuid not null references work_owners(owner_id) on delete cascade,
  created_at timestamptz not null default now()
);
create index if not exists space_creations_owner_at on space_creations (owner_id, created_at);
