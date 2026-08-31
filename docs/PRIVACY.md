# Privacy and retention

Filings Analyst stores only a one-way, stable identifier for a browser
conversation. Migration 007 converts legacy query-log identifiers in place;
new raw browser conversation IDs are not written to query logs or LangGraph
checkpoint tables. API keys remain request-scoped and are never part of either
store.

Query telemetry is retained for operational and evaluation analysis. After 30
days, the default cleanup policy replaces the question with a fixed retention
marker, clears the answer, and replaces citations with an empty list. Routing,
latency, usage, model/configuration provenance, corpus version, ticker metadata,
and attached thumbs ratings remain available. The removed content cannot be
restored from the application database.

Conversation checkpoints have a separate 30-day default. A thread becomes
eligible only when its newest checkpoint is older than the cutoff. Cleanup
removes checkpoint writes and blobs before checkpoint records, in resumable
row-bounded batches. A partially completed batch remains eligible on the next
run; active threads are not selected.

## Configuration

The operator command reads these optional environment variables:

| Variable | Default | Meaning |
| --- | ---: | --- |
| `QUERY_CONTENT_RETENTION_DAYS` | `30` | Age before raw query content is redacted |
| `CHECKPOINT_RETENTION_DAYS` | `30` | Age of the newest checkpoint before a thread is deleted |
| `RETENTION_BATCH_SIZE` | `250` | Maximum rows changed per table in one run; accepted range is 1–5,000 |

Values must be positive integers. Retention is performed only when an operator
runs or schedules the command; configuration alone does not delete data.

## Operator commands

Preview all currently eligible rows without changing the database:

```bash
python -m fa.privacy cleanup
```

Apply one bounded batch:

```bash
python -m fa.privacy cleanup --apply
```

Intervals and batch size can be overridden for one invocation:

```bash
python -m fa.privacy cleanup --query-days 14 --checkpoint-days 7 --batch-size 100 --apply
```

The command emits JSON counts. Repeat applied runs until all changed-row counts
are zero. Apply SQL migrations before running cleanup; migration
`007_privacy_retention.sql` adds the query redaction state and due-row index.
