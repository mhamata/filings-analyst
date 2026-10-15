# S9 web report: team spaces in the classic workspace and the terminal

Written 2026-10-15 by the phase 9 web builder, branch `build/session-4`.
Spec: [PHASE-9-SPEC](PHASE-9-SPEC.md) D9.10, T10 and the web side of T7 and T9.
Server contract: [S9-SERVER-REPORT](S9-SERVER-REPORT.md).

**State.** Implemented and verified locally against the demo API (memory
stores). Not deployed and not pushed. Production use still needs gates G8
(migration 020) and G11 (verified identity).

## Commits

| Commit | What |
|---|---|
| `0fe66db` | `web/src/api/spaces.ts`: typed client for every `/api/work/spaces` and `/api/alerts/spaces` route |
| `428abf1` | `web/src/features/spaces/` (hooks, `TeamSpaces`, `SpaceView`, `ItemView`, `DeletionWarnings`, CSS) |
| `0dcbec2` | Classic "Team spaces" panel in the research area; terminal `TEAM` window (catalog, registry, dock prompts) |
| `8251ca7` | Space label on alerts (shared inbox row used by ALRT and the classic pane); D9.6 warnings in the account deletion dialog |
| `54a5c66` | Vitest `web/tests/team-spaces.test.tsx` (22 tests) |
| `1771b2e` | Fix: a refreshed list without the open space closes it with a message; Refresh also reloads shareable records; heading order |
| `1e7a6e7` | Playwright `web/e2e/team-spaces.spec.ts` (3 tests) |
| (this report) | `docs/collaboration/S9-WEB-REPORT.md` |

## What was built, flow by flow

**Client (`web/src/api/spaces.ts`).** Every route has a path helper and a typed function, using types from the generated `types.ts` (not edited). Writes send `X-Requested-With: filings-analyst`. Failures become `SpaceApiError` (a subclass of `ApiError`) with the envelope's `code` and any extra fields (`latestSeq` for `409 stale_review`). The client reads both `{error}` and `{detail: {error}}` envelopes. Invite codes go only in the join POST body or come back in the create reply. They are never put in a URL, logged or stored. `spaceErrorText` maps every server error code listed in the server report to plain wording. `isSpaceGone` recognises `404 space_not_found`.

**Shared feature (`web/src/features/spaces/`)**, used by both surfaces. Reads go through React Query (`hooks.ts`), refetch on demand and do not retry.

| Flow | Where | Notes |
|---|---|---|
| Space list | `TeamSpaces` | role, member and item counts, "you are Name · shortid", "no admin" marker; a demo "Not durable." note when `durable` is false |
| Create | `TeamSpaces` | space name and your display name, then the new space opens |
| Join | `TeamSpaces` | code field (`type=password`, autocomplete off) and display name; the code is cleared on success |
| Members | `SpaceView` | name with short id, role, status, joined and ended dates; past membership periods behind a checkbox; the note "Names are entered by members and are not verified…"; a no-admin banner when `has_admin` is false |
| Change role, revoke, leave | `SpaceView` | admin-only controls on other active members; revoke and leave need a second confirm; `409 last_admin` and `delete_space_instead` are shown in plain words |
| Invites | `SpaceView` | role and expiry (1–30 days, default 7); the code appears once, with a copy button and the warning "This code is shown only once"; it is kept only in component state until "I have handed over the code"; the invite list shows status, creator and user, and pending invites can be revoked |
| Share | `ShareForm` | lists the account's shareable kinds that are not withdrawn, showing date, kind, subject and SHA-256 prefix; suggests superseding the member's newest unsuperseded item in the same lineage; the D9.3 confirmation checkbox (exact version copied, including any private notes, stays until the space is deleted, retraction hides it) must be ticked; sends `expected_sha256` |
| Items | `ItemList` | review-status chip; "Superseded by a newer shared version"; "Approved version is older than the latest shared version" |
| Item view | `ItemView` | a structured read-only view for `investigation_version` (no existing read-only renderer takes a raw record, see Deviations); exact text for every kind (indented for JSON); SHA-256 prefix (full value in the title); sharer with short id; the decision with reviewer, time and decision SHA-256; the trail in pages of 50 with "Load more trail entries" |
| Request review | `ItemView` | sharer only; optional reviewer (active reviewers and admins); optional note |
| Comment | `ItemView` | author and above |
| Approve / request changes | `ItemView` | review capability and not the sharer; sends `expected_sha256` and `seen_seq`. `seen_seq` is the space's `latest_seq` when the whole trail is loaded, otherwise the newest loaded seq. On `409 stale_review` the view re-reads the trail, says "Not recorded: the trail changed since you loaded it (N new entries)" and lists the entries by other members it had not seen. The next decision then uses the new `seen_seq` |
| Retract | `ItemView` | sharer (contribute) or admin, with a second confirm |
| Export | `ItemView` | MD, HTML and CSV. The sharer can choose the client or private audience. Everyone else sees "Exports use the client audience…" and the request always asks for `client`. The status names the audience the server reports in `X-Export-Audience` |
| Space alert rules | `SpaceRules` | all members see the list. Admins can create (ticker plus one of the four non-thesis kinds, with default params from `buildRuleDraft`), pause, resume and withdraw (withdraw needs a confirm) |
| Delete space | `LeaveOrDelete` | admin only; the typed phrase `delete this space and its shared research` |
| Revocation | `SpaceView`, `TeamSpaces` | a `404 space_not_found` on any read or write removes the space from the cache and shows "You no longer have access to NAME, or it was deleted. It was removed from your list." A refreshed list that no longer holds the open space gives the same message |

