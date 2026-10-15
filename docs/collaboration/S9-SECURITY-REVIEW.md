# Phase 9 security review: team spaces sharing surface (T11), 2026-10-15

Scope: the phase 9 server on `build/session-4` at `a7eedd3` (server commits `33df962`, `ab035ae`, `4ddd2eb`,
`6d9c7d9`, `09fdfb2`), checked against [PHASE-9-SPEC](PHASE-9-SPEC.md) D9.1–D9.9. Files read in full:
`sql/work/020_spaces.sql`, `fa/user_work/spaces.py`, `spaces_postgres.py`, `spaces_memory.py` (primitives),
`api/routes/spaces.py`, `api/spaces_schemas.py` (limits and patterns), `api/redaction.py`, plus the changed parts of
`fa/user_work/postgres.py`, `store.py`, `fa/alerts/store.py`, `fa/alerts/evaluator.py`, `fa/alerts/rules.py`,
`api/routes/alerts.py` and `rust/fa-desktop-proxy/src/routes.rs` (`git diff 029b354 HEAD`).
Web client: at the time of review the only committed file was `web/src/api/spaces.ts` (commit `0fe66db`).
`web/src/features/spaces/` was not committed yet, so it was not reviewed.

This was a review only. No product file was edited. The throwaway probes live outside the repository in
`$TMPDIR/s9review/` (`test_s9_probe.py`, pytest on the real app with the memory stores and `APP_MODE=demo`, and
`races.py`, threads against the disposable 5434 server in a private `s8_alerts_<hex>` schema built with
`tests/integration/test_alerts_support.create_alert_schema` and dropped at the end). No other database or container
was touched.

Status labels: PROVEN means reproduced by a probe, with its output quoted. BY CODE means the code path was read but
not run.

## Summary

| Severity | Count | Findings |
|---|---|---|
| Critical | 0 | |
| High | 0 | |
| Medium | 2 | F1 per-space write budget can be exhausted by non-members; F2 sharing multiplies storage and rule load beyond every per-owner cap |
| Low | 8 | F3–F10 |
| Info | 6 | I1–I6 |

No cross-space or cross-owner disclosure defect was found. Every id in a path or body is resolved inside the space
named in the path, and membership is re-checked in SQL on every request. A non-member's answer is identical to the
answer for a missing space (body, status and headers). T11's "no open cross-space disclosure defect" condition holds
on this evidence. F1 and F2 are availability defects, not disclosure defects.

## Findings

### F1. MEDIUM: a non-member can exhaust a space's write budget and lock its members out of every write (PROVEN)

