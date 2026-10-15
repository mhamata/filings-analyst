# S9 server report: team spaces, roles, sharing, review trails, revocation

Written 2026-10-15 by the phase 9 server builder, branch `build/session-4`.
Spec: [PHASE-9-SPEC](PHASE-9-SPEC.md) (D9.1–D9.9). Inventory: [S9-INVENTORY](S9-INVENTORY.md).

**State.** Implemented and verified locally (unit tests on the memory stores,
integration tests on the disposable Postgres `fa-s3-workdb`). Not deployed,
not pushed. Production use needs gate G8 extended to `sql/work/020_spaces.sql`;
verified identity is gate G11. T10 (web), T11 (independent security review) and
T12 (goal item 12 record) belong to other workers and are not covered here.

## Commits

| Commit | What |
|---|---|
| `33df962` | `sql/work/020_spaces.sql`; evaluator `_INSERT_EVENT` fan-out and `ON CONFLICT (rule_id, owner_id, dedupe_key)`; `Rule.space_id`; `_finish_run` counts space rules as `space:<id>`; migration-ledger test lists 020 |
| `ab035ae` | Spaces service (`fa/user_work/spaces.py`, `spaces_memory.py`, `spaces_postgres.py`), both work stores, D9.6 in both `delete_owner`s, alert-store space rules and membership-gated inbox/shown/read, routes (`api/routes/spaces.py`, alerts space-rule routes), `api/spaces_schemas.py`, redaction of `fai1_`, router registration, memory/API tests |
| `4ddd2eb` | Postgres integration tests |
| `6d9c7d9` | Desktop proxy: new GET rows (`Never`), refreshed route snapshot, `team_space_routes_are_never_cached` |
| `09fdfb2` | Regenerated `web/src/api/types.ts` |
| `d7f70ad` | `docs/PRIVACY.md` "Team spaces" section |
| (this report) | `docs/collaboration/S9-SERVER-REPORT.md` |

## What was built

