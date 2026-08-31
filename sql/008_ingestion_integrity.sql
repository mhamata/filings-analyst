-- Ingestion identities and row-level integrity guardrails.
-- Rollback: drop the named constraints and company_tickers only after callers
-- have returned to companies.ticker-only lookup. Existing company rows are not
-- rewritten or removed by this migration.

create table if not exists company_tickers (
  ticker     text primary key,
  cik        bigint not null references companies(cik) on delete cascade,
  is_primary boolean not null default false,
  added_at   timestamptz not null default now(),
  constraint company_tickers_normalized_valid
    check (ticker = upper(btrim(ticker)) and length(ticker) > 0)
);

insert into company_tickers (ticker, cik, is_primary)
select upper(btrim(ticker)), cik, true
from companies
on conflict (ticker) do nothing;

create index if not exists company_tickers_cik on company_tickers (cik, ticker);
create unique index if not exists company_tickers_one_primary_per_cik
  on company_tickers (cik) where is_primary;

-- Composite identities let foreign keys verify the denormalized provenance
-- carried on chunks and provisional facts.
create unique index if not exists filings_accession_cik_identity
  on filings (accession, cik);
create unique index if not exists filings_chunk_identity
  on filings (accession, cik, form, filing_date);

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'ratings_value_valid'
      and conrelid = 'ratings'::regclass
  ) then
    alter table ratings add constraint ratings_value_valid
      check (value in (-1, 1)) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'pr_facts_confidence_valid'
      and conrelid = 'pr_facts'::regclass
  ) then
    alter table pr_facts add constraint pr_facts_confidence_valid
      check (confidence >= 0 and confidence <= 1) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'chunks_token_count_valid'
      and conrelid = 'chunks'::regclass
  ) then
    alter table chunks add constraint chunks_token_count_valid
      check (token_count >= 0) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'chunks_parent_range_valid'
      and conrelid = 'chunks'::regclass
  ) then
    alter table chunks add constraint chunks_parent_range_valid
      check (
        ordinal >= 0
        and parent_start >= 0
        and parent_start <= ordinal
        and ordinal <= parent_end
      ) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'filings_status_valid'
      and conrelid = 'filings'::regclass
  ) then
    alter table filings add constraint filings_status_valid
      check (status in ('pending', 'processing', 'ingested', 'skipped', 'failed'))
      not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'pr_facts_reconciliation_status_valid'
      and conrelid = 'pr_facts'::regclass
  ) then
    alter table pr_facts add constraint pr_facts_reconciliation_status_valid
      check (reconciliation_status in (
        'pending', 'awaiting_tier1', 'superseded_confirmed', 'superseded_conflict'
      )) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'queries_counts_valid'
      and conrelid = 'queries'::regclass
  ) then
    alter table queries add constraint queries_counts_valid
      check (
        (latency_ms is null or latency_ms >= 0)
        and (cost_usd is null or cost_usd >= 0)
      ) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'queries_source_state_valid'
      and conrelid = 'queries'::regclass
  ) then
    alter table queries add constraint queries_source_state_valid
      check (source_state is null or source_state in (
        'unavailable', 'filings_plus_web_background', 'tier_1_xbrl',
        'tier_2_press_release', 'sec_filing_text', 'policy_refusal', 'live_corpus'
      )) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'queries_usage_counts_valid'
      and conrelid = 'queries'::regclass
  ) then
    alter table queries add constraint queries_usage_counts_valid
      check (
        usage is null
        or case
          when jsonb_typeof(usage) = 'object'
          then case
            when (not (usage ? 'input_tokens')
                   or jsonb_typeof(usage -> 'input_tokens') = 'number')
              and (not (usage ? 'output_tokens')
                   or jsonb_typeof(usage -> 'output_tokens') = 'number')
              and (not (usage ? 'total_tokens')
                   or jsonb_typeof(usage -> 'total_tokens') = 'number')
            then (not (usage ? 'input_tokens')
                    or (usage ->> 'input_tokens')::numeric >= 0)
              and (not (usage ? 'output_tokens')
                    or (usage ->> 'output_tokens')::numeric >= 0)
              and (not (usage ? 'total_tokens')
                    or (usage ->> 'total_tokens')::numeric >= 0)
            else false
          end
          else false
        end
      ) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'session_usage_counts_valid'
      and conrelid = 'session_usage'::regclass
  ) then
    alter table session_usage add constraint session_usage_counts_valid
      check (question_count >= 0 and token_count >= 0 and cost_usd >= 0) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'chunks_filing_identity_valid'
      and conrelid = 'chunks'::regclass
  ) then
    alter table chunks add constraint chunks_filing_identity_valid
      foreign key (accession, cik, form, filing_date)
      references filings (accession, cik, form, filing_date) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'pr_facts_filing_identity_valid'
      and conrelid = 'pr_facts'::regclass
  ) then
    alter table pr_facts add constraint pr_facts_filing_identity_valid
      foreign key (accession, cik) references filings (accession, cik) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint
    where conname = 'facts_company_identity_valid'
      and conrelid = 'facts'::regclass
  ) then
    alter table facts add constraint facts_company_identity_valid
      foreign key (cik) references companies (cik) not valid;
  end if;
end
$$;

alter table ratings validate constraint ratings_value_valid;
alter table pr_facts validate constraint pr_facts_confidence_valid;
alter table chunks validate constraint chunks_token_count_valid;
alter table chunks validate constraint chunks_parent_range_valid;
alter table filings validate constraint filings_status_valid;
alter table pr_facts validate constraint pr_facts_reconciliation_status_valid;
alter table queries validate constraint queries_counts_valid;
alter table queries validate constraint queries_source_state_valid;
alter table queries validate constraint queries_usage_counts_valid;
alter table session_usage validate constraint session_usage_counts_valid;
alter table chunks validate constraint chunks_filing_identity_valid;
alter table pr_facts validate constraint pr_facts_filing_identity_valid;
alter table facts validate constraint facts_company_identity_valid;