- Code: `api/routes/spaces.py:49-52` (`space_write_budget`, keyed only by the path's `space_id`), `:56` (`SPACE_WRITE`),
  `api/routes/alerts.py:38`. The dependency runs before `Spaces.gate`, so it counts requests that then fail with
  `404 space_not_found`.
- Scenario: anyone who knows a space id can do this, and a revoked or departed member always does. Each research
  account has 60 writes a minute (`owner_write_budget`). Dropping `fa_session` gives every request a new session
  budget. Two accounts therefore spend the whole 120-a-minute space budget with requests that all return `404`.
  While that continues, every member gets `429` on every write: sharing, review, comments, invites, role changes,
  revocation and space-rule changes. The attacker needs no membership, and the admin cannot stop it, because a
  space id cannot be changed. Each of those requests also takes `FOR UPDATE` on the space row (see I4).
- Evidence: `test_P1_non_member_exhausts_the_per_space_write_budget` sent 2 × 60 `POST /leave` from two outsider
  accounts. Each request used a fresh session. Next, the admin's own session and owner budgets were cleared, so only the
  per-space budget was left:
  ```text
  P1 outsider statuses {404: 120} admin write -> 429 429 rate_limited
  ```
- Fix: count a write against the space budget only after the caller is shown to be an active member. One option is
  to call the limiter inside the service after `gate`. Another is a cheap non-locking membership read in the
  dependency that skips the limiter for non-members. Key a second limiter on `(space_id, owner_id)`, so one member
  cannot use the whole space's budget either. Keep the per-owner budget as the limit for non-members.

### F2. MEDIUM: sharing and space rules multiply storage and evaluator load beyond the per-owner caps (BY CODE, partly PROVEN)

- Code: `fa/user_work/spaces.py:738-741` (the share quota checks only `item_usage(space)`), `:63-70` (`SpaceLimits`),
  `fa/alerts/store.py:39,42,702-705` (200 rules per space, separate from the 200 per owner).
- Scenario: phase 7 caps an owner at 200,000,000 stored characters. One owner can then:
  - create up to 50 spaces (`memberships_per_owner`), and more than 10 a day through F3;
  - share the same 4,000,000-character record into every space, because uniqueness is per space;
  - fill each space to its own 200,000,000-character cap.

  One anonymous research account can therefore place about 10,000,000,000 characters (about 10 GB or more) in
  `space_items`, 50 times its own cap, at the 60-writes-a-minute owner budget (about 2,500 shares, roughly 45 minutes).
  Space rules behave the same way. There are 200 per space and 50 spaces per owner, so one account can hold 10,000
  active rules, against 200 personal rules. Each space rule fans out to every member, up to 50. `WORK_DATABASE_URL` may be the
  shared Supabase Micro database (see S3 review finding 1). This is the same storage-exhaustion class, now open again
  for a single account.
- Evidence: the share path has no owner-level check (code above). `R3` shows the per-space item quota is enforced
  exactly under concurrency, so this is the quota's design, not a race. `P3` (F3) shows the daily creation cap does
  not bound churn.
- Fix: add per-owner ceilings that span spaces, held under the owner lock that share already can take. Include
  characters shared by this owner across all spaces (for example 2 × the record cap) and active space rules created
  by this owner's memberships (for example counted against `MAX_RULES_PER_OWNER`). Add a global ceiling on
  `space_items` characters. Also consider deduplicating bodies across spaces through a content-addressed table.

### F3. LOW: the 10-spaces-a-day limit resets when spaces are deleted (PROVEN)

- Code: `fa/user_work/spaces_postgres.py:118-121` counts `space_created` events by this owner's members, and
  `fa/user_work/spaces.py:535` relies on that count. A space purge deletes those events, so the count goes down.
  The memory backend behaves the same way.
- Evidence: `test_P3_daily_space_limit_resets_by_deleting_spaces`:
  ```text
  P3 created and deleted 30 spaces in one day; next create -> 201
  ```
- Impact: the daily cap does not bound churn. It feeds F2 (space-rule and item churn) and lets an account create
  spaces without limit at the write budget.
- Fix: count creations in a table that survives the purge. One option is a per-owner counter on `work_owners`, or a
  `space_creations(owner_id, at)` row that cascades only with the owner.

### F4. LOW: the sharer can approve their own item after leaving and rejoining under a new name (PROVEN)

- Code: `fa/user_work/spaces.py:830` compares `item.shared_by` with the caller's current `member_id`. A rejoin creates
  a new `member_id` (D9.1), so the check passes for the same research account.
- Evidence: `test_P2_sharer_rejoins_under_a_new_name_and_approves_own_item`. Ann (author) shares v1 and leaves. An
  admin issues a reviewer invite, and Ann joins with it as "Bob" and approves v1:
  ```text
  P2 decision 201 shared_by Ann 91ddf6 status approved decided_by Bob b22ba9
  ```
  The trail shows two different people, with different names and short ids.
- Impact: this breaks D9.4's "never on an item they shared" for the same account. Because identity is unverified
  (gate G11), a person could also use two research accounts, so this adds no new capability. It does need an
  admin's reviewer invite. Unlike the two-account route, this case is detectable on the server.
- Fix: in `decide`, refuse when the item sharer's membership period and the caller belong to the same `owner_id`
  (look up the `space_members` row of `item.shared_by`). Apply the same comparison wherever "the sharer" is meant:
  `request_review`, `retract` and export's `is_sharer`. After account deletion the sharer's `owner_id` is null, and
  the check then falls back to `member_id`.

### F5. LOW: account deletion racing the evaluator's fan-out deadlocks or fails the evaluator batch (PROVEN)

- Code: `fa/alerts/evaluator.py:139-153` inserts one row per active member. The foreign-key checks take
  `FOR KEY SHARE` on `work_spaces` and on each member's `work_owners` row. `fa/user_work/postgres.py:128-131` and
  `fa/user_work/spaces.py:467-476` take `FOR UPDATE` on the owner first and then on each space. A batch is one
  transaction (`evaluate_discovered`).
- Evidence: in `races.py` R5, the deletion locks owner X. The evaluator insert for a space rule then starts. After
  that, the deletion runs `remove_owner` and commits:
  ```text
  R5 [deleted-owner-joined-later] account deletion: committed | evaluator insert: {'error': 'DeadlockDetected: deadlock detected'}
  R5 [deleted-owner-created-space] account deletion: committed | evaluator insert: {'error': 'ForeignKeyViolation: insert or update on table "alert_events" violates foreign key constraint "alert_events_owner_id_fkey"'}
  ```
- Impact: the whole evaluator batch rolls back. The cursor is not advanced, so the next run repeats it and no event is
  lost, but alerts arrive late and the run is recorded as failed. Postgres chooses the deadlock victim, so the account
  deletion can also be the one that fails, and the user then gets a `500`. Disclosure is not affected.
- Fix: in `remove_owner`, lock the spaces before the owner row. Equivalently, take `lock_owner` after the space locks
  and still before `scrub_owner`. Have the evaluator retry a batch once on `40P01` or `23503`. Alternatively, run
  `_INSERT_EVENT` for space rules under a savepoint and skip the rule for this batch on those errors.

### F6. LOW: display names allow invisible names, look-alikes and fake short-id suffixes (PROVEN)

- Code: `fa/user_work/spaces.py:263-271` blocks only the categories Cc, Cf, Zl, Zp, Cs and Co. `:624` compares names
  with `str.lower`.
- Evidence: `test_P5_display_names_allow_lookalikes_and_invisible_names`, run in a space whose admin is "Ada":
  ```text
  P5 {"'Аda'": 201, "'Adaㅤ'": 201, "'ㅤ'": 201, "'⠀'": 201, "'Áda'": 201, "'ADA'": 'name_taken', "'Ａda'": 201, "'Ada (000000)'": 201}
  ```
  The names accepted include Cyrillic `А`, Hangul filler U+3164 (invisible on its own or as a suffix), braille blank
  U+2800, a combining accent, a full-width `Ａ`, and a name that copies the `(short id)` format.
- Impact: a member can impersonate another member, or appear blank, in the member list, the trail and the export
  provenance. The short id shown beside every name is the only reliable cue (D9.1 and spec scope). This is a
  limitation of names that the spec already labels unverified, so the severity is low.
- Fix: compare uniqueness on `casefold(NFKC(name))` plus a UTS #39 confusable skeleton. Reject default-ignorable and
  blank-looking code points (U+115F, U+1160, U+3164, U+FFA0, U+2800 and the Mn-only names). Require at least one
  letter or digit. Reject a trailing `(` + 6 hex + `)`. Show the short id in a visually separate element, never as
  plain text after the name.

### F7. LOW: comments and review-request text accept bidi overrides and zero-width characters (PROVEN)

- Code: `fa/user_work/spaces.py:274-282` (`_clean_text` normalises to NFC but filters nothing).
- Evidence: `P9 comment with RLO/ZWSP 201` for the comment `"Approved ‮gnirb‬ ​ok"`.
- Impact: trail text can be shown in a different order than its stored bytes, which allows spoofing in a review
  discussion. It stays within the space.
- Fix: reject or strip U+202A–U+202E, U+2066–U+2069, U+200B–U+200F and U+FEFF in `_clean_text`, or render trail
  text with `unicode-bidi: isolate` and show the control characters visibly.

### F8. LOW: in a space without an admin, the last remaining member can neither leave nor delete it (PROVEN)

- Code: `fa/user_work/spaces.py:670-671` (`delete_space_instead`) and `:553` (deleting needs the `manage` capability).
- Evidence: `test_P4_last_member_of_an_adminless_space_is_stuck`. The admin deletes their account (D9.6), and Vic the
  viewer is left:
  ```text
  P4 vic leave 409 delete_space_instead | vic delete 403 role_forbidden
  ```
- Impact: Vic keeps a membership they cannot end, and the space's items and rules stay, except through account
  deletion. This is a data-control and privacy defect for the remaining member, with no cross-tenant effect.
- Fix: in a space that has no active admin, let the sole active member delete it. A more general fix is to let any
  member leave and purge the space when the last active member leaves. Record the rule in D9.6 and PRIVACY.md.

### F9. LOW: CSRF (403) and validation (422) errors on space routes omit `Cache-Control: no-store` (PROVEN)

- Code: `api/session.py:146-150` (`require_csrf` raises without headers) and `api/main.py:90-96` (the
  `RequestValidationError` handler). Both run outside `NoStoreRoute`'s header path.
- Evidence: `test_P10_no_store_on_every_error_shape`:
  ```text
  P10 403 csrf 403 None
  P10 422 body 422 None
  P10 422 path 422 None
  P10 422 export query 422 None
  P10 403 csrf alerts 403 None
  ```
  The 401, 404 and 429 responses and every success response do send `no-store`.
- Impact: these bodies are generic and do not echo input (the 422 handler returns only field locations), so nothing
  sensitive can be cached. The defect is the gap against D9.8's "every response", and T7 asserts no-store only on
  the routed error shapes. The desktop proxy never caches `/api/work` or `/api/alerts` in any case.
- Fix: send `NO_STORE` from `require_csrf` and from the global 422 handler, or add a middleware that sets `no-store`
  on every `/api/work` and `/api/alerts` response. Add the 403 and 422 shapes to the matrix test.

### F10. LOW: CSV exports of a space item carry provenance only in a response header (PROVEN)

- Code: `api/routes/spaces.py:276-277`. The CSV branch returns `work._render_export` without the provenance block,
  which is sent only as `X-Space-Provenance`.
- Evidence: `P6 ... csv 200 provenance in csv body: False header: True`.
- Impact: a saved CSV file loses the space, the sharer, the SHA-256 and the review status. T9 says "exports carry the
  provenance block", so a downstream reader cannot tell an approved version from an unreviewed one.
- Fix: write the provenance lines as leading comment rows, or as a second CSV section, and update `lint_csv`.
  Otherwise refuse CSV for space items until that is done.

## Informational

- **I1. Export audience is a presentation choice, not access control (PROVEN, by design).** The client audience is
  forced and `include` cannot add `judgment` or `notes` (`P6 export 200 client note in export: False`). The same
  member can still read the private notes with `GET …/items/{id}` (`note in GET body: True`). D9.3 states this, and
  the share confirmation must say so. The web dialog should not describe the client export as protecting notes from
  colleagues.
- **I2. Re-sharing the bytes of a retracted item returns the retracted item** (`fa/user_work/spaces.py:726-728`;
  `P8 reshare after retract 200 True True`). Nothing leaks, but the sharer cannot share that exact version again,
  and the API says `200` rather than explaining why. Return `409 item_retracted` instead.
- **I3. SQL-level protection covers only items and events.** `work_spaces` UPDATE is unrestricted
  (`R6 direct UPDATE of work_spaces.next_seq to 1: ALLOWED`). A rewind would make every later write fail on
  `unique (space_id, seq)`. `space_members` and `space_invites` are mutable state tables, so someone with database
  write access could reactivate a revoked member. This needs database access, as S3 finding 4 did. Consider a
  trigger that allows `next_seq` only to increase, and revoke direct DML from the application role on the state
  tables, using security-definer functions instead.
- **I4. Non-members can take the space row lock.** Write routes run `gate(lock=True)`, which runs
  `select … for update` on the space before checking membership (`fa/user_work/spaces.py:413-424`). Anyone who knows
  an id can contend the lock (see F1) and measure the wait, which gives a weak timing signal of existence for a known
  id. Resolve membership first with a plain read, then lock and re-check.
- **I5. Join timing differs between unknown codes and known codes that are no longer valid.** Expired, used and
  revoked codes take a space lock and a second read (`fa/user_work/spaces.py:607-616`). Unknown codes do not.
  The response bodies are identical, the codes carry 256 bits, and attempts are rate limited, so this oracle has no
  practical value. It is recorded for completeness.
- **I6. Read cost grows with space size.** `list_mine` loads every member and item of up to 50 spaces on each
  `GET /api/work/spaces`, and `get_item`/`list_items` load every review event (`fa/user_work/spaces.py:498-518, 701-705`).
  That is bounded (50 × 5,000 rows) but it is per request and unthrottled. Use aggregate queries.

## Checked and found correct

| Area | What was checked | Evidence |
|---|---|---|
| Authorisation | Every space route goes through `gate()`. It resolves the active membership with `space_id = … and owner_id = … and status = 'active'` in the same transaction as the write, after `FOR UPDATE` on the space row. Under READ COMMITTED each later statement sees committed revocations. The capability table in `spaces.py:47-53` matches D9.1 exactly, including retract (own or admin), request review (sharer only), decide (reviewer or admin, never the same member) and export private (this period's sharer only) | code; the builder's 105-case matrix |
| 404 uniformity | Non-member versus missing space, for GET, POST, DELETE and export: identical status, body and `Cache-Control` | `P7 … 404 404 identical` ×6 (DELETE with a bad confirmation answers 422 to both) |
| Id scoping | Item, supersedes, invite revoke, member role and revoke, the event `item_id` filter, and rule pause, resume and withdraw are all looked up inside the path's space. The share source is `work_records where owner_id = caller`. The unscoped `tx.member()` is used only for memory-store event visibility, together with an owner and status check | code (`spaces_postgres.py:90-197`, `store.py:203-210, 723`) |
| Personal and space rules | Personal pause, withdraw and changes on a space rule answer 404, and the personal list never shows space rules. Space-rule routes filter `space_id = path` | `P9 personal path on space rule pause 404`, `withdraw 404`, `changes 404`, `list contains space rule False` |
| Single-use invites | 10 owners join with one code at once | `R1 … {'err:invite_not_found': 9, 'ok': 1}` |
| Last admin | leave/leave, demote/demote, revoke/revoke and leave/demote, each raced 10 times on Postgres | `R2 … spaces left with members but zero admins: 0` |
| Quotas under races | 12 shares against an items quota of 5; one owner joining two spaces at its membership limit; 6 creates against a daily limit of 2 | `R3 … items stored: 5`; `R4 … {'err:space_limit': 1, 'ok': 1}`; `R4b … {'ok': 2, 'err:space_limit': 4}` |
| Lock order | Join, create and account deletion take the owner lock, then space locks in `space_id` order. Every other write takes only the space lock. Share reads the source record without a lock. No application-level cycle was found. The only cycle comes from the FK locks in the evaluator (F5) | code |
| Revocation and alerts | `_INSERT_EVENT` joins active members inside the insert statement. The inbox, `mark_shown` and `mark_read` add `space_id is null or exists (active membership with this member_id and owner_id)`. The desktop notifier polls the same inbox. A rejoin gets a new `member_id`, and earlier events stay hidden. Events of deleted owners cascade with `alert_events.owner_id` (`018:44`) | code; the builder's T6 Postgres test |
| Invite tokens | `secrets.token_bytes(32)` base32 (256 bits), only the SHA-256 is stored, the `code_hash` column is unique and 32 bytes, the code never appears in a URL or a list response, and the 422 handler does not echo the body (`P7 join missing-name echo: False`, `j3 echo: False`). `fai1_` is redacted before `fa1_`. Join shares the link budget (5 a minute per session, 30 an hour per address; `Fly-Client-IP` is trusted only on Fly since the S3 fix) | code, P7 |
| Caching | All 8 new GET templates are classified `Never`, under `NEVER_PREFIXES`. The S3 path-normalisation defect is fixed (`routes.rs:209-218`). No `@cached` or `cached_calendar_read` service touches space data, and only the work store, the spaces modules, the alert store and the evaluator reference the new tables | grep over `fa/` and `api/` |
| Exports | Non-sharers are forced to `client`, and `include` drops `judgment` and `notes`. A retracted item answers `409`. Provenance names pass through `md_text` and `html.escape`. `X-Space-Provenance` is `json.dumps(ensure_ascii=True)`, so it cannot inject CR or LF. The `Content-Disposition` filename is the item UUID | code, P6 |
| Data safety | Items and events reject every UPDATE, and DELETE or TRUNCATE outside the flag (builder T4). The purge flag is set only with `is_local = true` (two call sites), and it no longer applies after commit (`R6 … RestrictViolation`). D9.6 nulls `owner_id` and `display_name` on every membership period, purges sole-member spaces under the lock, and serialises concurrent deletions by members of the same space through the space lock | code, R6 |
| Input bounds | Names are 1–80 and 1–60 characters after NFC (with a schema pre-cap of 200), text is 4,000 characters checked after NFC with a matching DB check, `seen_seq` is at least 0, list limits are at most 200, path ids must be UUIDs, and space-rule params go through phase 8 validation (`P9 space rule create 422 …items must be a non-empty list…`). `data` jsonb is built only by the server | code, P9 |
| Web client `0fe66db` | `web/src/api/spaces.ts` puts the code only in the join POST body, applies `encodeURIComponent` to every path segment, sends the CSRF header on writes, uses `credentials: "same-origin"`, and never logs or stores a code | code |

## Restrictions to record until fixed

- F1 and F2: do not enable spaces on a production database that is shared with the corpus until there is a
  member-only space budget and per-owner ceilings that span spaces (gate G8 extended to 020 already blocks
  production use).
- F4: the approval trail's two-person guarantee holds only between distinct research accounts, and with unverified
  identity (G11) not between distinct people. Say so beside the approval chip.
- F6: until names are hardened, the UI must always show the short id in a separate visual element.
