# Phase 9 security review fixes (server), 2026-10-15

Scope: the server findings of [S9-SECURITY-REVIEW](S9-SECURITY-REVIEW.md) (F1–F10, I1–I6) on `build/session-4`.
State: **implemented and verified locally** (unit and Postgres integration tests). Nothing is deployed or pushed.
The reviewer's probes in `$TMPDIR/s9review/` were rerun after the fixes; their asserts encode the old behaviour,
so the probes that proved a defect now fail at those asserts, which is the expected after-state.

Regression tests: `tests/test_spaces_s9_fixes.py` (memory stores through the real app) and
`tests/integration/test_spaces_s9_fixes_database.py` (Postgres, throwaway schema on the 5434 test server).
Each was run before its fix (failing for the reason named below) and after it (passing).

## Per finding

| Finding | Fix | Commit | Regression tests | Before | After |
|---|---|---|---|---|---|
| F1 per-space budget spent by non-members | `space_write_budget` reads membership without a lock (`Spaces.is_active_member`) and charges the 120-a-minute space budget only for an active member. Outsiders and revoked or departed members pay only the session and owner budgets, then get the same `404`. | `8a0864e` | `test_outsiders_cannot_spend_a_spaces_write_budget`, `test_a_revoked_member_cannot_spend_the_spaces_write_budget`, `test_active_members_still_share_the_120_a_minute_space_budget` | 120 outsider `404`s, then admin write `429 rate_limited` (both outsider tests failed) | admin write `201` after 120 outsider requests; members still get `429` on the 121st write |
| F2 sharing and space rules multiply per-owner load | `share` takes the owner lock (before the space lock, the order join, create and account deletion use) and counts the owner's saved records plus every copy shared by any of its membership periods in any space against `owner_max_records` / `owner_max_chars` (`413 quota_exceeded`). Space rules not withdrawn that one owner's memberships created are capped at `MAX_RULES_PER_OWNER` (200), under the owner's advisory lock (`413 alert_quota`). | `9c26d53` | unit: `test_copies_shared_across_spaces_count_against_the_owners_record_limit`, `..._character_limit`, `test_space_rules_created_by_one_owner_are_capped_at_the_personal_rule_cap`; Postgres: the record-limit and rule-cap tests plus `test_concurrent_shares_into_different_spaces_respect_the_owner_limit` | `DID NOT RAISE` (×5); 4 concurrent shares at the limit: `['ok', 'ok', 'ok', 'ok']` | `quota_exceeded` / `TooMany`; concurrent: `['ok', 'ok', 'quota_exceeded', 'quota_exceeded']` |
| F3 daily creation limit reset by deletion | `sql/work/021_space_creations.sql` (additive; `owner_id` references `work_owners` `on delete cascade`). Both backends log each creation and count the log; a creation prunes the owner's rows older than two days. | `e96d121` | unit and Postgres `test_deleting_spaces_does_not_reset_the_daily_creation_limit`; Postgres `test_the_creation_log_goes_with_the_research_account` | 11th create after 10 create+delete: `201` | `413 space_limit`; the log is empty after account deletion. Probe P3 now stops at create 11 with `413` |
| F4 self-review after leaving and rejoining | `decide` refuses (`403 self_review`) when the item's sharer and the caller belong to the same owner, comparing owner ids across membership periods; a deleted sharer's null owner never matches. | `a880899` | unit and Postgres `test_a_sharer_who_rejoins_under_a_new_name_cannot_approve_their_own_item`; unit `test_an_item_whose_sharer_deleted_their_account_can_still_be_reviewed` | decision `201` | `403 self_review`; a reviewer can still decide on a deleted sharer's item |
| F5 account deletion racing the fan-out | `insert_events` runs each insert under a savepoint and retries up to 5 times on deadlock, serialization failure or FK violation; `ON CONFLICT` prevents duplicates. `PostgresWorkStore.delete_owner` reruns the whole transaction (up to 3 times) when it is chosen as the deadlock victim. | `0051deb` | Postgres `test_account_deletion_racing_the_fan_out_neither_deadlocks_nor_fails_the_batch[joined, creator]`, `test_account_deletion_chosen_as_the_deadlock_victim_is_retried` (threads; the deletion holds the owner lock before the insert starts, as in probe R5) | evaluator `DeadlockDetected`; evaluator `ForeignKeyViolation`; deletion `DeadlockDetected` when it is the victim | both sides commit; exactly one event, for the surviving member; a rerun inserts 0. Green on 3 consecutive runs. `races.py` R5 still prints the old errors because it runs `_INSERT_EVENT` directly instead of `insert_events` |
| F6 display names | Names need a letter or digit, refuse blank-looking code points (U+115F, U+1160, U+3164, U+FFA0, U+2800, U+17B4, U+17B5) and any `(` + 6 hex + `)` after NFKC; Cc and Cf (zero-width and bidi controls) stay refused. Uniqueness compares `NFKC(casefold(NFKC(name)))`. Errors are `422 invalid_request` with plain messages; duplicates stay `409 name_taken`. | `c8753f0` | `test_display_names_that_are_blank_invisible_or_fake_a_short_id_are_refused` (9 cases), `test_display_names_are_unique_after_compatibility_and_case_folding` (3), `test_ordinary_display_names_are_still_accepted` (5) | `Adaㅤ`, `ㅤ`, `⠀`, a lone accent, `Ada (000000)`, `Ada (A1b2C3)` and the full-width bracket form `201`; `Ａda` `201` | `422`; `Ａda` `409 name_taken`; ordinary names including emoji and `Ada (desk)` still `201` |
| F7 bidi controls in trail text | `_clean_text` (comments, review requests, decisions) refuses U+061C, U+200E, U+200F, U+202A–U+202E and U+2066–U+2069 with `422`. Zero-width joiners stay, so emoji sequences keep working. | `c8753f0` | `test_comments_with_direction_controls_are_refused` (6), `test_comments_keep_ordinary_text_and_emoji` | `201` | `422`; emoji, ZWJ family and Hebrew text `201`, stored unchanged |
| F8 adminless space stuck | `delete` gates on `read`; a non-admin may delete only when the space has no active admin and they are its sole active member. Last-admin rules are unchanged. | `a880899` | unit and Postgres `test_the_sole_member_of_a_space_without_an_admin_can_delete_it`; unit `test_without_an_admin_a_member_deletes_only_after_the_others_leave`, `test_a_non_admin_cannot_delete_a_space_that_has_an_admin` | `403 role_forbidden` | `200`, then the space answers `404`; with an admin present a viewer still gets `403` |
| F9 no-store on CSRF and 422 | `api/main.py` exception handlers add `Cache-Control: no-store` when the path is `/api/work`, `/api/alerts` or below (the 422, HTTP-exception, LookupError/500 and 503 handlers). Other prefixes are unchanged. | `450d0c8` | `test_every_error_from_the_work_and_alert_routes_is_no_store`, `test_errors_outside_the_work_and_alert_routes_keep_their_headers` (`/api/workspace` and `/api/alertsx` included) | CSRF 403 and the 422 shapes had no `cache-control` | all `no-store`; probe P10 now shows `no-store` on every shape |
| F10 CSV provenance only in a header | Space CSV exports append `space, shared_by, shared_by_short_id, item_id, item_sha256, review_status, reviewed_by, reviewed_by_short_id, reviewed_at` to every row after the unchanged export columns (cells pass the formula guard). `lint_csv` accepts that suffix. `X-Space-Provenance` stays. | `3d8cf18` | `test_space_csv_exports_carry_the_provenance_on_every_row`, `test_personal_csv_exports_keep_their_columns` | probe P6 `provenance in csv body: False` | every row carries the space, sharer, SHA-256, `approved` by the reviewer with time; personal CSV header unchanged |

