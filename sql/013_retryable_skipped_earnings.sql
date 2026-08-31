-- Index the bounded recovery path for earnings exhibits missed during discovery.
-- Rollback: recreate filings_claimable with the pre-013 predicate after workers
-- stop reclaiming retryable skipped 8-K rows. Filing data is unchanged.

drop index if exists filings_claimable;

create index filings_claimable
  on filings (cik, next_retry_at, filing_date desc)
  where status in ('pending', 'failed', 'processing')
     or (status = 'skipped' and form = '8-K');
