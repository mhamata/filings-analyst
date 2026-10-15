# Phase 9 spec: collaboration and permissions

Written 2026-10-15 by the Session 4 main loop from [the inventory](S9-INVENTORY.md) and row 9 of [the build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Shared worker facts: [SESSION-4-BRIEF](../handoffs/SESSION-4-BRIEF.md). Binding decisions: the DECISIONS-v1.2 entry "October 15, 2026 — desktop shell, research account and server alerts", §10 (sessions, CSRF) and the 2026-09-07 entries on personal investigations (immutable dated updates, exact readback).

## Client outcome

An analyst shares one exact saved version of an investigation, thesis, note or answer with a small team. A colleague with the reviewer role reads exactly those bytes, comments, and approves or requests changes. The approval names the reviewer, the time and the version's SHA-256. When the analyst saves and shares a new version, that version starts unreviewed: it never inherits the earlier approval. A team lead invites colleagues with a role, changes roles when responsibilities move, and revokes access. A revoked colleague immediately loses the space's research, its trail and its alerts. Today a research account is a single anonymous principal: nothing can be shared, reviewed or revoked.

## Exit evidence and how each part is shown

| Requirement (row 9, goal item 9) | Acceptance | Status at spec time |
|---|---|---|
| Teams or shared spaces | T1 | none |
| Roles: author, reviewer, viewer (plus admin to manage members) | T2 | none |
| Sharing of an exact saved version, never a mutable latest | T3 | none |
| Review and approval trails as immutable records | T4 | none |
| Edited content cannot inherit an earlier approval | T5 | none |
| Revocation stops access and alert delivery | T6 | none |
| Tenant isolation; private and shared boundaries through search, generation, caches and export | T7 | search and generation do not read work data today ([inventory F](S9-INVENTORY.md)) |
| Concurrent review | T8 | none |
| Attribution of every shared item and trail entry | T9 | none |
| Web: the whole journey in the classic workspace and the terminal | T10 | none |
| Security review of the sharing surface, no open cross-space disclosure defect | T11 | none |
| Organisational knowledge and integrations only where client evidence justifies them (goal item 12) | T12 | no client evidence recorded |

Phase 9 is complete when T1–T12 pass locally. Production use needs gate G8 (extended to migration 020). Verified named identity (single sign-on or email login) is a new gate, G11: until then, display names are entered by members and labelled as unverified. So the phase can at best be **complete except gates G8 and G11**. Inviting real people is a contact gate and is not done; the mechanics are tested with local test owners.

## Scope limits stated up front

- **Identity.** A member is a research account (recovery-key owner) plus a display name the member enters when joining. Names are not verified. Every place a name appears also shows the member's short id (first 6 hex characters of `member_id`), and the UI says "names are entered by members and are not verified". Verified identity is gate G11.
- **No email, no links with secrets.** Invitations are codes the admin copies and hands over themselves. Codes never appear in URLs.
- **Organisational knowledge and integrations (goal item 12).** No client evidence yet justifies firm administration beyond spaces, internal content ingestion, licensed sources or external integrations. None is built. T12 records this.
- **Thesis alert rules stay personal.** A space rule cannot be of kind `thesis_check_changed`, because thesis rules write grades into the rule owner's account ([inventory C](S9-INVENTORY.md)).
- **Retraction hides, it does not erase.** As with phase 7 withdrawal, retracting a shared item hides its body from every member; the bytes are removed only when the space is deleted.

## Decisions

**D9.1 Spaces and members.** A space is a named group of research accounts. The creator becomes its first admin.

| Capability | viewer | author | reviewer | admin |
|---|---|---|---|---|
| Read items, the trail, members and space rules | ✓ | ✓ | ✓ | ✓ |
| Receive the space's alerts | ✓ | ✓ | ✓ | ✓ |
| Export an item (client audience) | ✓ | ✓ | ✓ | ✓ |
| Share own saved versions, request review, comment, retract own items | | ✓ | ✓ | ✓ |
| Approve or request changes, never on an item they shared | | | ✓ | ✓ |
| Invite, change roles, revoke, manage space rules, retract any item, delete the space | | | | ✓ |

- A space always keeps at least one active admin while it has other active members: demoting, revoking or leaving as the last admin returns `409 last_admin`.
- The sole active member cannot leave; they delete the space instead (`409 delete_space_instead`).
- Display names: 1–60 characters after trimming and NFC normalisation, no control characters, unique (case-insensitive) among a space's active members (`409 name_taken`).
- Each membership period has its own `member_id`. A revoked member who rejoins with a new invite gets a new `member_id`, so the trail stays exact. Alerts delivered to an earlier membership period stay hidden after a rejoin.
- Limits: 50 active memberships per owner, 10 spaces created per owner per day, 50 active members per space, 20 pending invites per space, 5,000 items and 200,000,000 body characters per space, 4,000 characters per comment.

**D9.2 Invitations.** An admin creates an invite with a role and an expiry (1–30 days, default 7).
- The code is `fai1_` plus lowercase unpadded base32 of 32 bytes from `secrets.token_bytes`. It is returned once. Only `sha256(code)` is stored.
- Single use. An admin can revoke a pending invite. Invites created by a member are revoked when that member's admin role ends.
- Joining needs a linked research account, the code and a display name. Invalid, expired, used and revoked codes all return the same `404 invite_not_found`. An owner who is already an active member gets `409 already_member`.
- Join attempts share the link budget: 5 per minute per session and 30 per hour per address.
- `api/redaction.py` scrubs `fai1_` codes like `fa1_` keys.

**D9.3 Sharing copies one exact version into the space.**
- The caller shares one of **their own** saved records by `record_id` with `expected_sha256`. The server reads the record and returns `409 version_mismatch` unless its SHA-256 equals `expected_sha256`.
- The exact body text is copied into an immutable `space_items` row with its SHA-256 and size (the same check constraints as `work_records`), the source record id, kind, subject, lineage, schema version and both source timestamps.
- Shareable kinds: `investigation_version`, `note_version`, `thesis_version`, `thesis_grade`, `answer_snapshot`, `pin_snapshot`. Not `workspace_layout` or `tombstone`. A withdrawn record cannot be shared.
- Sharing the same bytes again in the same space returns the existing item (`200`).
- An optional `supersedes_item_id` links a newer version to an earlier item in the same space, shared by the same member, with the same lineage. Otherwise `422`.
- The copy is independent of the sharer's account. Their later withdrawal, newer versions, key rotation or account deletion never change the item's bytes.
- The share confirmation tells the sharer that the exact version is copied, including any private notes it contains, and that it stays in the space until the space is deleted. Retraction hides it.

**D9.4 Review trail.** `space_events` is append-only. A trigger rejects every UPDATE, and DELETE or TRUNCATE are allowed only under `fa.work_purge` (space deletion, or account deletion that purges a space the owner was the only member of).
- Columns: `event_id`, `space_id`, `seq` (per-space, gap-free, unique with `space_id`), `at`, `actor_member_id`, `kind`, `item_id`, `item_sha256`, `target_member_id`, `invite_id`, `rule_id`, `role`, `text`, `data jsonb`.
- Kinds: `space_created`, `invite_created`, `invite_revoked`, `member_joined`, `role_changed`, `member_revoked`, `member_left`, `member_removed` (account deleted), `item_shared`, `item_retracted`, `review_requested`, `comment`, `approved`, `changes_requested`, `rule_created`, `rule_paused`, `rule_resumed`, `rule_withdrawn`.
- Every write takes the space row `FOR UPDATE` first, re-checks the caller's membership and role inside that transaction, assigns `seq` from the space row and writes the event in the same transaction. Writes to one space are therefore serialised, and a write by a member can never follow that member's revocation in `seq` order.
- An item's review status is derived from its events: `not_submitted` (no review request and no decision), `in_review` (a review request after the latest decision, or a request and no decision), `approved` or `changes_requested` (the latest decision event by `seq`). A retracted item has status `retracted`.
- Decisions: `approved` or `changes_requested` with `expected_sha256` and `seen_seq`.
  - `expected_sha256` must equal the item's SHA-256 (`409 version_mismatch`).
  - If any `comment`, decision, `review_requested` or `item_retracted` event on the item by another member has `seq > seen_seq`, the decision returns `409 stale_review` with the latest `seq`, so a reviewer never approves without having seen the newest discussion.
  - The member who shared the item cannot decide on it (`403 self_review`). A retracted item cannot be decided (`409 item_retracted`).
- Approval binds to `(item_id, item_sha256)`. Because items are immutable, a new version is a new item and starts `not_submitted` (T5). Listing an item that is superseded by a newer item reports `superseded_by`. The newest item in a chain whose approval belongs to an older item is shown as "approved version is older than the latest shared version".

**D9.5 Revocation.**
- Every space endpoint resolves the caller's active membership in SQL (`space_members.status = 'active'` and `owner_id` = caller). A non-member, including a revoked one, gets the same `404 space_not_found` as for a space that does not exist. A member whose role lacks a capability gets `403 role_forbidden`.
- Revocation takes effect on the next request: no cached membership anywhere.
- Space alerts: rules with a `space_id` fan out at insert time to one `alert_events` row per active member, inside the single insert statement in `fa/alerts/evaluator.py` (the join on active members happens in that statement). The inbox, `shown` and `read` queries also require active membership for any event with a `space_id`. A revoked member therefore gets no new space alerts and stops seeing earlier ones, including in the desktop notifier, which polls the same inbox.
- A revoked member's pending invites (if they were an admin) are revoked in the same transaction.

**D9.6 Account deletion with memberships.** In the existing owner-deletion transaction, before the owner row is deleted:
- A space whose only active member is this owner is purged entirely.
- Otherwise the membership gets status `removed`, a `member_removed` event is appended, and `display_name` and `owner_id` are set to null on every membership period of this owner. Items the owner shared stay in the space, attributed to "Deleted member" and the short id. If this owner was the last admin, the space continues with no admin and shows that state; members keep access, and nobody can change membership.
- The deletion dialog lists, before confirmation, the spaces where shared items will remain and the spaces that will be left without an admin.
- This is a reading of an open question (Q15 in PENDING-APPROVALS): shared research is treated as the team's copy. PRIVACY.md states it.

**D9.7 Tables.** Migration `sql/work/020_spaces.sql`, additive and idempotent, applied by `migrate.py --work`. Never edit 017–019.

| Table | Columns and notes |
|---|---|
| `work_spaces` | `space_id uuid pk`, `name` (1–80), `created_at`, `next_seq bigint`. Deleted only under `fa.work_purge` |
| `space_members` | `member_id uuid pk`, `space_id` (cascade), `owner_id` (nullable, `on delete set null`), `display_name` (nullable), `role` (`viewer`/`author`/`reviewer`/`admin`), `status` (`active`/`revoked`/`left`/`removed`), `joined_at`, `ended_at`, `invited_by`. Unique `(space_id, owner_id)` and `(space_id, lower(display_name))` where active. State table; every change has an event |
| `space_invites` | `invite_id`, `space_id`, `code_hash bytea unique` (32 bytes), `role`, `created_by`, `created_at`, `expires_at`, `used_at`, `used_by`, `revoked_at` |
| `space_items` | `item_id`, `space_id`, `shared_by` (member), `source_record_id`, `kind`, `subject`, `lineage_id`, `supersedes_item_id`, `schema_version`, `client_created_at`, `source_created_at`, `created_at`, `body text`, `body_sha256`, `body_chars`; digest and size checks as in 017; unique `(space_id, body_sha256)`. Immutable trigger as `space_events` |
| `space_events` | D9.4 |
| `alert_rules` | add `space_id` (nullable, cascade); `owner_id` becomes nullable; check exactly one of `owner_id`, `space_id` is set; a space rule's kind is never `thesis_check_changed` |
| `alert_events` | add `space_id` and `member_id` (nullable). Replace unique `(rule_id, dedupe_key)` with unique `(rule_id, owner_id, dedupe_key)`; the evaluator's `ON CONFLICT` target changes with it. Personal rules behave exactly as before |

Space rule changes are recorded as `space_events`, not in `alert_rule_changes` (whose `owner_id` would cascade away with the actor's account).

**D9.8 Endpoints.** All under `/api/work/spaces` or `/api/alerts/spaces`, so the desktop proxy's `NEVER_PREFIXES` excludes them from its cache. Every response sends `Cache-Control: no-store`; writes need the CSRF header and count against the owner write budget plus a per-space budget of 120 writes per minute.

| Method and path | Who | Notes |
|---|---|---|
| `GET /api/work/spaces` | owner | my active memberships: space, my member id, role, display name, member and item counts, whether the space has an admin |
| `POST /api/work/spaces` | owner | `{name, display_name}` → 201 |
| `GET /api/work/spaces/{space_id}` | member | space, members (all periods, with status and dates), my capabilities |
| `DELETE /api/work/spaces/{space_id}` | admin | confirmation phrase `delete this space and its shared research` |
| `POST /api/work/spaces/{space_id}/invites` | admin | `{role, expires_in_days}` → 201 with the code once |
| `GET /api/work/spaces/{space_id}/invites` | admin | pending and past invites, never codes |
| `POST /api/work/spaces/{space_id}/invites/{invite_id}/revoke` | admin | |
| `POST /api/work/spaces/join` | owner | `{code, display_name}` |
| `POST /api/work/spaces/{space_id}/members/{member_id}/role` | admin | `{role}` |
| `POST /api/work/spaces/{space_id}/members/{member_id}/revoke` | admin | |
| `POST /api/work/spaces/{space_id}/leave` | member | |
| `POST /api/work/spaces/{space_id}/items` | author+ | `{record_id, expected_sha256, supersedes_item_id?}` |
| `GET /api/work/spaces/{space_id}/items` | member | metadata, review status, `superseded_by`; cursor paging, limit ≤ 200 |
| `GET /api/work/spaces/{space_id}/items/{item_id}` | member | metadata plus the exact body; a retracted item has `body: null` |
| `POST /api/work/spaces/{space_id}/items/{item_id}/retract` | sharer or admin | |
| `POST /api/work/spaces/{space_id}/items/{item_id}/review-requests` | sharer | `{reviewer_member_id?, text?}` |
| `POST /api/work/spaces/{space_id}/items/{item_id}/comments` | author+ | `{text}` |
| `POST /api/work/spaces/{space_id}/items/{item_id}/decisions` | reviewer+, not the sharer | `{decision, expected_sha256, seen_seq, text?}` |
| `GET /api/work/spaces/{space_id}/events` | member | `item_id?`, `after_seq?`, limit ≤ 200 |
| `GET /api/work/spaces/{space_id}/items/{item_id}/export` | member | phase 7 renderers; `audience=private` only for the sharer, otherwise `client` is forced; a provenance block names the space, sharer, SHA-256 and current review status with reviewer and time |
| `GET`/`POST /api/alerts/spaces/{space_id}/rules`, `POST …/rules/{rule_id}/pause|resume|withdraw` | read: member; write: admin | phase 8 rule validation, kinds except `thesis_check_changed`, at most 200 rules per space |

Inbox events from a space rule carry `space_id` and `space_name`.

**D9.9 Stores.** `MemoryWorkStore` and the Postgres store both implement spaces (demo mode and the unit tests use memory); `MemoryAlertStore` and the Postgres alert store both implement space rules and fan-out. The Postgres work store keeps one transaction per write (D9.4).

**D9.10 Web.** One feature folder `web/src/features/spaces/` used by both surfaces:
- Classic: a "Team spaces" panel in the research area beside the account panel.
- Terminal: a `TEAM` window (global, single), registered in `catalog.ts`, `registry.tsx` and `dock/context.ts`.
- Flows: create a space; create an invite and copy its code once; join with a code and a display name; members with role, status and dates; change role, revoke, leave; share a saved version (pick from the account's shareable, non-withdrawn records, showing date and SHA-256 prefix, with the D9.3 confirmation); items with review-status chips and `superseded_by`; an item view with the exact content, SHA-256 prefix, sharer, trail, request review, comment, approve or request changes (sending `seen_seq`); retract; export; space rules; delete the space.
- Space alerts are labelled with the space name in `ALRT` and the classic alerts pane.
- The account deletion dialog shows the D9.6 warnings.
- Names always appear with the short id, and the space view says names are not verified.

## Acceptance checks

- **T1 Spaces.** Create, list, read and delete a space through the API (memory and Postgres); the creator is admin; limits enforced.
- **T2 Roles.** A table-driven test calls every endpoint as viewer, author, reviewer, admin and non-member, and asserts the D9.1 matrix (`403 role_forbidden` for members, `404` for non-members). Last-admin and sole-member rules hold.
- **T3 Exact version.** A shared item's body and SHA-256 equal the source record's; a wrong `expected_sha256` returns 409; the sharer's later withdrawal, new version, key rotation and account deletion leave the item byte-identical.
- **T4 Immutable trail.** Direct SQL UPDATE or DELETE on `space_events` and `space_items` fails outside the purge flag (integration test, as for 019). Every write produces exactly one event with the next `seq`.
- **T5 No inherited approval.** Share v1, approve it; share v2 superseding v1: v2 is `not_submitted`, v1 stays approved, and the listing reports the approved version as older than the latest.
- **T6 Revocation.** After revocation the member gets 404 on the space, its items, events and exports; receives no new events from a space rule in an evaluator run (Postgres integration through the real insert statement); and no longer sees earlier space events in the inbox or through `shown`/`read`. Rejoining requires a new invite and yields a new member id.
- **T7 Isolation and boundaries.**
  - Two spaces with different owners: every item, event, invite, member and rule id from space B returns 404 through space A's paths, and to non-members.
  - All new routes send `no-store`, and the desktop proxy's route test classifies every new GET as never cached.
  - A test asserts that no module in `fa/` or `api/` outside the work store, the spaces code and the alerts store reads the new tables (search and generation stay isolated).
  - Exports by non-sharers are forced to the client audience.
  - Invite codes are redacted from logs.
- **T8 Concurrency.** Against Postgres with threads: two reviewers decide at once with the same `seen_seq`. The first is recorded; the second returns `409 stale_review` (the first decision is newer than what it saw) and is recorded after re-reading, with a distinct `seq`, and the status follows the later `seq`. A decision with a stale `seen_seq` returns `409 stale_review`. A revocation racing a write by the revoked member never leaves a write event after the revocation event. *(Amended 2026-10-15 after the server build: "both recorded" without a re-read would contradict D9.4.)*
- **T9 Attribution.** Every item and event in API responses carries the actor's member id, display name (or "Deleted member") and time; approvals carry the reviewer and the exact SHA-256; exports carry the provenance block.
- **T10 Web.** Playwright, demo mode, two browser contexts (two research accounts): A creates a space and an invite as reviewer, B joins, A shares an investigation version and requests review, B approves, A shares a new version and B sees it unapproved, A revokes B, and B's space list is empty and the item path returns not found. The terminal `TEAM` window and the classic panel both reach these flows. Vitest covers the components.
- **T11 Security review.** An independent review of the sharing surface (authorisation on every route, SQL scoping, races, token handling, caching, exports), with every finding fixed or recorded with its restriction. No open cross-space disclosure defect.
- **T12 Goal item 12.** Recorded in goal-progress: no organisational knowledge or integrations built, for lack of client evidence, with the evidence that would justify each.
