-- Every verifier decision, stored beside the query it belongs to, so the rules
-- can be graded (was the pass or fail correct?) instead of tuned by anecdote.
-- Text columns follow the query log's retention: the redaction job clears
-- them when it clears the parent query.
create table if not exists rule_events (
  id                bigserial primary key,
  query_id          bigint not null references queries(id) on delete cascade,
  created_at        timestamptz not null default now(),
  rule              text not null,
  decision          text not null check (decision in ('pass', 'fail')),
  sentence          text,
  token             text,
  reason            text,
  block_n           integer,
  path              text,
  evidence          text,
  figures_present   boolean,
  quote_covered     boolean,
  prompt_version    text,
  corpus_version_id bigint
);
create index if not exists rule_events_rule_decision_idx on rule_events (rule, decision, created_at desc);
create index if not exists rule_events_query_idx on rule_events (query_id);
