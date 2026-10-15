-- Phase 8: server-side watchlists, alert rules, the discovery ledger, alert
-- events and runs, and the owner-to-payer link for cost per user
-- (docs/monitoring/PHASE-8-SPEC.md D8.1). Additive only. Every owner-scoped
-- table cascades from work_owners (sql/017_user_work.sql), so deleting a
-- research account removes its rules, watchlists and events in the same
-- transaction.

create table if not exists watchlists (
  owner_id      uuid not null references work_owners(owner_id) on delete cascade,
  watchlist_id  uuid not null,
  name          text not null check (char_length(name) between 1 and 80),
  tickers       text[] not null default '{}'::text[]
                  check (cardinality(tickers) <= 200),
  version       int not null default 1 check (version >= 1),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  primary key (owner_id, watchlist_id)
);

create table if not exists alert_rules (
  rule_id         uuid primary key,
  owner_id        uuid not null references work_owners(owner_id) on delete cascade,
  ticker          text not null check (ticker ~ '^[A-Z0-9][A-Z0-9.\-]{0,9}$'),
  cik             bigint not null check (cik > 0),
  kind            text not null check (kind in
                    ('filing', '8k_items', 'guidance_disclosure', 'figure_revised',
                     'thesis_check_changed')),
  params          jsonb not null default '{}'::jsonb check (jsonb_typeof(params) = 'object'),
  status          text not null default 'active'
                    check (status in ('active', 'paused', 'withdrawn')),
  -- Filings accepted (or, for corpus kinds, filed) before this time never
  -- match, so a new rule does not fire on a company's history.
  effective_from  timestamptz not null default now(),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  version         int not null default 1 check (version >= 1)
);
create index if not exists alert_rules_owner on alert_rules (owner_id, created_at desc);
create index if not exists alert_rules_active_cik on alert_rules (cik) where status = 'active';

-- Append-only audit of every create, edit, pause, resume and withdraw.
create table if not exists alert_rule_changes (
  change_id   bigserial primary key,
  owner_id    uuid not null references work_owners(owner_id) on delete cascade,
  rule_id     uuid not null references alert_rules(rule_id) on delete cascade,
  action      text not null check (action in ('create', 'edit', 'pause', 'resume', 'withdraw')),
  changed_at  timestamptz not null default now(),
  before      jsonb,
  after       jsonb not null
);
create index if not exists alert_rule_changes_rule on alert_rule_changes (rule_id, change_id);

create or replace function alert_rule_changes_append_only() returns trigger
language plpgsql as $$
begin
  if tg_op = 'UPDATE' then
    raise exception 'alert_rule_changes is append-only';
  end if;
  -- Rows leave only with their owner: through the foreign-key cascade (a
  -- nested trigger) or inside the owner-deletion transaction.
  if pg_trigger_depth() > 1 or coalesce(current_setting('fa.work_purge', true), '') = 'on' then
    return old;
  end if;
  raise exception 'alert_rule_changes rows are removed only with their owner';
end;
$$;

drop trigger if exists alert_rule_changes_append_only on alert_rule_changes;
create trigger alert_rule_changes_append_only
  before update or delete on alert_rule_changes
  for each row execute function alert_rule_changes_append_only();

-- Discovery ledger, independent of the corpus filings table: 8-Ks that are
-- never ingested are present. seq orders evaluation (the evaluator cursor).
create table if not exists discovered_filings (
  accession      text primary key check (accession ~ '^\d{10}-\d{2}-\d{6}$'),
  seq            bigserial unique,
  cik            bigint not null,
  ciks           bigint[] not null default '{}'::bigint[],
  form           text not null,
  items          text[] not null default '{}'::text[],
  accepted_at    timestamptz,
  filing_date    date,
  discovered_at  timestamptz not null default now(),
  sources        text[] not null default '{}'::text[]
                   check (sources <@ array['current_feed', 'submissions']::text[]),
  primary_url    text,
  company_name   text
);
create index if not exists discovered_filings_ciks on discovered_filings using gin (ciks);
create index if not exists discovered_filings_discovered on discovered_filings (discovered_at desc);

create table if not exists alert_events (
  event_id       uuid primary key default gen_random_uuid(),
  owner_id       uuid not null references work_owners(owner_id) on delete cascade,
  rule_id        uuid not null references alert_rules(rule_id) on delete cascade,
  dedupe_key     text not null,
  kind           text not null,
  ticker         text not null,
  accession      text,
  form           text,
  items          text[] not null default '{}'::text[],
  accepted_at    timestamptz,
  discovered_at  timestamptz,
  created_at     timestamptz not null default now(),
  shown_at       timestamptz,
  shown_channel  text check (shown_channel in ('web', 'os')),
  read_at        timestamptz,
  title          text not null,
  body           text not null,
  explanation    jsonb not null check (jsonb_typeof(explanation) = 'object'),
  source_url     text,
  run_id         bigint,
  unique (rule_id, dedupe_key),
  check ((shown_at is null) = (shown_channel is null))
);
create index if not exists alert_events_owner_created on alert_events (owner_id, created_at desc, event_id);
create index if not exists alert_events_created on alert_events (created_at desc);

create table if not exists alert_runs (
  run_id          bigserial primary key,
  started_at      timestamptz not null default now(),
  finished_at     timestamptz,
  mode            text not null default 'once',
  cursor          jsonb not null default '{}'::jsonb,
  filings_seen    int not null default 0,
  events_created  int not null default 0,
  sec_requests    int not null default 0,
  evaluation_ms   int,
  -- Active rules per owner in this run: the cost report's attribution shares.
  owner_rules     jsonb not null default '{}'::jsonb,
  errors          jsonb not null default '[]'::jsonb
);
create index if not exists alert_runs_started on alert_runs (started_at desc);

-- The evaluator's positions. Each advances in the same transaction as the
-- events it covers, so reruns and missed-run recovery are exact.
create table if not exists alert_cursors (
  name        text primary key check (name in
                ('discovered_seq', 'facts_id', 'corpus_ingested', 'submissions_swept')),
  position    bigint,
  position_at timestamptz,
  updated_at  timestamptz not null default now()
);

create table if not exists work_owner_payers (
  owner_id    uuid not null references work_owners(owner_id) on delete cascade,
  -- The session_usage payer identity (fa.pipeline._usage_identity): a
  -- domain-separated SHA-256, never a key or a browser session id.
  payer_hash  text not null check (payer_hash ~ '^(operator-session|byok):[0-9a-f]{64}$'),
  day         date not null,
  first_seen  timestamptz not null default now(),
  primary key (owner_id, payer_hash, day)
);
create index if not exists work_owner_payers_payer on work_owner_payers (payer_hash, day);