Role gating uses the server's `capabilities` (`contribute`, `review`, `manage`, `export`) and the sharer identity. Every refusal the server sends is displayed, so the server stays the source of truth (tested with `409 last_admin` on an offered button).

**Surfaces.**
- Classic: `InvestigationIndex.tsx` adds a "Team spaces" `<details>` next to "Research account". Like the account panel, it makes no request until it is opened.
- Terminal: `TEAM` (title "Team spaces", global, single, aliases `SPACE` and `SPACES`, slice `S9.10`). It is registered in `catalog.ts`, `registry.tsx` and `dock/context.ts`, and `windows/TEAM.tsx` renders the shared `TeamSpaces`. The parser needed no change because it reads `FUNCTION_CODES` and the aliases.
- Space alerts: the inbox row in `ServerAlerts.tsx` (`EventRow`, used by both ALRT and the classic alerts pane) shows a "Team space · NAME" chip and a "Team space" row when `space_id` is set. `ALRT.tsx` itself needed no change.
- Account deletion (`AccountPanel.tsx`): `SpaceDeletionWarnings` loads `GET /api/work/spaces` when the dialog opens or confirmation text is typed. It lists:
  - spaces where shared items remain (`my_item_count > 0`, not the sole member), with item counts and the "Deleted member" attribution;
  - spaces left without an admin (`sole_admin`, not the sole member);
  - spaces deleted with the account (`sole_member`).

  It uses a plain fetch, so the panel still renders without React Query, as its existing tests require.

**T7 and T9 on the web side.** Every member name appears as `Name · shortid` (members, sharer, trail actor and target, reviewer, invite creator and user, "you are"). The not-verified sentence appears in the panel intro and in the Members section. Exports by non-sharers always request `client`, and the server forces the same. Invite codes never enter a URL (a vitest test asserts this).

## T10 evidence

`web/e2e/team-spaces.spec.ts`, demo mode, two browser contexts with one research account each:

1. **`T10 classic panel: invite, join, share, review, approve, supersede, revoke`**
   - A creates "Coverage team" and a reviewer invite, and the code is shown once; B joins.
   - A shares investigation v1 after the confirmation and requests review from Ben.
   - B opens the item (exact content and trail) and approves; the status names the SHA-256 prefix.
   - A saves v2, which supersedes v1, and shares it. After a refresh B sees v2 as "Not submitted for review" with "Approved version is older than the latest shared version", and v1 as "Approved" and "Superseded by a newer shared version".
   - A revokes B. B's open space closes with "You no longer have access to Coverage team…" and B's list reads "You are not a member of any team space." `GET /api/work/spaces` returns an empty list for B, and `GET …/items/{item_id}` returns 404 `space_not_found`.
   - axe on A's panel: no serious or critical violations.
