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

## Team spaces

Status (2026-10-15): implemented and tested locally on branch
`build/session-4`; not deployed. Production use needs gate G8 extended to
`sql/work/020_spaces.sql`. Verified identity is gate G11 and does not exist yet.

What it is. A team space is a named group of research accounts. Each member
joins with an invitation code and enters a display name. Names are entered by
members and are not verified: everywhere a name appears, the member's short id
(the first 6 characters of its member id) appears with it. A space stores no
email address and sends no email.

Invitations. An admin creates an invitation code (`fai1_` followed by 52
characters) with a role and an expiry of 1 to 30 days, and hands it over
themselves. The code is shown once; the server keeps only its SHA-256. A code
works once. Unknown, expired, used and revoked codes all get the same "not
found" answer. Codes never appear in URLs, and the log redaction removes
anything shaped like a code (`fai1_…`).

What sharing copies. Sharing copies one exact saved version from your own
account into the space: its full text (including any private notes or working
view it contains), its SHA-256, size, kind, ticker, record and lineage ids,
schema version and the two timestamps. Every copy you share, in any space,
counts against your account's record and character limits, just as your own
saved records do. The copy belongs to the space. Your
later changes in your own account (a newer version, a withdrawal, a new
recovery key, or deleting your account) do not change or remove it. The share
dialog says so before you confirm. The space keeps a permanent trail of what
happened: who shared, requested review, commented, approved or asked for
changes, invited, changed roles, revoked or left, with the time and, for
reviews, the exact SHA-256 reviewed. The trail and the shared copies cannot be
edited; the database rejects every change.

Retraction. The member who shared an item, or an admin, can retract it.
Retraction hides the item's text from every member; the bytes stay in the
space until the space is deleted, and the trail records the retraction.

Revocation and leaving. An admin can revoke a member. From the next request
the revoked member cannot see the space, its items, its trail or its alerts,
including space alerts they received earlier, and gets no new ones. Joining
again needs a new invitation and creates a new membership id, so the trail
keeps the two periods apart. A member who leaves loses access the same way.

Exports. Any member can export a shared item. Only the member who shared it
can export the private version; everyone else gets the client version, which
omits the author's judgment and private notes. Every export names the space,
the sharer, the SHA-256 and the review status; a CSV export repeats them as
extra columns on every row.

Deleting a space. An admin deletes a space with the phrase "delete this space
and its shared research". That removes its shared copies, trail, invitations,
space alert rules and their alerts in one transaction. In a space left without
an admin, its only remaining active member can delete it with the same phrase.
To enforce the limit of 10 new spaces a day, the time of each space you create
is kept for up to two days, even after the space is deleted; it is erased with
your account.

Deleting your account while in spaces. Account deletion (above) also handles
your memberships, in the same transaction. A space where you are the only
active member is deleted with everything in it. In any other space your
membership ends, the trail records that a member was removed, and your display
name and account link are erased from every membership period; items you
shared stay in the space as the team's copy and are shown as shared by
"Deleted member" with your short id. If you were the last admin, the space
continues without an admin: members keep access and nobody can change
membership, but members can leave, and the last one left can delete the
space. The deletion dialog lists both kinds of space before you confirm.
Treating shared research as the team's copy is our reading of an open question
(Q15 in the pending approvals) and may change once it is decided.

## Operator responsibility

Retention is not a background thread in the web process. The operator must
schedule preview/apply runs, monitor them, and repeat bounded batches until all
changed counts are zero. Database backups and external logs have their own
retention policies; this command changes only the application database.
