-- The alert-rule audit is append-only against cascades and TRUNCATE too
-- (S3 security review finding 4). 018 let a foreign-key cascade through (the
-- pg_trigger_depth() exemption), so deleting an alert_rules row, or an owner
-- with no work_records, erased that rule's audit, and TRUNCATE had no trigger.
--
-- Now every removal needs the owner-deletion transaction flag
-- (fa.work_purge = on, set locally by PostgresWorkStore.delete_owner, the
-- only purge path):
--   * alert_rule_changes rejects UPDATE always, and DELETE and TRUNCATE
--     without the flag, whether direct or through a cascade;
--   * alert_rules rows are withdrawn, never deleted: DELETE and TRUNCATE
--     need the flag, so no cascade from a rule can reach its audit;
--   * work_owners rows leave only through owner deletion, even an owner
--     that holds no work_records.
-- 017 and 018 are applied history and stay unchanged; this file replaces the
-- 018 trigger function and adds the missing triggers. Idempotent.

create or replace function alert_rule_changes_append_only() returns trigger
language plpgsql as $$
begin
  if tg_op in ('DELETE', 'TRUNCATE')
     and coalesce(current_setting('fa.work_purge', true), '') = 'on' then
    return case when tg_op = 'DELETE' then old else null end;
  end if;
  if tg_op = 'UPDATE' then
    raise exception 'alert_rule_changes is append-only';
  end if;
  raise exception 'alert_rule_changes rows are removed only with their owner (% outside owner deletion)', tg_op;
end;
$$;

drop trigger if exists alert_rule_changes_no_truncate on alert_rule_changes;
create trigger alert_rule_changes_no_truncate
  before truncate on alert_rule_changes
  for each statement execute function alert_rule_changes_append_only();

create or replace function alert_rules_removed_only_with_owner() returns trigger
language plpgsql as $$
begin
  if coalesce(current_setting('fa.work_purge', true), '') = 'on' then
    return case when tg_op = 'DELETE' then old else null end;
  end if;
  raise exception 'alert_rules are withdrawn, not deleted: % is allowed only inside owner deletion', tg_op;
end;
$$;

drop trigger if exists alert_rules_no_delete on alert_rules;
create trigger alert_rules_no_delete
  before delete on alert_rules
  for each row execute function alert_rules_removed_only_with_owner();

drop trigger if exists alert_rules_no_truncate on alert_rules;
create trigger alert_rules_no_truncate
  before truncate on alert_rules
  for each statement execute function alert_rules_removed_only_with_owner();

create or replace function work_owners_removed_only_by_purge() returns trigger
language plpgsql as $$
begin
  if coalesce(current_setting('fa.work_purge', true), '') = 'on' then
    return case when tg_op = 'DELETE' then old else null end;
  end if;
  raise exception 'work_owners: % is allowed only inside owner deletion', tg_op
    using errcode = 'restrict_violation';
end;
$$;

drop trigger if exists work_owners_no_delete on work_owners;
create trigger work_owners_no_delete
  before delete on work_owners
  for each row execute function work_owners_removed_only_by_purge();

drop trigger if exists work_owners_no_truncate on work_owners;
create trigger work_owners_no_truncate
  before truncate on work_owners
  for each statement execute function work_owners_removed_only_by_purge();
