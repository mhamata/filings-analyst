# Privacy and retention

Filings Analyst stores only a one-way, stable identifier for a browser
conversation in its query and quota records. Migration 007 converts legacy
query-log identifiers in place. Migration 012 converts legacy LangGraph thread
identifiers in all checkpoint tables and installs compatibility triggers on
tables that already exist. New checkpoint tables are created only by the new
application, which already supplies the hashed identifier. API keys remain
request-scoped and are never part of query logs, checkpoints, cache keys,
cache values, or operational events.

Query telemetry is retained for operational and evaluation analysis. After 30
days, the default cleanup policy replaces the question with a fixed retention
marker, clears the answer, and replaces citations with an empty list. Routing,
latency, usage, model/configuration provenance, corpus version, ticker metadata,
and attached thumbs ratings remain available. A bounded categorical negative
feedback reason may remain for aggregate quality analysis; the optional
free-text feedback comment is cleared with the query content. The removed
content cannot be restored from the application database.

Conversation checkpoints have a separate 30-day default. A thread becomes
eligible only when its newest checkpoint is older than the cutoff. Cleanup
removes checkpoint writes and blobs before checkpoint records, in resumable
row-bounded batches. A partially completed batch remains eligible on the next
run; active threads are not selected. Timestamp parsing is fail-safe: malformed
or missing checkpoint timestamps are treated as ancient for retention
selection, while any valid recent checkpoint still protects the whole thread.
One corrupt row therefore cannot abort cleanup for every healthy thread.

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
The initial upgrade through migrations 007 and 012 requires the stopped-traffic
window documented in `DEPLOY.md`; this prevents old instances from creating raw
identifiers during the irreversible backfill.

## Standalone response cache

Migration 009 adds a separate derived-answer cache. It is not a conversation
cache. The application can use it only when a caller explicitly marks a
question standalone and public; conversation, BYOK, web-enriched, and
evaluation requests are ineligible.

The cache key is a SHA-256 over normalized request and corpus/config identity.
The table stores no session identifier and no raw question. A value contains
only a successful SEC-cited terminal response. Corpus and configuration
changes make older keys unreachable. Entries expire after
`RESPONSE_CACHE_TTL_SECONDS` (default 3,600 seconds), are capped by
`RESPONSE_CACHE_MAX_ENTRIES` (default 1,000), and are removed in bounded
TTL/LRU cleanup batches during cache operations. This is separate from the
30-day query/checkpoint retention command.

## Feedback detail

Migration 011 permits a negative rating to carry one reason from this bounded
vocabulary: `incorrect`, `missing_or_wrong_source`, `incomplete`, `unclear`,
`outdated`, or `other`. Its optional comment is limited to 1,000 characters.
Positive feedback cannot carry negative reason/comment detail. The database
enforces these bounds for new or updated rows, and the UI reports a save
failure instead of pretending feedback was stored.

## Research account and deletion

Status 2026-10-15: implemented and tested on a disposable database; not
deployed. Production use needs gate G8 (applying `sql/017_user_work.sql` to the
production database). Until `WORK_STORE_ENABLED=1` is set in live mode the
server stores no research work.

What it is. A research account keeps saved research (investigation updates,
note versions, thesis checklists and their grades, terminal layouts, saved
answers and pins) on the server so it survives cleared site data and opens on
another device. It holds no personal data: no name, email or password. It is
identified by a recovery key the user is shown once (`fa1_` followed by 52
characters). The server stores only the SHA-256 of that key, so it cannot show
the key again; losing the key and every linked device means losing access.
Each linked browser holds a signed `fa_owner` cookie (HttpOnly, SameSite=Lax,
400 days). It is not an identity check, team access or reviewer approval.

What is stored. Each saved record is the exact text the browser saved, with
its SHA-256, size, kind, ticker, record and parent ids, and two timestamps
(the browser's and the server's). Records are immutable: the database rejects
every change. "Withdraw" hides a record by adding a withdrawal marker; it does
not remove the original. Demo mode keeps records in server memory only and
says so; they are lost when the server restarts.

Keys and cookies in logs. Recovery keys and owner cookie values never appear
in URLs, and the log redaction that removes OpenAI keys also removes anything
shaped like a recovery key (`fa1_…`) or an owner cookie value. Owner responses
are sent with `Cache-Control: no-store`.

Deleting the account. `DELETE /api/work/owner` with the confirmation phrase
"delete all my saved research" removes the account and everything it holds
(records, and the watchlists, alert rules and alert events that reference it)
in one database transaction. This is the only path that deletes saved research,
and only the account holder can trigger it from a linked device; there is no
operator retention job for this data. Database backups keep their own
retention, as above. Signing out other devices (rotating the key with "sign out
other devices") makes every older cookie stop working; unlinking clears the
cookie on one device and deletes nothing.

## Operator responsibility

Retention is not a background thread in the web process. The operator must
schedule preview/apply runs, monitor them, and repeat bounded batches until all
changed counts are zero. Database backups and external logs have their own
retention policies; this command changes only the application database.
