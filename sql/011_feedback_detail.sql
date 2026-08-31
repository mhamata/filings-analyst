-- Bounded categorical and free-text feedback for answer-quality recovery.
-- Existing binary ratings remain valid. Free text follows query-content
-- retention and is cleared when its parent query is redacted.
-- Rollback: drop the named constraints, then drop ratings.reason_code. Existing
-- comment data predates this migration and is not changed by rollback.

alter table ratings add column if not exists reason_code text;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'ratings_reason_code_valid'
      and conrelid = 'ratings'::regclass
  ) then
    alter table ratings add constraint ratings_reason_code_valid
      check (
        reason_code is null or reason_code in (
          'incorrect', 'missing_or_wrong_source', 'incomplete',
          'unclear', 'outdated', 'other'
        )
      ) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'ratings_comment_length_valid'
      and conrelid = 'ratings'::regclass
  ) then
    -- NOT VALID preserves unknown legacy comments while still enforcing this
    -- bound for every new or updated row.
    alter table ratings add constraint ratings_comment_length_valid
      check (comment is null or char_length(comment) <= 1000) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'ratings_positive_detail_empty'
      and conrelid = 'ratings'::regclass
  ) then
    alter table ratings add constraint ratings_positive_detail_empty
      check (value = -1 or (reason_code is null and comment is null)) not valid;
  end if;
end
$$;

alter table ratings validate constraint ratings_reason_code_valid;
