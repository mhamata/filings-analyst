# Phase 6 spec: Tauri 2 desktop and web release

Written 2026-10-15 by the Session 3 main loop from [the inventory](PHASE-6-INVENTORY.md) and row 6 of [the build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md). Shared worker facts: [SESSION-3-BRIEF](../handoffs/SESSION-3-BRIEF.md).

## Client outcome

A fund analyst installs Filings Analyst on macOS or Windows and gets the same terminal UI the browser shows. Filings, statements and company pages they have opened stay readable when the network drops, clearly marked as saved copies with the time they were fetched. Alerts arrive as operating-system notifications while the app runs, and new versions install themselves after a signature check. An individual uses the same UI in the browser.

## Exit evidence (row 6) and how each part is shown

| Row 6 requirement | Acceptance evidence | Status at spec time |
|---|---|---|
| Desktop build | E4: Tauri 2 app builds on macOS arm64 locally (unsigned `.app` plus updater artifacts) and on Windows x64 in CI (NSIS installer) | planned |
| Local cache | E2: cache contract tests; E5 includes an offline relaunch that serves cached pages with the offline marker | planned |
| OS notifications | E7: notifier tests against a mock upstream (one notification per new alert, deduplicated, `shown` recorded with channel `os`). The visible OS banner needs a human check, because macOS asks the user for notification permission and this session must not change security settings | planned |
| Auto-updating | E5/E6: install v0.1.0, update to v0.1.1 through the updater with signature verification, relaunch shows 0.1.1; a tampered signature is rejected and the version stays | planned |
| Signed | **Gate G7.** Apple Developer ID with notarization, a Windows Authenticode certificate, the production updater key pair and the public update feed are accounts and credentials. Built unsigned meanwhile, with an ephemeral test updater key that is never committed | external dependency |
| Install and update tested on macOS and Windows | E5 (this Mac, arm64) and E6 (CI `windows-latest`) | planned |
| The web app ships the same UI | E3: the full Playwright suite passes through the desktop proxy serving the same `web/dist`, with the same pass count as the direct run | planned |

Phase 6 is complete when E1–E8 pass. Signing stays open under G7, so the phase can at best be **complete except gate G7**.

## Decisions

**D6.1 Topology: Tauri shell plus an embedded localhost proxy.**
- The Tauri app starts `fa-desktop-proxy` in-process on `127.0.0.1` with an ephemeral port.
- The proxy serves the bundled `web/dist`, with an SPA fallback so `/terminal` resolves to `index.html`.
- It forwards `/api/*` to the upstream API. The default upstream is `https://filings-analyst.fly.dev`. `FA_DESKTOP_UPSTREAM` or the `upstream` key in `<app_config>/settings.json` overrides it.
- The window opens `http://127.0.0.1:<port>/terminal`.
- The web code keeps relative `/api` paths, the session cookie, the `X-Requested-With` header and SSE over POST, unchanged.
- Rejected:
  - Bundling Python: size, native wheels, and keys on disk.
  - Loading the remote site in the webview: no local cache, and remote content near IPC.
  - An API base URL plus CORS: changes cookie and CSRF behaviour on the server.

**D6.2 No IPC for web content.** The localhost origin gets no Tauri capabilities. Notifications, updates and the cache are driven from Rust, so page script cannot call native commands.

