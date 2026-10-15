# S8 web report: alerts inbox, ALRT window and /status (phase 8, web side)

Written 2026-10-15 by the phase 8 web builder on `build/session-3`. Spec: [PHASE-8-SPEC](PHASE-8-SPEC.md) D8.5 and D8.6. Server contracts: [S8-SERVER-REPORT](S8-SERVER-REPORT.md) §3. This report keeps planned, implemented, verified and deployed apart. **Nothing was deployed or run against production.** The live measurement (M4) has not run.

## 1. What was built

| Part | Files | Status |
|---|---|---|
| API clients | `web/src/api/alerts.ts`, `web/src/api/status.ts` | Implemented and verified locally |
| Shared server alert logic | `web/src/features/alerts/server.ts` | Implemented and verified locally. It holds the queries, the shown recorder, rule-form building, the local-to-server move plan and the messages |
| Shared server alert views | `web/src/features/alerts/ServerAlerts.tsx`, `server-alerts.css` | Implemented and verified locally. They hold the inbox, rules with the audit trail, watchlists and the move action. They use the classic token names, which the terminal re-points to v3 values |
| Classic alerts pane | `web/src/features/alerts/AlertsPane.tsx` | Implemented and verified locally. With a linked owner and the store enabled, it shows the server inbox, rules and watchlists, then "Rules in this browser". Without an owner it shows the browser rules as before, plus a one-line account note. The preview button's unread count adds the server inbox's unread count |
| Terminal `ALRT` window | `web/src/terminal/windows/ALRT.tsx`, registered in `catalog.ts` (global, single, aliases `ALERT` and `ALERTS`, slice `S8.5`), `registry.tsx` and the dock prompts (`dock/context.ts`) | Implemented and verified locally |
| Public `/status` page | `web/src/features/status/{StatusPage.tsx,route.ts,status.css}`, routed in `web/src/main.tsx` as its own lazy chunk, like `/terminal` | Implemented and verified locally |

### Behaviour

**Owner.**
- `GET /api/work/owner` is read in this module's own small fetch. Nothing imports the phase 7 account modules.
- Server views appear only when `enabled && linked`.
- The status is re-read every 60 s, so linking in the account panel shows the server views within a minute.