**Migration 020** (additive and idempotent, applied twice in every integration schema; 017–019 untouched):
`work_spaces` (purge-only delete), `space_members` (partial unique indexes on
active `(space_id, owner_id)` and `(space_id, lower(display_name))`, owner FK
`on delete set null`), `space_invites` (`code_hash bytea unique`, 32 bytes),
`space_items` (017's digest and size checks, unique `(space_id, body_sha256)`),
`space_events` (unique `(space_id, seq)`, kind list from D9.4). One trigger
function `space_records_immutable()` rejects every UPDATE on items and events and
allows DELETE/TRUNCATE only under `fa.work_purge`. `alert_rules.space_id`
(cascade), nullable `owner_id`, checks `alert_rules_one_principal` and
`alert_rules_space_kind`. `alert_events.space_id`/`member_id`, unique index
`(rule_id, owner_id, dedupe_key)` replacing `alert_events_rule_id_dedupe_key_key`.

**One rule layer, two backends (D9.9).** `fa/user_work/spaces.py` holds every
D9.1–D9.6 rule once; `SpaceTx` primitives are implemented in memory (under the
memory store's lock, with rollback of a refused write) and on Postgres (one
connection = one transaction). `MemoryWorkStore.spaces` and
`PostgresWorkStore.spaces` expose it. Each write: `select … from work_spaces …
for update` → active membership and role resolved in SQL inside the transaction
→ checks → writes → exactly one `space_events` row with `seq` taken from
`next_seq` (`update … returning next_seq - 1`). Reads resolve membership in the
same transaction without the lock. Nothing caches a membership.

**Routes (D9.8)** — `api/routes/spaces.py` under `/api/work/spaces` and space
rules in `api/routes/alerts.py` under `/api/alerts/spaces/{space_id}/rules`.
`NoStoreRoute` everywhere; writes use CSRF + session budget + owner budget +
per-space budget (120/min, `space_write_budget`); join also uses
`work._check_link_budget` (5/min/session, 30/h/address). Error envelope as in
work.py, with extra fields where useful (`latest_seq` on `stale_review`,
`sha256` on `version_mismatch`).

Error codes for the web builder: `space_not_found` 404, `role_forbidden` 403,
`self_review` 403, `invite_not_found` 404, `item_not_found` 404,
`member_not_found` 404, `not_found` 404 (record to share; space rule),
`already_member` 409, `name_taken` 409, `last_admin` 409,
`delete_space_instead` 409, `version_mismatch` 409, `stale_review` 409,
`item_retracted` 409, `record_withdrawn` 409, `invite_used` 409,
`space_limit` 413, `alert_quota` 413 (200 rules per space), `invalid_request`
/ `invalid_alert_request` 422, `confirmation_required` 422,
`unsupported_export` 422, `rate_limited` 429.

`GET /api/work/spaces` entries carry `has_admin`, `sole_admin`, `sole_member`
and `my_item_count`, which the account-deletion dialog needs for the D9.6
warnings. Every member reference has `member_id`, `short_id` (6 hex),
`display_name` ("Deleted member" after deletion), `deleted`, `name_verified:
false`.

**Alerts.** `_INSERT_EVENT` left-joins `space_members` (active, owner not null)
and inserts one row per active member in the same statement; personal rules
are unchanged (one row, same dedupe). Inbox, `shown` and `read` (both stores)
add `space_id is null or exists (active membership with this member_id and
owner_id)`; events carry `space_id` and `space_name`. Space-rule changes append
`rule_created/paused/resumed/withdrawn` to `space_events` in the rule's
transaction (Postgres) and never touch `alert_rule_changes`. Thesis kind is
refused for space rules (schema `SpaceRuleIn`, store check and DB check).
`_finish_run` attributes active space rules to `space:<space_id>`.

**Export.** `GET …/items/{item_id}/export` reuses the phase 7 renderers and
inserts a "Provenance" section (space, sharer with short id and the
"not verified" note, item SHA-256, review status with reviewer, time and the
decision's SHA-256, and the "approved version is older" note). `audience=private`
is honoured only for the sharer's own membership period; anyone else gets
`client` and their `include` loses `judgment`/`notes`. `X-Export-Audience`
reports the rendered audience.

**Redaction.** `api/redaction.py` replaces `fai1_…` with `fai1_***` (applied
before the `fa1_` rule).

## Acceptance evidence (server side)

Test files: `tests/test_spaces_api.py` (129 tests: 105 role-matrix cases + 24),
`tests/integration/test_spaces_database.py` (19 tests).

| Check | Evidence |
|---|---|
| T1 | `test_a_creator_is_the_first_admin_and_can_list_read_and_delete_the_space`, `test_space_limits_are_enforced` (spaces/day, pending invites, members/space, items/space), `test_names_are_trimmed_normalised_bounded_and_unique_among_active_members`, `test_spaces_need_a_research_account`; Postgres: `test_spaces_are_created_listed_read_and_deleted_on_postgres`, `test_the_daily_space_limit_holds_on_postgres` |
| T2 | `test_the_role_matrix_holds_for_every_endpoint` — 21 endpoints × {viewer, author, reviewer, admin, non-member} = 105 cases, asserting 403 `role_forbidden` for members lacking the capability, 404 `space_not_found` for non-members, and `no-store` on every response; `test_the_matrix_lists_every_space_route` (fails if a space route is added without a matrix row; resume is covered by the next test); `test_the_last_admin_cannot_leave_demote_or_be_revoked_and_the_sole_member_deletes_instead`; `test_an_admins_pending_invites_are_revoked_when_the_admin_role_ends`; `test_space_rules_pause_resume_and_withdraw_write_the_trail_and_refuse_thesis_rules` |
| T3 | `test_a_shared_item_is_the_exact_version_and_survives_everything_the_sharer_does` (wrong SHA 409, same bytes 200, then withdrawal, new version, key rotation with sign-out, account deletion: body and SHA identical); `test_withdrawn_and_unshareable_records_cannot_be_shared`; Postgres `test_a_shared_item_is_byte_identical_whatever_the_sharer_does_later` |
| T4 | Postgres `test_the_trail_and_items_reject_direct_sql_changes_outside_the_purge_flag` (6 cases: UPDATE/DELETE/TRUNCATE × events/items; UPDATE refused even under the flag, DELETE/TRUNCATE allowed only under it), `test_a_space_row_is_removed_only_by_a_purge`, `test_every_write_appends_exactly_one_event_with_the_next_seq` (13 writes → seq 1..13, `next_seq` 14) |
| T5 | `test_a_new_version_never_inherits_the_earlier_approval` (v2 `not_submitted`, v1 approved with `decision_sha256`, `superseded_by`, `approved_version_is_older`), `test_supersedes_must_name_the_same_members_item_in_the_same_lineage`, `test_decisions_check_the_version_staleness_self_review_and_retraction`; Postgres `test_a_new_version_starts_unreviewed_on_postgres` |
| T6 | `test_revocation_stops_access_and_alerts_and_rejoining_gives_a_new_member_id` (404 on space, items, item, events, export, rules; empty space list and inbox; shown/read 404; no new fan-out; rejoin = new member id, old alerts stay hidden); Postgres `test_revocation_stops_space_alert_delivery_through_the_evaluator_insert` (runs `evaluator._INSERT_EVENT` itself: 4 rows, then 3 after revocation, none for the revoked owner; inbox/`mark_shown`/`mark_read` refuse earlier events), `test_personal_rules_still_write_one_event_per_dedupe_key`, `test_a_space_rule_is_never_a_thesis_rule_and_has_exactly_one_principal` |
| T7 | `test_ids_from_another_space_answer_404_through_this_spaces_paths` (item, export, events filter, comment, retract, invite, member role/revoke, rule; space B and a random space id); Postgres `test_ids_from_another_space_are_not_found_on_postgres`; no-store asserted in all 105 matrix cases plus exports; `test_only_the_work_store_spaces_and_alerts_code_reference_the_space_tables` (scans `fa/` and `api/`); `test_exports_by_anyone_but_the_sharer_are_forced_to_the_client_audience_with_provenance`; `test_invitation_codes_are_redacted_from_logs`; desktop proxy `team_space_routes_are_never_cached` and `every_get_route_is_classified_exactly_once` |
| T8 | Postgres, threads: `test_concurrent_decisions_are_serialised_and_a_stale_one_is_refused_until_reread`, `test_a_revocation_racing_writes_never_leaves_a_write_after_it` (author comments in a loop while the admin revokes; no event by that member after the `member_revoked` seq) |
| T9 | `test_items_and_events_carry_attribution_and_time` (gap-free seq, actor id/short id/name/time on every event, item_sha256), `test_account_deletion_purges_a_sole_member_space_and_leaves_others_without_an_admin` ("Deleted member", `has_admin: false`, nobody can invite), export provenance test above; Postgres `test_account_deletion_purges_sole_member_spaces_and_scrubs_names_elsewhere` |

## Commands and results (final run after all commits)

```bash
PY="/Users/zazu/Desktop/Projects/Stock Filing app/.venv/bin/python"
export TEST_DATABASE_URL='postgresql://filings:filings_local_only@127.0.0.1:5434/filings_analyst_test'
OPENAI_API_KEY="" $PY -m pytest tests --ignore=tests/integration -q -p no:cacheprovider      # 6847 passed, 32 skipped, 0 failed (193.6 s)
OPENAI_API_KEY="" $PY -m pytest tests/test_user_work_*.py tests/test_work_abuse_limits.py tests/test_alerts_*.py \
  tests/test_spaces_api.py tests/integration/test_user_work_*_database.py tests/integration/test_alert*_database.py \
  tests/integration/test_spaces_database.py -q -p no:cacheprovider                         # 636 passed, 0 failed (22.1 s; 488 before this slice)
OPENAI_API_KEY="" $PY -m pytest tests/integration -q -p no:cacheprovider                    # 115 passed, 0 failed (13.8 s)
cd rust && CARGO_TARGET_DIR="$PWD/target-s4server" cargo test -p fa-desktop-proxy           # 47 passed, 0 failed
CARGO_TARGET_DIR="$PWD/target-s4server" cargo clippy -p fa-desktop-proxy --all-targets -- -D warnings   # clean
cargo fmt -p fa-desktop-proxy -- --check                                                    # clean
$PY -m api.openapi > web/openapi.json && (cd web && npm ci && npm run types && npx tsc -b) # tsc clean
```

Logs (this machine): `$TMPDIR/s9-unit-final.log`, `$TMPDIR/s9-subset-final.log`,
`$TMPDIR/s9-integration-final.log`, `$TMPDIR/cargo.log`, `$TMPDIR/clippy.log`.

**Lint.** `ruff` is not installed in the project venv and neither `Makefile` nor
`.github/workflows/ci.yml` runs it. A cached ruff 0.16.9 with its default
(user-level) configuration reports 1801 pre-existing findings repo-wide, so it is
not the project's gate. On every file this slice changed,
`ruff check --isolated --select F,E9,W6,B006,B023 --line-length 120` passes.

## Deviations and interpretations (conservative readings)

1. **T8 "both recorded".** D9.4 makes a decision stale when another member's
   decision has `seq > seen_seq`. Two reviewers deciding at once with the same
   `seen_seq` therefore cannot both succeed: one is recorded, the other gets
   `409 stale_review` with `latest_seq`, and its retry with that `seen_seq` is
   recorded. The test asserts exactly this (two decisions, distinct seq,
   status = the later one). Question below.
2. **Last admin demoting themselves as the sole member** returns `409 last_admin`
   (D9.1 only requires it "while it has other active members").
3. **Retracted items** refuse comments, review requests, decisions and exports
   (`409 item_retracted`), and retracting twice is `409 item_retracted`.
4. **Rejoined members** do not see space alerts delivered to their earlier
   membership period (visibility is bound to the receiving `member_id`).
5. **One event per write.** When an admin role ends (role change, revocation,
   leaving, removal) the member's pending invites are revoked in the same
   transaction and listed in that event's `data.revoked_invites`, rather than as
   separate `invite_revoked` events, so T4's "exactly one event per write" holds.
6. **Space export default audience is `client`** (the personal export default is
   `private`); the sharer must ask for `private`.
7. **CSV exports** carry the provenance in the `X-Space-Provenance` header
   (ASCII JSON list) because the CSV column layout is fixed; md and html carry a
   "Provenance" section.
8. **Limits** answer `413 space_limit` (including the daily space-creation
   limit, which counts `space_created` events by the owner's membership periods).
9. **`web/openapi.json` is gitignored**; it was regenerated locally to produce
   `types.ts` and the proxy route snapshot, and is not committed.
10. Display names and space names reject Unicode categories Cc, Cf, Zl, Zp, Cs
    and Co ("no control characters", read broadly).
11. `supersedes_item_id` additionally requires a non-null lineage.

## Open questions

1. T8: should two simultaneous decisions both be accepted without a re-read (which
   would weaken the stale-review rule), or is the implemented "one wins, the
   other re-reads" the intended reading?
2. Should a member who rejoins see alerts from their earlier membership period?
   (Implemented: no.)
3. The daily space-creation limit does not count spaces that were since purged,
   so create-and-delete frees a slot (bounded by the owner write budget). Count
   purged spaces too (needs a small ledger)?
4. Q15 (PENDING-APPROVALS): D9.6 keeps shared items after account deletion as
   the team's copy; PRIVACY.md states it as our reading.

## Known limits

- Item listing loads all item metadata and review events of the space per
  request (bounded by 5,000 items); members are not paginated (≤ 50 active).
- Event times come from the application clock (UTC); order is by `seq`.
- FastAPI request-validation errors (422 from schemas) are produced outside
  `NoStoreRoute` and carry no `Cache-Control` header, as for the existing work
  routes; every response the role matrix sees (2xx, 403, 404, 409) is `no-store`.
- The memory alert store has no evaluator (as in phase 8); demo fan-out is
  `MemoryAlertStore.add_space_event`, which mirrors the SQL statement.
- Space and personal alert stores are separate pools; space rule writes still
  commit with their trail event because both run on the alert store's connection.
- Not done here: T10 (web, Playwright), T11 (independent security review), T12.
