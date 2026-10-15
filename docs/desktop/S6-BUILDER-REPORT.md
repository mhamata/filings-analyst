# Phase 6 builder report

Written 2026-10-15 by the Phase 6 builder on `build/session-3`, and updated the same day after the D6.4 runtime amendment (`ddf7bb7`) and the first Windows CI run. The builder pushed and deployed nothing. Spec: [PHASE-6-SPEC.md](PHASE-6-SPEC.md).

## Status: E1–E8

| Id | Status | Evidence |
|---|---|---|
| E1 proxy contract | **Pass** (local) | `rust/fa-desktop-proxy/tests/proxy.rs`, 11 tests. Covers static files and the SPA fallback, `DirFiles` path containment, byte-identical `/api` responses minus hop-by-hop headers, SSE (the first event arrives while the upstream holds the second), the `Set-Cookie` rewrite and the in-memory jar, cookies, CSRF and the upstream `Host`, Host and Origin rejection, the 32 MiB cap (by declared length and mid-stream), a 25 MB body passing, and a JSON 502 when the upstream is unreachable |
| E2 cache | **Pass** (local) | `tests/cache.rs` (14) and `tests/routes.rs` (4). Covers the allowlist, the offline-only `/api/runtime` fallback (always forwarded online, served from the stored copy only when offline, the offline 503 when nothing is stored), `no-store` and `private`, `304` revalidation that refreshes `fetched_at`, offline serving on a 503, a connect error or a timeout, the `503` offline detail, LRU and per-entry bounds, cookies never in the key or the file, and the allowlist classified against the OpenAPI GET routes (46 routes, snapshot plus a drift check when `web/openapi.json` exists) |
| E3 web through the proxy | **Pass** | 212 of 212 through the proxy, the same as the direct run. [S6.1-REPORT.md](S6.1-REPORT.md) |
| E4 desktop build | **Pass** on macOS arm64 (local) and Windows x64 (CI) | [S6.3-REPORT.md](S6.3-REPORT.md). Windows: `desktop.yml` run 38782920227 at `0e76c18`, which includes `f3096b5`. It built the v0.1.0 and v0.1.1 NSIS installers (about 4.98 MB each) plus their `.sig` files, with a 3 min 34 s release build. Logs: [logs/S6.3-ci-windows-38782920227/](logs/S6.3-ci-windows-38782920227/) |
| E5 macOS install and update | **Pass** (run 2, after `f3096b5`) | [S6.3-REPORT.md](S6.3-REPORT.md). Install, load, tampered-signature rejection with the binary unchanged, signed update with relaunch at 0.1.1, and an offline relaunch in which all 10 API calls were served from saved copies with the offline marker (`offline=10`, exit 0) |
| E6 Windows install and update | **Pass** (CI run 38782920227, first attempt) | The `e6.log` there passes all 13 checks: silent current-user install of 0.1.0; load self-test against the stdlib mock upstream; notify reaches the plugin (`Ok`) and posts shown; a tampered signature is rejected (`The signature verification failed`, exe hash unchanged, still 0.1.0); the signed update moves the exe to 0.1.1, the relaunch reports 0.1.1, and the load passes after the update |
| E7 notifier | **Pass**; the OS banner needs a human check | `tests/notifier.rs` (4) against a mock upstream: idle without an owner, idle on a 404, once per event, deduplicated across a restart, `shown` sent with channel `os`, CSRF and cookies, and no report when `show` fails. `FA_DESKTOP_SELFTEST=notify` on the installed app reached `tauri-plugin-notification` (`Ok`) |
| E8 no `fa-ingest` | **Pass** (local) | `cargo tree --target all`: 1,788 lines, 0 `fa-ingest`, TLS on ring with no aws-lc. CI runs it in the `rust` job of `ci.yml` and in `desktop.yml` |
| Signed (G7) | **Gate, not done** | Ephemeral updater keys only, kept in the scratchpad and never committed. `desktop/release/updater.example.json` is the secret-free template |

E1–E8 now all pass. The OS notification banner still needs a human check. Phase 6 is **complete except gate G7**, signing (Apple Developer ID with notarization, a Windows Authenticode certificate, and the production updater key and feed).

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
| `f963e31` | docs(desktop): this report |
| `f3096b5` | feat(desktop): offline-only runtime fallback (D6.4 amendment), with 3 new E2 tests |
| (this commit) | chore/docs(desktop): E5 run 2 and Windows CI evidence; artifact hashes in `desktop.yml` |

## Open issues

1. **E5 offline relaunch: resolved** by the D6.4 amendment and `f3096b5`. Run 2 passes. The banner text is tested in vitest. The self-test window is hidden, so nobody saw the banner in the app.
2. **Windows E4/E6 passed on the first CI run.**
   - Windows uses a stdlib mock upstream, not the demo API.
   - The artifact sha256 table in that run's `artifacts.txt` came out empty. That is fixed in `desktop.yml`, but the fix has not run yet.
   - `concurrency: cancel-in-progress` cancelled the earlier run 38782502384 when the next push landed. Each Windows run takes about 20 minutes.
3. **Notification click.** `tauri-plugin-notification` has no desktop click callback, so navigating to `/terminal?alert=<id>` is not implemented. The OS banner needs a human check. No notification permission was changed.
4. **Feature unification.** `rusqlite` `bundled` from the proxy unifies with `fa-cache` whenever the whole workspace is built together, as in CI clippy. `cargo test -p fa-cache` alone still links the system SQLite. The full-workspace clippy was not run locally. The proxy crate is clippy-clean with `-D warnings`.
5. **Route snapshot drift.** Phases 7 and 8 keep adding routes. After `python -m api.openapi > web/openapi.json`, run `python3 rust/fa-desktop-proxy/tests/fixtures/refresh_openapi_routes.py` and classify the new routes in `src/routes.rs`. The drift test fails until that is done.
6. **Disk.** About 8.3 GB was free at the end, so `desktop/src-tauri/target` (1.2 GB) and `rust/target-proxy` (0.7 GB) were kept for a rebuild after decision 1. Both are gitignored. Delete them when they are no longer needed.
