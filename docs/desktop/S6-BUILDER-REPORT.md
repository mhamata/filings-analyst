# Phase 6 builder report

Written 2026-10-15 by the Phase 6 builder on `build/session-3`. Nothing was pushed or deployed. Spec: [PHASE-6-SPEC.md](PHASE-6-SPEC.md).

## Status: E1–E8

| Id | Status | Evidence |
|---|---|---|
| E1 proxy contract | **Pass** (local) | `rust/fa-desktop-proxy/tests/proxy.rs`, 11 tests. Covers static files and the SPA fallback, `DirFiles` path containment, byte-identical `/api` responses minus hop-by-hop headers, SSE (the first event arrives while the upstream holds the second), the `Set-Cookie` rewrite and the in-memory jar, cookies, CSRF and the upstream `Host`, Host and Origin rejection, the 32 MiB cap (by declared length and mid-stream), a 25 MB body passing, and a JSON 502 when the upstream is unreachable |
| E2 cache | **Pass** (local) | `tests/cache.rs` (11) and `tests/routes.rs` (4). Covers the allowlist, `no-store` and `private`, `304` revalidation that refreshes `fetched_at`, offline serving on a 503, a connect error or a timeout, the `503` offline detail, LRU and per-entry bounds, cookies never in the key or the file, and the allowlist classified against the OpenAPI GET routes (46 routes, snapshot plus a drift check when `web/openapi.json` exists) |
| E3 web through the proxy | **Pass** | 212 of 212 through the proxy, the same as the direct run. [S6.1-REPORT.md](S6.1-REPORT.md) |
| E4 desktop build | **macOS arm64 pass**; Windows **pending CI** | [S6.3-REPORT.md](S6.3-REPORT.md). Windows NSIS is built by `.github/workflows/desktop.yml`, which has not run yet (not pushed) |
| E5 macOS install and update | **Partial: offline relaunch fails.** Install, load, signed update with relaunch at 0.1.1, and tampered-signature rejection all pass | [S6.3-REPORT.md](S6.3-REPORT.md). The offline relaunch shows no saved page because the web gates every read on `/api/runtime`, which is never cached. Proxy-level offline serving does work |
| E6 Windows install and update | **Pending CI** | `.github/workflows/desktop.yml` plus `desktop/ci/e6.ps1`. Not run locally (no Windows or pwsh here) |
| E7 notifier | **Pass**; the OS banner needs a human check | `tests/notifier.rs` (4) against a mock upstream: idle without an owner, idle on a 404, once per event, deduplicated across a restart, `shown` sent with channel `os`, CSRF and cookies, and no report when `show` fails. `FA_DESKTOP_SELFTEST=notify` on the installed app reached `tauri-plugin-notification` (`Ok`) |
| E8 no `fa-ingest` | **Pass** (local) | `cargo tree --target all`: 1,788 lines, 0 `fa-ingest`, TLS on ring with no aws-lc. CI runs it in the `rust` job of `ci.yml` and in `desktop.yml` |
| Signed (G7) | **Gate, not done** | Ephemeral updater keys only, kept in the scratchpad and never committed. `desktop/release/updater.example.json` is the secret-free template |

Phase 6 is **not complete**. Three things are still open: the E5 offline relaunch (needs the decision below), E4/E6 on Windows (needs a pushed CI run), and G7.

## What was built

- **`rust/fa-desktop-proxy`.** A new workspace member, with a library and a `fa-desktop-proxy` binary taking `--dist`, `--upstream`, `--port` and `--cache-dir`. It is built on axum 0.8 and reqwest 0.13 (rustls with ring, no automatic decompression) and rusqlite `bundled`. Modules:
  - `server`: Host and Origin checks, static files, a request log.
  - `forward`: streaming, the hop-by-hop strip, the cookie rewrite, the body cap, cache revalidation and offline serving.
  - `cache`: SQLite with WAL, LRU and a `notified` table.
  - `routes`: the allowlist.
  - `cookies` and `notifier`: the phase 8 inbox shape `event_id`/`title`/`body`, with a 401 or 404 leaving it idle.
