-- Bound filing retries and distinguish transient from permanent failures.
-- Rollback: drop retryable and max_attempts after workers stop using them.

alter table filings add column if not exists retryable boolean not null default true;
alter table filings add column if not exists max_attempts int not null default 3;

create index if not exists filings_claimable
  on filings (cik, next_retry_at, filing_date desc)
  where status in ('pending', 'failed', 'processing');
