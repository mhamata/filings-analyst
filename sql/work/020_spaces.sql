-- Team spaces: shared exact versions, review trails and space alert rules
-- (PHASE-9-SPEC D9.1-D9.7).
--
-- A space is a named group of research accounts. Sharing copies one exact
-- saved version into an immutable space_items row; the review trail is the
-- append-only space_events table with a gap-free per-space seq taken from
-- work_spaces.next_seq inside the writing transaction. Both tables reject
-- every UPDATE, and DELETE or TRUNCATE only run inside a transaction that set
-- fa.work_purge = on locally (space deletion, or account deletion purging a
-- space whose only active member was that account).
--
-- alert_rules gains space rules (owner_id null, space_id set; never a thesis
-- rule). alert_events gains space_id and member_id so a space rule fans out to
-- one row per active member, and its uniqueness becomes
-- (rule_id, owner_id, dedupe_key). Personal rules behave exactly as before.
--
-- Additive and idempotent, applied by `scripts/migrate.py --work` after
-- 017-019, which stay unchanged.

create table if not exists work_spaces (
  space_id   uuid primary key,
  name       text not null check (char_length(name) between 1 and 80),
  created_at timestamptz not null default now(),
  next_seq   bigint not null default 1 check (next_seq >= 1)
);

create table if not exists space_members (
  member_id    uuid primary key,
  space_id     uuid not null references work_spaces(space_id) on delete cascade,
  -- Nulled (with display_name) when the account is deleted, so the trail
  -- keeps the membership period but no longer names the person.
  owner_id     uuid references work_owners(owner_id) on delete set null,
  display_name text check (display_name is null or char_length(display_name) between 1 and 60),
  role         text not null check (role in ('viewer', 'author', 'reviewer', 'admin')),
  status       text not null check (status in ('active', 'revoked', 'left', 'removed')),
  joined_at    timestamptz not null default now(),
  ended_at     timestamptz,
  invited_by   uuid,
  constraint space_members_active_has_owner check (status <> 'active' or owner_id is not null),
  constraint space_members_ended check ((status = 'active') = (ended_at is null))
);
create unique index if not exists space_members_active_owner
  on space_members (space_id, owner_id) where status = 'active';
create unique index if not exists space_members_active_name
  on space_members (space_id, lower(display_name)) where status = 'active';
create index if not exists space_members_owner on space_members (owner_id) where owner_id is not null;

create table if not exists space_invites (
  invite_id  uuid primary key,
  space_id   uuid not null references work_spaces(space_id) on delete cascade,
  -- sha256 of the fai1_ code; the code itself is shown once and never stored.
  code_hash  bytea not null unique check (octet_length(code_hash) = 32),
  role       text not null check (role in ('viewer', 'author', 'reviewer', 'admin')),
  created_by uuid not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at    timestamptz,
  used_by    uuid,
  revoked_at timestamptz,
  constraint space_invites_single_end check (used_at is null or revoked_at is null),
  constraint space_invites_used_by check ((used_at is null) = (used_by is null))
);
create index if not exists space_invites_space on space_invites (space_id, created_at desc);

create table if not exists space_items (
  item_id            uuid primary key,
  space_id           uuid not null references work_spaces(space_id) on delete cascade,
  shared_by          uuid not null,
  source_record_id   text not null check (source_record_id ~ '^[A-Za-z0-9:_-]{1,160}$'),
  kind               text not null check (kind in (
                       'investigation_version', 'note_version', 'thesis_version', 'thesis_grade',
                       'answer_snapshot', 'pin_snapshot')),
  subject            text check (subject is null or subject ~ '^[A-Z0-9][A-Z0-9.-]{0,11}$'),
  lineage_id         text check (lineage_id is null or lineage_id ~ '^[A-Za-z0-9:_-]{1,160}$'),
  supersedes_item_id uuid,
  schema_version     integer not null check (schema_version between 1 and 1000),
  client_created_at  timestamptz,
  source_created_at  timestamptz not null,
  created_at         timestamptz not null default now(),
  body               text not null,
  body_sha256        bytea not null,
  body_chars         integer not null check (body_chars between 1 and 4000000),
  unique (space_id, body_sha256),
  constraint space_items_body_digest check (body_sha256 = sha256(convert_to(body, 'UTF8'))),
  constraint space_items_body_chars check (body_chars = char_length(body))
);
create index if not exists space_items_space_created on space_items (space_id, created_at desc, item_id desc);