- **Web.** `web/src/api/client.ts` records `X-FA-Desktop-Cache`. `web/src/features/desktop/` adds `offlineState.ts` and `OfflineBanner.tsx`, a fixed-position banner mounted in `App.tsx` and `terminal/Terminal.tsx` with one line each. The test is `web/tests/desktop-offline.test.tsx` (4). The full vitest suite passes: 141 files, 2,674 tests.
- **E3 harness.** `web/playwright.desktop.config.ts` runs the demo API on `:8541` and the proxy on `:8542` with a fresh cache.
- **`desktop/`.** The Tauri 2 app, in its own workspace with its own lockfile.
  - It embeds `web/dist` with `include_dir`, uses an empty capabilities list (D6.2), and runs single-instance, notification, dialog and updater plugins. The updater is registered only when a config supplies a pubkey.
  - On macOS it keeps running with the window closed. The self-tests are `load`, `update`, `notify` and `version`.
  - `desktop/package.json` pins `@tauri-apps/cli` 2.12.3, with its own lockfile.
- **CI.** `.github/workflows/desktop.yml` runs on Windows on dispatch and on desktop, proxy or workflow pushes, with actions pinned by SHA. It uploads logs only, kept for 3 days. `ci.yml` gains two steps in the `rust` job: the proxy tests and the E8 tree check.

## Commits

| Commit | What |
|---|---|
| `328279e` | feat(desktop): fa-desktop-proxy with offline cache, plus the CI test step |
| `b71ff46` | feat(desktop): offline header capture and banner |
| `c33d529` | test(desktop): E3 config and S6.1 report |
| `2c5fe68` | feat(desktop): Tauri 2 shell, plus the notifier on the phase 8 inbox shape |
| `20e3bd6` | chore(desktop): Windows workflow, `e6.ps1`, mock upstream, E8 in `ci.yml` |
| `5c5a53a` | fix(desktop): classify the new work, alerts and status GET routes as never cached |
| `f55ec0a` | docs(desktop): S6.3 macOS evidence and logs |

## Open issues

1. **E5 offline relaunch (decision needed).** Offline, `useModeQuery` blocks every read until `/api/runtime` succeeds, and D6.4 never caches runtime. The recommended fix is to keep the last runtime 200 and serve it **only when the upstream is unreachable**, with the offline marker. Runtime is session-independent. This needs a D6.4 amendment. The alternative is a web change to the runtime gate. Details are in [S6.3-REPORT.md](S6.3-REPORT.md).
2. **Windows E4/E6 has never run.** The PowerShell in `desktop/ci/e6.ps1` and `desktop.yml` is unexecuted (there was no pwsh here). Expect a first-run fix or two.
   - Windows installs use a stdlib mock upstream, not the demo API.
   - On Windows the updater exits the app to run the installer. The script therefore polls the exe's file version before relaunching.
3. **Notification click.** `tauri-plugin-notification` has no desktop click callback, so navigating to `/terminal?alert=<id>` is not implemented. The OS banner needs a human check. No notification permission was changed.
4. **Feature unification.** `rusqlite` `bundled` from the proxy unifies with `fa-cache` whenever the whole workspace is built together, as in CI clippy. `cargo test -p fa-cache` alone still links the system SQLite. The full-workspace clippy was not run locally. The proxy crate is clippy-clean with `-D warnings`.
5. **Route snapshot drift.** Phases 7 and 8 keep adding routes. After `python -m api.openapi > web/openapi.json`, run `python3 rust/fa-desktop-proxy/tests/fixtures/refresh_openapi_routes.py` and classify the new routes in `src/routes.rs`. The drift test fails until that is done.
6. **Disk.** About 8.3 GB was free at the end, so `desktop/src-tauri/target` (1.2 GB) and `rust/target-proxy` (0.7 GB) were kept for a rebuild after decision 1. Both are gitignored. Delete them when they are no longer needed.
