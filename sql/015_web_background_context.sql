-- Per-company newsroom trust and the web-background cache.
--
-- website_domain is captured from SEC submissions at ingest time and makes a
-- company's own newsroom a credible web-background source for that company.
-- enrichment_cache stores finished background cards keyed by question intent
-- so repeated questions never re-pay the slowest, priciest model call.

alter table companies add column if not exists website_domain text;

create table if not exists enrichment_cache (
    cache_key  text primary key,
    payload    jsonb not null,
    created_at timestamptz not null default now()
);

create index if not exists enrichment_cache_created
    on enrichment_cache (created_at);