**D6.3 Proxy safety.**
- Reject any request whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>`. This stops DNS rebinding.
- Reject a non-GET/HEAD request whose `Origin`, when present, is not the local origin.
- Strip hop-by-hop headers. Forward cookies and `X-Requested-With`. Set the upstream `Host`.
- Stream bodies both ways without buffering SSE.
- Cap request bodies at 32 MiB. The 25 MB investigation backup must fit.
- Rewrite upstream `Set-Cookie` for the local origin: drop `Domain` and `Secure`, and keep `HttpOnly`, `SameSite`, `Path`, `Max-Age` and `Expires`.
- Never write cookies to disk. Keep the newest `fa_session` and `fa_owner` values in memory only, for the notifier (D6.5).

**D6.4 Local cache.** An HTTP response cache in SQLite at `<app_data>/cache/http-cache-v1.sqlite` (rusqlite `bundled`, WAL, busy timeout).
- **What is cached.** Only `200` responses to `GET`, only on an explicit allowlist of read-only, session-independent routes. The builder classifies every GET route in `web/openapi.json` and records the table in the crate. A test fails if an allowlisted prefix is not a GET route or depends on the session, owner or keys.
- **Never cached.** Answers, keys, work, alerts and any `Cache-Control: no-store` or `private` response.
- **Offline-only fallback (amended 2026-10-15 after E5).** `GET /api/runtime` carries server mode and availability only, with no session, owner or key data. The web app renders nothing until it succeeds. Its last `200` is stored, but it is served **only** under the offline conditions below and never as an online cache hit. Then the offline banner shows, and the saved pages open.
- **Key.** Method, path and query. Cookies are not part of the key.
- **Stored.** Status, `content-type`, `etag`, `last-modified`, `cache-control`, the body, `fetched_at` (UTC), the upstream base URL and the last access time.
- **Online.** Revalidate with `If-None-Match` or `If-Modified-Since`. A `304` serves the stored body and refreshes `fetched_at`. A `200` replaces the entry.
- **Offline.** On a connect error, a timeout (10 s default), or an upstream `502`, `503` or `504`, serve the stored entry with `X-FA-Desktop-Cache: offline; fetched-at=<RFC 3339>`. Without an entry, return `503` with `{"detail": "Offline, and this page was not saved on this computer."}`.
- **Bounds.** 512 MiB total with least-recently-used eviction; 20 MiB per entry, and larger responses are not stored.
- **Web change (the only one).** `web/src/api/client.ts` records the offline header. A small banner in both shells says "Offline. Showing data saved on this computer at <time>." Figures keep their own as-of dates, so the evidence boundary is unchanged.

**D6.5 Notifications.**
- While the app runs, including with its window closed on macOS, Rust polls `GET /api/alerts/inbox?status=unseen` every 60 s. It sends the in-memory cookies (D6.3) to the upstream.
- Each new alert gets one notification through `tauri-plugin-notification`, deduplicated by event id in memory and in a small `notified` table in the cache database.
- After notifying, Rust calls `POST /api/alerts/events/{id}/shown` with `{"channel": "os"}`, with the CSRF header.
- Clicking the notification focuses the window at `/terminal?alert=<id>`.
- A `404`, or no owner cookie, leaves the notifier idle.
- The contract is the one in [the phase 8 spec](../monitoring/PHASE-8-SPEC.md). Until phase 8 lands, it is tested against a mock upstream.

**D6.6 Updates.**
- `tauri-plugin-updater` checks at start and every 6 hours.
- The plugin verifies the minisign signature before installing. The user confirms the install in a native dialog.
- The endpoints and public key are not committed. Release builds merge them with `--config` from `desktop/release/updater.example.json`, a template without secrets.
- The test mode `FA_DESKTOP_SELFTEST=update` installs without a prompt and exits 0 on success. A test config may set `dangerousInsecureTransportProtocol` for a loopback feed only.
- The production key pair and feed hosting are gate G7.

**D6.7 cl100k.** The desktop binary does not link `fa-ingest`, so the ranks-licence blocker does not apply to it. A CI step fails if `cargo tree` for the desktop app shows `fa-ingest`. Any later desktop feature that links `fa-ingest` waits for the licence confirmation.

**D6.8 Default route (D1).**
- The desktop opens `/terminal`.
- The web keeps classic at `/` and the terminal at `/terminal`. Phase 3 set the condition for switching the default (A1–A15 pass), and it is unmet: A8/A9 wait on G5.
- No new question is raised.

**D6.9 Single instance.** `tauri-plugin-single-instance`, so two proxies never share the cache database. A second launch focuses the first window.

**D6.10 Layout.**
- `rust/fa-desktop-proxy`: a workspace member with a library and a `fa-desktop-proxy` binary (`--dist`, `--upstream`, `--port 0`, `--cache-dir`; prints the bound URL). It is tested and linted in the existing `rust` CI job, with no webview dependencies on Linux.
- `desktop/src-tauri`:
  - The Tauri 2 app, in its own Cargo workspace with its own lockfile. It is not a member of `rust/`.
  - It depends on `fa-desktop-proxy` by path.
  - It embeds `web/dist` at compile time.
  - App identifier `com.filingsanalyst.desktop`.
- `desktop/package.json`: holds `@tauri-apps/cli` 2.x as a dev dependency, which keeps the web lockfile unchanged.
- `.github/workflows/desktop.yml`: runs on `workflow_dispatch` and on pushes that touch `desktop/**`, `rust/fa-desktop-proxy/**` or the workflow itself. It is not on every push, so Windows minutes stay small. No macOS runner is used (10× minutes); macOS is tested on this Mac.

## Acceptance checks

| Id | Check |
|---|---|
| E1 | Proxy contract tests against a mock upstream: static files and SPA fallback; byte-identical status, headers (minus hop-by-hop) and bodies for `/api`; SSE events arrive incrementally (the first event before the upstream finishes); cookie rewrite; CSRF header forwarded; Host and Origin checks reject; body cap |
| E2 | Cache tests: allowlist only; `no-store` and `private` respected; `304` revalidation; offline serving with the header; `503` when not cached; size and entry bounds with LRU; cookies never in the key; the allowlist-classification test over `web/openapi.json` |
| E3 | The full demo Playwright suite through `fa-desktop-proxy` (demo API upstream) passes with the same count as the direct run |
| E4 | `cargo tauri build` succeeds on macOS arm64 (unsigned `.app`, `.app.tar.gz`, `.sig`) and on Windows x64 in CI (NSIS) |
| E5 | macOS: install v0.1.0 to a scratch Applications folder; `FA_DESKTOP_SELFTEST=load` exits 0 after the page loads through the proxy; `FA_DESKTOP_SELFTEST=update` installs v0.1.1 from a loopback feed; relaunch reports 0.1.1; a tampered `.sig` is rejected and 0.1.0 stays; an offline relaunch serves a cached page with the marker |
| E6 | Windows CI: silent NSIS install, load self-test, update to v0.1.1, tampered-signature rejection |
| E7 | Notifier tests against a mock upstream; `FA_DESKTOP_SELFTEST=notify` reaches the plugin call (the OS banner is a human check) |
| E8 | No `fa-ingest` in the desktop dependency tree (CI step) |

## Risks and limits

- Disk is about 8.8 GB free. Use one target dir per build (`desktop/src-tauri/target`, `rust/target-proxy`), and delete the Tauri target after the evidence is recorded.
- Intel macOS and universal builds are not tested.
- Linux desktop is not in scope.
- Unsigned macOS builds show a Gatekeeper warning on other machines. Signing is G7.