**Inbox.**
- Reads `GET /api/alerts/inbox?status=all&limit=50` every 60 s. TanStack Query's interval is suspended while the document is hidden (`refetchIntervalInBackground: false`).
- Each row shows:
  - the rule (the explanation's label);
  - ticker, form and accession;
  - items with their 8-K titles;
  - SEC accepted, discovered, alert created and first shown times (UTC), and the read time once read;
  - the plain-text body;
  - a disclosure with what matched and what was checked, plus `checked_at`. It is kind-specific: items matched and watched; form; the "may contain guidance; the guidance itself was not compared" line; each revision with both filed values, forms, accessions and filed dates; thesis verdict changes;
  - a link to the filing on SEC.gov (`source_url`, else `explanation.filing.url`, https only through `SourceLink`).
- "Mark read" posts `/read` and replaces the cached event with the server's copy.

**Shown recording.**
- One recorder per page is shared by the classic pane and `ALRT`, so the same event is never posted twice from one page.
- An event is posted to `POST /api/alerts/events/{id}/shown {channel:"web"}` when all of these hold:
  - its row is rendered (effect after render);
  - `document.visibilityState === "visible"`;
  - its `shown_at` is null;
  - it has not already been posted from this page.
- A hidden tab never posts. Rows rendered while hidden are posted on the next `visibilitychange` to visible.
- A failed post may be retried on a later render. The server keeps only the first time in any case.

**Rules.**
- The create form has a ticker field and five kinds, each sending the server's params:
  - `filing`: form checkboxes for 8-K, 10-Q and 10-K, plus include amendments;
  - `8k_items`: a picker of all 32 server-valid items, with 2.02 checked by default;
  - `guidance_disclosure`: an empty params object, and the form states that guidance is not compared;
  - `figure_revised`: up to 40 optional us-gaap concepts; empty sends `{}` for the 125 default concepts;
  - `thesis_check_changed`: a `thesis_lineage_id` UUID.
- Each rule shows its params, `effective_from`, created and updated times and version.
- Pause or resume; withdraw needs a second "Confirm withdraw (final)" click.
- A `409` on an action shows "changed elsewhere" with a "Reload rules" button.
- The audit trail button loads `GET …/changes` (action, time, status and version before → after, and params for edits).
- Withdrawn rules are hidden unless "Show withdrawn" is checked.

**Watchlists.**
- Lists the account's watchlists. Edit and New use a client-minted UUID with version `null`.
- A `409` on save shows a reload prompt (`role="alert"`) and disables Save. "Reload watchlist" refetches and loads the latest version into the editor. It also shows the unsaved edit as text, so the user can apply it again.

**Move my rules to my research account.**
- Shown only with a linked owner and at least one browser rule in the current data mode.
- Each active "Newly observed filings" browser rule becomes a server `filing` rule on 8-K, 10-Q and 10-K with amendments. A matching non-withdrawn server rule is reported as "already in the account".
- Keyword, risk-heading and insider rules have no server kind. They are listed as staying in the browser. Paused browser rules are listed as needing to be resumed first.
- **Browser rules are never changed by the move.** The report says so, and the user removes them in the browser list.

**`/status`.**
- Renders every component from `GET /api/status`: the server's order first, then any unknown component by name.
- Each component shows its state label (Meeting target, Target breached, Saturated, Unavailable, Unmeasured), value, target and measured-at time, plus `detail`.
- An `unmeasured` value stays "unmeasured", with "not measured" as the time. A dashed badge marks it.
- The summary gives overall (`All measured targets met` or `Degraded`), the mode, the generation time and the SLO document path.
- Refreshes every 30 s. A failed read shows an alert with Retry.
- State text uses the body colour, and the tone is carried by the border and a dot. The first version used green text, which axe flagged for contrast in light theme.

**Accessibility and layout.**
- Every control has a label. Fieldsets have legends, and the audit trail uses `aria-expanded` and `aria-controls`.
- Errors are `role="alert"` for user actions and `role="status"` for loads, following the S3.3 rule that loads stay polite.
- `/status` is one column at 390 px. The `ALRT` body has no horizontal overflow at 390 px (Playwright).

## 2. Acceptance status (2026-10-15)

| Id | Web part | Status | Evidence |
|---|---|---|---|
| M5 | `/status` page renders in Playwright; unmeasured stays unmeasured | **Verified locally (demo API)** | The `e2e/server-alerts.spec.ts` test "/status renders every component and keeps unmeasured visible" checks the component count against the live `/api/status` body, the API availability card as `Unmeasured`, and 390 px with no horizontal scroll. `tests/status-page.test.tsx` (7) covers order, the measured, unmeasured, breached and unavailable states, and the error state. The server part and `SLO.md` were verified by the server builder |
| D8.5 | Inbox, `ALRT`, classic pane, shown recording, rule forms, move action | **Verified locally** with the inbox route-mocked in e2e (see §4) | `tests/alerts-server.test.tsx` (19), `tests/terminal-alrt.test.tsx` (4), and `e2e/server-alerts.spec.ts` (6) |
| M4 | Web inbox open in a headless browser during the live run | **Not run** | Steps in §5 |

Phase 8 web side: **implemented and verified locally; not deployed**. Row 8 still needs M4 and gates G8–G10.

## 3. Tests (2026-10-15)

Logs are in the session scratchpad, `/private/tmp/claude-502/-Users-zazu-Desktop-Projects-Stock-Filing-app--claude-worktrees-heuristic-elion-94bd48/c1852aad-2884-42f2-ab1d-a505d6de96e2/scratchpad/`.

| Suite | Result | Log |
|---|---|---|
| `npm run lint` (`tsc --noEmit`) | pass | `lint.log` |
| `npx vitest run` (whole suite) | **150 files, 2816 tests passed** | `vitest-all.log` |
| New vitest files only | 30 passed: `alerts-server` 19, `status-page` 7, `terminal-alrt` 4 | `vt1.log` |
| `npx playwright test e2e/server-alerts.spec.ts` | **6 passed** | `e2e-alerts.log` |
| Whole demo Playwright suite (`PYTHON=…/.venv/bin/python npx playwright test`) | **219 passed, 1 failed** in 2.5 min | `e2e-all.log` |
| Rerun of the failed spec (`economicSourceInitialJourney.spec.ts`) | 5 passed | `e2e-econ-rerun.log` |

The one failure was environmental. The web server log in `e2e-all.log` shows `web/dist/index.html does not exist` partway through the run, because a concurrent builder rebuilt `web/dist` in the shared worktree. That spec passes alone. `docs/terminal/screenshots/terminal-dock.png` was restored with `git checkout` after the run.

The new vitest cases cover:
- **Shown recording.** Posts with channel `web` for unseen rows on a visible page. Exactly once across rerenders and `visibilitychange`. Nothing while hidden. Posted when the tab becomes visible. Nothing for events already shown, for example by `os`. A failed post can be retried.
- **Inbox rows.** Every required field, the link, and mark read.
- **Rule forms.** Each kind's params, the 40-concept cap, the UUID check, empty items, a malformed ticker, the form posting the picked items with the CSRF header, and an invalid form not posting.
- **Watchlist `409`.** The reload prompt, the disabled Save, the reload of the latest version, and the unsaved edit shown.
- **The move.** The plan by kind, mode, paused and existing rules; server rules created; browser rules byte-identical afterwards.
- **`ALRT`.** Registration and aliases, the server views when linked, the unread filter, and the browser-rule fallback without an owner, with no `/api/alerts` calls.
- **`/status`.** The states and the formatting.

The e2e cases cover:
- **The main flow, on the real demo API.** It creates the owner, creates an 8-K items rule in `ALRT`, reads the rule's audit trail, and shows the mocked alert with all its fields. Shown is posted exactly once, with the CSRF header and `{channel:"web"}`. Mark read follows. The classic pane then shows the same server rule and alert, with no second shown post.
- **No owner.** The classic pane makes no alert calls without an owner.
- **`/status`.**
- **axe on `ALRT` and on `/status`.** No serious or critical findings in dark and in light, with no rule disabled. Moderate findings are logged, as in `terminal-a11y.spec.ts`.
- **`ALRT` at 390 px.**

## 4. Open issues

1. **The e2e inbox is route-mocked.**
   - Why: the demo memory store has no outside way to create alert events, and the server report names no demo fixture hook. So `/api/alerts/inbox`, `/events/{id}/shown` and `/events/{id}/read` are answered by stateful route mocks in `e2e/server-alerts.spec.ts`.
   - What is real: the owner, the rules and the audit trail are the real demo API.
   - What covers the server side: the server's own tests cover the shown and read endpoints (first time kept). M4 is where the web inbox meets real events.
2. **Bursts between polls (fixed 2026-10-15, main-loop follow-up).**
   - Each poll first reads every unseen event with `status=unseen`, following `next_cursor` in pages of 200 up to 1,000 per poll. It then reads the newest 50 of all events for context, and merges them by `event_id`, unseen first.
   - If the cap is hit, the inbox shows "N+ more new alerts not loaded". Those events load on a later poll, once the loaded ones are shown and leave the unseen set.
   - Shown recording is unchanged: only rows rendered while the page is visible.
   - Vitest covers a 120-event burst (all 120 rendered, each posted shown exactly once, one unseen read), cursor following with unseen-first merge, and the cap line.
   - The e2e spec passed 18/18 with `--repeat-each=3`, against a build in the scratchpad (`WEB_DIST=…/scratchpad/dist-alerts`), so the shared `web/dist` was not rebuilt.
   - The axe scan now waits for the opened window's title-bar flash to finish. One light-theme run had flagged the frame's mid-animation colours.
3. **Shown means rendered on a visible page, not scrolled into view.** That is the spec's wording. A row below the fold of a visible inbox counts as shown. An IntersectionObserver would be stricter, and would make created → shown longer.
4. **`ALRT` is not on any default page.** The default grids are full, and changing `PAGE_DEFS` would change saved layouts and the page lists that existing e2e specs assert. It opens with `ALRT`, `ALERT` or `ALERTS` from the command line. The main loop should decide whether the Market page gets it.
5. **The thesis rule needs a typed lineage id.** There is no picker from saved theses, because that list lives in the phase 7 modules, which this builder does not import.
6. **QM's Alerts column still counts browser rules only.** `QM.tsx` was outside this builder's scope. It could add the server inbox's unread count per ticker.
7. **The move covers only "Newly observed filings".** Keyword, risk-heading and insider browser rules have no server kind.
8. **The demo store is not durable** (server report open issue 3). The views say "(demo store: lost when the server restarts)".

## 5. Keeping an inbox open for the live measurement (M4)

The browser must hold the seeded research account's `fa_owner` cookie, and keep a page with the server inbox in the foreground (`document.visibilityState === "visible"`) for the whole run. Headless Chromium reports its active page as visible. Created → shown then includes up to one 60 s poll interval.

1. **Build the web app** so the API serves it: `cd web && npm ci && npm run build`. Use this worktree's build. Do not let another builder rebuild `web/dist` during the run (see §3).
2. **Start the worker** with the server report's §4 command, and keep the `recovery_key` that `seed-universe` prints. It is a local test value: do not paste it into reports or chat.
3. **Start the API in live mode** with the same work database and the store enabled. Add `WORK_STORE_ENABLED=1` and the same `WORK_DATABASE_URL` to the usual live API command, with `DATABASE_URL` from the main checkout's `.env`. Serve it on `http://127.0.0.1:8530`; the URLs below assume that port.
4. **Link the headless browser context and open the inbox.** For example, with Playwright:
   ```ts
   const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
   const page = await context.newPage();
   const link = await page.request.post("http://127.0.0.1:8530/api/work/owner/link", {
     headers: { "X-Requested-With": "filings-analyst" }, data: { recovery_key: process.env.ALERTS_RECOVERY_KEY },
   });
   if (link.status() !== 204) throw new Error(`link failed: ${link.status()}`);
   await page.goto("http://127.0.0.1:8530/terminal");
   await page.waitForResponse((r) => new URL(r.url()).pathname === "/api/symbols" && r.ok());
   await page.getByRole("combobox", { name: "Command line" }).fill("ALRT");
   await page.getByRole("combobox", { name: "Command line" }).press("Enter");
   await page.getByRole("region", { name: "Alert inbox" }).waitFor();
   // Keep this page open and in front for >= 2 h; do not open other tabs in this context.
   ```
   - **URL:** `http://127.0.0.1:8530/terminal`, then the command `ALRT`.
   - **Optional check:** count `POST …/events/*/shown` responses with `page.on("response")`.
   - **Do not** tick "Unread alerts only". Do not mark events read during the run; that does not affect shown, but keeps the inbox complete.
5. **Afterwards**, run `scripts/alert_delivery_report.py --from … --to …` (server report §4). Events shown by this page have `shown_channel = "web"`.

If the terminal cannot be used, the classic workspace at `http://127.0.0.1:8530/` shows the same inbox: click "Manage alerts". `ALRT` is the more deterministic target, because the classic pane sits in a collapsible evidence tab.

## 6. Commits

- `02642b0` feat(web): add server alert and status API clients
- `c0f63b4` feat(alerts): show the research account inbox, rules and watchlists in the alerts pane
- `28de805` feat(terminal): add the ALRT alerts window
- `28d1c3f` feat(web): add the public /status page
- `16a3550` test(e2e): cover ALRT, the classic server inbox and /status on the demo API

`web/src/api/types.ts` was not touched. No files owned by the phase 7 or desktop builders were edited.

## 7. 2026-10-15 follow-up: thesis picker and QM account count

Open issues 5 and 6 are **closed** (implemented and verified in vitest and the demo e2e; not deployed).

- **Issue 5, `5f6a3a4`.** The thesis rule form, shared by `ALRT` and the classic pane, now has a "Saved thesis checklist" picker. It lists the owner's checklists from `GET /api/work/records?kind=thesis_version`: one entry per lineage with ticker, saved date (UTC) and version count. Picking one also sets the ticker. "Or enter the lineage id by hand" remains, including when the listing fails.
  - Defect found and fixed: the form accepted only UUIDs, but the NOTE window saves checklists under `thesis-<TICKER>`, so every real checklist was rejected. The form now accepts UUIDs and `thesis-<TICKER>` (both within the server's `[A-Za-z0-9:_-]{1,160}`). The existing "not-a-uuid is rejected" test still passes unchanged.
  - Test: `web/tests/alerts-thesis-picker.test.tsx`.
- **Issue 6, `48ebe35`.** When an owner is linked and the store is enabled, QM's Alerts column adds "Account: N unread" per ticker, beside the browser rules' "N on · M unread". The browser span's title now reads "Browser rules: …".
  - The count uses the inbox's own query and key (`useServerInbox`, unseen cap 1,000), so an open inbox and QM share one 60 s poll. QM never records shown.
  - It counts unread events among the loaded ones: every unseen event plus the newest 50.
  - Test: `web/tests/qm-server-unread.test.tsx` (count, labels, no inbox read when unlinked, one shared poll with an open inbox). The existing QM test file mocks the hook to "no account".
- **Runs.** `npm run lint` passed, and vitest passed 153 files and 2,843 tests. `e2e/server-alerts.spec.ts` passed 6/6 and `e2e/research-account.spec.ts` 2/2 when each spec ran on its own server. When five specs shared one demo server, the ALRT 390 px test got a 429 on owner creation: the per-address owner-creation limit. That is environmental, not a regression.