Docs: `docs/PRIVACY.md` (shared copies count against account limits, adminless deletion, the two-day creation log,
CSV provenance), commit `cb8a556`. That commit also moved the F10 note out of the export route's docstring, so the
OpenAPI document is unchanged.

## Informational items

| Item | Outcome |
|---|---|
| I1 export audience is presentation, not access control | By design (D9.3). Wording in the web share and export dialogs belongs to the web builder. |
| I2 re-sharing retracted bytes returned the retracted item | **Fixed** (`a880899`): `409 item_retracted`. Test `test_sharing_the_bytes_of_a_retracted_item_again_says_it_was_retracted` (before `200`). |
| I3 `work_spaces` UPDATE unrestricted; state tables mutable | Not fixed: needs a migration with a `next_seq` monotonic trigger and a role split (revoke DML, security-definer functions). Needs database write access to exploit. |
| I4 non-members can take the space row lock | **Fixed** (`8a0864e`): `gate(lock=True)` refuses a non-member with a plain read before `for update`, then re-checks under the lock. |
| I5 join timing for known invalid codes | Not changed: 256-bit codes, identical bodies and rate limits leave no practical oracle. |
| I6 read cost grows with space size | Not fixed: needs aggregate queries for `list_mine`, `list_items` and `get_item`; bounded today (50 × 5,000 rows). |