2. **`T10 terminal TEAM window: invite, join, share, review and approve · axe dark`** and **`· axe light`**: the same flow through the approval, run in `TEAM` in both contexts, with axe on both reviewer and sharer pages in each theme: no serious or critical findings, and no moderate findings after the heading-order fix.

Saved versions are written to each account through `POST /api/work/records` (the request the research area's account sync sends). Everything about spaces goes through the UI.

Vitest `web/tests/team-spaces.test.tsx` (22 tests):
- client error mapping (nested envelope with `latest_seq`, top-level envelope, non-JSON body, revoked 404);
- the invite code only in the POST body, with CSRF;
- the decision body; `seenSeq` paging; filtering of shareable records;
- the share form (date, kind, subject and SHA prefix; disabled until confirmed; sends the exact SHA and the superseded item);
- list chips (superseded, older approval);
- item view (content, SHA prefix, sharer with short id, trail);
- stale review: 409, re-read, the unseen entry named, then the retry with the new `seen_seq` is recorded;
- sharer, viewer and admin gating; a server refusal shown on an offered button;
- a revoked 404 removes the space; deletion-impact sorting and the dialog warnings; the space label in the inbox; TEAM registration.

## Full-suite results (final, after all commits)

| Command | Result |
|---|---|
| `npx tsc -b` | clean |
| `npm run build` | built (the existing chunk-size warning only) |
| `npx vitest run` | 154 files, **2865 passed**, 0 failed (2843 before, plus 22 new) |
| `PYTHON=…/.venv/bin/python npx playwright test` (demo) | **223 passed**, 0 failed, 2.5 min (220 before, plus 3 new) |

`docs/terminal/screenshots/terminal-dock.png` was restored afterwards. Playwright's own web server on :8531 stopped with the run, and no other server was started. `OPENAI_API_KEY=""` was set for every run. Logs (this machine): `/tmp/claude-502/vitest-full.log` and `/tmp/claude-502/e2e-full.log`. No screenshots were committed.

## Deviations and interpretations

1. **Item renderer.** No read-only renderer in the web takes a raw saved record body (`ResearchReadingView` is only a dialog shell). The item view therefore has its own structured view for `investigation_version` (title, company, generation and date, question, working view, assumptions, open questions, review triggers, attachment count). Every kind also shows its exact text; JSON is indented for reading, and a note says the shared bytes are the ones the SHA-256 names.
2. **Selection is not persisted.** The open space and item live in component state in both surfaces (not in the terminal window's saved state), so a reload closes them. Invite codes are therefore never persisted either.
3. **No background polling of space data.** Lists refresh with explicit buttons ("Refresh spaces", "Refresh space", "Reload item and trail") and after every write. A revocation is noticed on the next request, as D9.5 says.
4. **Default reviewer choice.** "Any reviewer" is the default; the server's optional `reviewer_member_id` is sent only when one is chosen.
5. **Space rule creation** offers ticker and kind with default parameters (the same defaults as the personal rule form). Item or form choices for space rules are not exposed yet.
6. **The supersede suggestion** picks the member's newest unretracted, unsuperseded item in the same lineage. The member can choose "Does not replace an earlier item".

## Server defects found

None. Every endpoint the flows use behaved as `S9-SERVER-REPORT.md` describes, including `409 stale_review` with `latest_seq` (exercised in vitest with a mock; the e2e journey has no concurrent reviewer).

## Known limits

- The shareable-record picker reads the first 200 records of the account listing (one page). Accounts with more records see only that page.
- The item list loads every page of items (up to 25 pages of 200).
- The TEAM window and the classic panel do not show unread counts for space activity. Space alerts arrive through the existing inbox only.
- T11 (independent security review) and T12 are not covered here.