create table if not exists space_events (
  event_id         uuid primary key,
  space_id         uuid not null references work_spaces(space_id) on delete cascade,
  seq              bigint not null check (seq >= 1),
  at               timestamptz not null default now(),
  actor_member_id  uuid,
  kind             text not null check (kind in (
                     'space_created', 'invite_created', 'invite_revoked', 'member_joined', 'role_changed',
                     'member_revoked', 'member_left', 'member_removed', 'item_shared', 'item_retracted',
                     'review_requested', 'comment', 'approved', 'changes_requested', 'rule_created',
                     'rule_paused', 'rule_resumed', 'rule_withdrawn')),
  item_id          uuid,
  item_sha256      bytea check (item_sha256 is null or octet_length(item_sha256) = 32),
  target_member_id uuid,
  invite_id        uuid,
  rule_id          uuid,
  role             text check (role is null or role in ('viewer', 'author', 'reviewer', 'admin')),
  text             text check (text is null or char_length(text) <= 4000),
  data             jsonb not null default '{}'::jsonb check (jsonb_typeof(data) = 'object'),
  unique (space_id, seq)
);
create index if not exists space_events_item on space_events (space_id, item_id, seq) where item_id is not null;
create index if not exists space_events_actor on space_events (actor_member_id) where kind = 'space_created';

create or replace function space_records_immutable() returns trigger
language plpgsql as $$
begin
  if tg_op in ('DELETE', 'TRUNCATE')
     and coalesce(current_setting('fa.work_purge', true), '') = 'on' then
    return case when tg_op = 'DELETE' then old else null end;
  end if;
  raise exception '% is immutable: % is allowed only when the space is purged', tg_table_name, tg_op
    using errcode = 'restrict_violation';
end;
$$;

drop trigger if exists space_items_no_update_or_delete on space_items;
create trigger space_items_no_update_or_delete
  before update or delete on space_items
  for each row execute function space_records_immutable();
drop trigger if exists space_items_no_truncate on space_items;
create trigger space_items_no_truncate
  before truncate on space_items
  for each statement execute function space_records_immutable();

drop trigger if exists space_events_no_update_or_delete on space_events;
create trigger space_events_no_update_or_delete
  before update or delete on space_events
  for each row execute function space_records_immutable();
drop trigger if exists space_events_no_truncate on space_events;
create trigger space_events_no_truncate
  before truncate on space_events
  for each statement execute function space_records_immutable();

-- A space row is updated in place (next_seq) but removed only by a purge.
create or replace function work_spaces_removed_only_by_purge() returns trigger
language plpgsql as $$
begin
  if coalesce(current_setting('fa.work_purge', true), '') = 'on' then
    return case when tg_op = 'DELETE' then old else null end;
  end if;
  raise exception 'work_spaces: % is allowed only when the space is purged', tg_op
    using errcode = 'restrict_violation';
end;
$$;

drop trigger if exists work_spaces_no_delete on work_spaces;
create trigger work_spaces_no_delete
  before delete on work_spaces
  for each row execute function work_spaces_removed_only_by_purge();
drop trigger if exists work_spaces_no_truncate on work_spaces;
create trigger work_spaces_no_truncate
  before truncate on work_spaces
  for each statement execute function work_spaces_removed_only_by_purge();

-- Space alert rules: exactly one of owner_id and space_id; never a thesis rule.
alter table alert_rules add column if not exists space_id uuid references work_spaces(space_id) on delete cascade;
alter table alert_rules alter column owner_id drop not null;
do $$
begin
  if not exists (select 1 from pg_constraint
                 where conrelid = 'alert_rules'::regclass and conname = 'alert_rules_one_principal') then
    alter table alert_rules add constraint alert_rules_one_principal
      check ((owner_id is null) <> (space_id is null));
  end if;
  if not exists (select 1 from pg_constraint
                 where conrelid = 'alert_rules'::regclass and conname = 'alert_rules_space_kind') then
    alter table alert_rules add constraint alert_rules_space_kind
      check (space_id is null or kind <> 'thesis_check_changed');
  end if;
end;
$$;
create index if not exists alert_rules_space on alert_rules (space_id, created_at desc) where space_id is not null;

-- One event row per active member for a space rule.
alter table alert_events add column if not exists space_id uuid references work_spaces(space_id) on delete cascade;
alter table alert_events add column if not exists member_id uuid;
create unique index if not exists alert_events_rule_owner_dedupe on alert_events (rule_id, owner_id, dedupe_key);
alter table alert_events drop constraint if exists alert_events_rule_id_dedupe_key_key;
create index if not exists alert_events_space on alert_events (space_id) where space_id is not null;
