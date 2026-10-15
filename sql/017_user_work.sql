-- Durable research work for a research account (Phase 7, D7.1-D7.5).
--
-- An owner is identified by a recovery key the server never stores: only
-- sha256(key) is kept, unique and indexed. Records are immutable: the exact
-- JSON text the browser stored is kept as text (not jsonb) so its bytes and
-- their SHA-256 read back unchanged. A trigger rejects every UPDATE, and a
-- DELETE or TRUNCATE is allowed only inside the owner-deletion transaction,
-- which sets fa.work_purge = on locally. Additive and idempotent: it can run
-- on the corpus database (WORK_DATABASE_URL defaults to DATABASE_URL) or on a
-- separate work database through `scripts/migrate.py --work`.

create table if not exists work_owners (
  owner_id     uuid primary key,
  key_hash     bytea not null unique check (octet_length(key_hash) = 32),
  generation   integer not null default 1 check (generation >= 1),
  created_at   timestamptz not null default now(),
  last_seen_at timestamptz not null default now()
);

-- Browser record ids are prefixed UUIDs ("update-<uuid>", "answer-<uuid>"),
-- so ids are text under the browser's own id pattern rather than uuid.
create table if not exists work_records (
  owner_id          uuid not null references work_owners(owner_id) on delete cascade,
  record_id         text not null check (record_id ~ '^[A-Za-z0-9:_-]{1,160}$'),
  kind              text not null check (kind in (
                      'investigation_version', 'note_version', 'thesis_version', 'thesis_grade',
                      'workspace_layout', 'answer_snapshot', 'pin_snapshot', 'tombstone')),
  subject           text check (subject is null or subject ~ '^[A-Z0-9][A-Z0-9.-]{0,11}$'),
  lineage_id        text check (lineage_id is null or lineage_id ~ '^[A-Za-z0-9:_-]{1,160}$'),
  parent_ids        text[] not null default '{}' check (cardinality(parent_ids) <= 1000),
  schema_version    integer not null check (schema_version between 1 and 1000),
  client_created_at timestamptz,
  created_at        timestamptz not null default now(),
  body              text not null,
  body_sha256       bytea not null,
  body_chars        integer not null check (body_chars between 1 and 4000000),
  primary key (owner_id, record_id),
  -- The stored digest and size always describe the stored bytes.
  constraint work_records_body_digest check (body_sha256 = sha256(convert_to(body, 'UTF8'))),
  constraint work_records_body_chars check (body_chars = char_length(body))
);

create index if not exists work_records_owner_created_idx
  on work_records (owner_id, created_at desc, record_id desc);
create index if not exists work_records_owner_lineage_idx
  on work_records (owner_id, lineage_id) where lineage_id is not null;
create index if not exists work_records_parent_ids_idx
  on work_records using gin (parent_ids);

create or replace function work_records_immutable() returns trigger
language plpgsql as $$
begin
  if tg_op in ('DELETE', 'TRUNCATE')
     and coalesce(current_setting('fa.work_purge', true), '') = 'on' then
    return case when tg_op = 'DELETE' then old else null end;
  end if;
  raise exception 'work_records are immutable: % is not allowed outside owner deletion', tg_op
    using errcode = 'restrict_violation';
end;
$$;

drop trigger if exists work_records_no_update_or_delete on work_records;
create trigger work_records_no_update_or_delete
  before update or delete on work_records
  for each row execute function work_records_immutable();

drop trigger if exists work_records_no_truncate on work_records;
create trigger work_records_no_truncate
  before truncate on work_records
  for each statement execute function work_records_immutable();
