-- Bounded reuse for explicitly public, standalone, SEC-grounded answers.
-- No session identifier or raw question is stored. Corpus/config identities
-- make stale entries unreachable, while application cleanup bounds age/size.
-- Rollback: drop response_cache; this removes only derived cached responses.

create table if not exists response_cache (
  cache_key         text primary key,
  corpus_version_id bigint not null references corpus_versions(id),
  prompt_version    text not null,
  config_version    text not null,
  response          jsonb not null,
  created_at        timestamptz not null default now(),
  expires_at        timestamptz not null,
  last_accessed_at  timestamptz not null default now(),
  hit_count         bigint not null default 0,
  constraint response_cache_key_sha256 check (
    cache_key ~ '^[0-9a-f]{64}$'
  ),
  constraint response_cache_response_object check (
    jsonb_typeof(response) = 'object'
  ),
  constraint response_cache_expiry_order check (expires_at > created_at),
  constraint response_cache_hit_count_nonnegative check (hit_count >= 0)
);

create index if not exists response_cache_expiry
  on response_cache (expires_at, cache_key);
create index if not exists response_cache_lru
  on response_cache (last_accessed_at, cache_key);
