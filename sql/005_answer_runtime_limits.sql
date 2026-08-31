-- Answer-runtime usage accounting. Migration 003 introduced session_usage;
-- this immutable follow-up adds the access path used by the cross-session
-- operator daily-spend gate without rewriting applied history.

create index if not exists session_usage_daily_spend
  on session_usage (window_start) include (cost_usd);

create index if not exists queries_session_recent
  on queries (session_id, created_at desc);

comment on column session_usage.session_id is
  'Non-reversible SHA-256 payer identity for daily quota accounting; never a raw API key.';