## Not fixed, and restrictions to keep

- **F6 (partial).** Cross-script and accent look-alikes (`Аda` with Cyrillic А, `Áda`) are still accepted: there is no
  UTS #39 confusable skeleton (it needs the confusables data table). Keep the restriction: the UI must always show
  the short id in a separate visual element.
- **F2 (bounded, not closed).** `put_record` does not count shared copies, so an owner who shares first and saves
  later can reach about 2× the owner cap (no longer 50×). There is no global ceiling on `space_items` characters and
  no content-addressed deduplication. Paused space rules count toward the 200; resuming needs no new check. Gate G8
  still blocks production use of 020/021 on a database shared with the corpus.
- **F1.** No second limiter keyed on (space, owner). One member's owner budget (60) is below the space budget (120),
  but two colluding active members can still spend it; the admin can revoke them.
- **F4.** Applies to `decide`. `request_review`, `retract` and export's `is_sharer` still compare the current
  period's member id (a rejoined sharer cannot request review of, or privately export, an earlier period's item;
  an admin can retract it). The two-person guarantee still holds only between research accounts (G11).
- **F8.** The space is not purged automatically when its last member leaves; the last member deletes it.
- **F10.** A space CSV with no figure rows has the provenance column names but no values (no rows to hold them);
  `X-Space-Provenance` still carries them.

## For the web builder

No API schema changed: `python -m api.openapi` matches the committed `web/openapi.json`, so `web/src/api/types.ts`
was not regenerated. Behaviour the UI may need to handle:

- Share: new `413 quota_exceeded` ("…counting the copies it has shared to spaces").
- Re-share of a retracted version: `409 item_retracted` instead of `200`.
- Space-rule create: `413 alert_quota` when one account's space rules reach 200.
- Delete space: a non-admin who is the sole active member of a space with `has_admin: false` (`sole_member: true`
  in the list) may now delete it with the typed phrase; offer the delete action there.
- Join or create with a display name: `422 invalid_request` with new messages (blank characters, short-id look-alike);
  `409 name_taken` now also for full-width or case variants.
- Comments, review-request and decision text: `422 invalid_request` for direction-control characters.
- Space CSV export: nine provenance columns after the existing ones.

## Suites

| Suite | Result |
|---|---|
| Full unit (`pytest tests --ignore=tests/integration`) | 6864 passed, 56 skipped (192 s) |
| Full integration (`pytest tests/integration`, 5434 test server) | 125 passed (19 s) |
| Work + alerts + spaces subset after F2 | 555 passed |
| Desktop proxy | Not touched, not run |
| Lint (`ruff check api fa scripts tests`) | Not run: ruff is not installed in the project venv |

`tests/integration/test_alerts_evaluator_database.py` was extended to expect `021_space_creations.sql` in the migration
ledger. Nothing was weakened. No server was started; the only database touched was the disposable 5434 server, in
throwaway schemas that the fixtures and `races.py` dropped.
