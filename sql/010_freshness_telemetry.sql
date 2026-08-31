-- Preserve the exact SEC acceptance timestamp needed to measure ingestion lag.
-- Existing filings remain nullable because older rows cannot be assigned a
-- trustworthy acceptance time retroactively without reading the SEC source.
-- Rollback: drop the index, then drop filings.acceptance_datetime. Export any
-- accumulated measurements first if historical freshness is still required.

alter table filings
  add column if not exists acceptance_datetime timestamptz;

create index if not exists filings_freshness_recent
  on filings (ingested_at desc, form)
  where status = 'ingested';

comment on column filings.acceptance_datetime is
  'Exact acceptanceDateTime published by SEC submissions; null means unmeasured';
