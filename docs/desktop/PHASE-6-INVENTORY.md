# Phase 6 inventory (Tauri 2 desktop and web release)

Scouted 2026-10-15 on branch build/session-3 (read-only). Phase row: docs/handoffs/SESSION-3-BRIEF.md:25.

## 1. Rust crates and wasm
- Workspace: rust/Cargo.toml:7 members = fa-cache, fa-core, fa-core-py, fa-gateway, fa-ingest, fa-ingest-cli, fa-search; default-members (line 9) excludes fa-core-py. edition 2021, rust-version 1.80 (line 13). No rust-toolchain file; CI pins 1.99.0 (.github/workflows/ci.yml:162). Local rustc/cargo 1.99.0.
- fa-core: pure calc (serde, serde_json, indexmap, rust_decimal; no I/O, no FFI). Builds native, wasm32-wasip1 (tests under wasmtime) and wasm32-unknown-unknown (CI ci.yml, "Build fa-core for the browser target").
- fa-ingest: pure ingest stages: HTML to text (html5ever), chunking, BPE tokenizer (bpe.rs), diff, cache decisions (src/cache.rs), facts, exhibits. Cargo.toml comment: builds for wasm32-wasip1 and wasm32-unknown-unknown; CI tests wasip1 and builds unknown-unknown.
- Wasm status: BUILD ONLY. There is no wasm-bindgen / wasm-pack anywhere (grep of rust/ finds no wasm_bindgen), no JS glue, no .wasm artifact checked in, and the web app does not load any wasm. A browser/webview wasm module would need a new binding crate (wasm-bindgen) plus a web loader. Tauri desktop can instead call the crates natively (no wasm needed).
- fa-cache: rust/fa-cache/src/lib.rs. Read-only audit of the EDGAR file cache: list_cache (39), read_entry (102), walk (111, parallel), decision_counts, entry_json, write_manifest (236) writing a SQLite manifest "fa-cache-manifest-v1" via rusqlite 0.40 (system SQLite, not bundled; macOS has it, Windows would need `bundled`). It is an audit tool, not a runtime cache store; it never writes entries. A desktop "local cache" is NOT yet implemented; fa-cache is the closest building block (decisions come from fa_ingest::cache). docs/rust/S5.8-REPORT.md:173 says "a PyO3 or desktop (Tauri) caller of fa_ingest::cache is future work".
- fa-search: rust/fa-search/src/lib.rs (analyzer, index, pgparse, rank, tsquery). tantivy 0.26 (mmap, lz4), rust-stemmers; shadow lexical search over a JSONL export of chunks; owns its index files, never talks to Postgres. Usable on desktop for offline lexical search; tantivy mmap is not wasm-safe. rust-version 1.86.
- fa-gateway: axum/hyper edge gateway (sessions, rate limits, SSE passthrough) in front of FastAPI; built as release binary in CI. Deployment component, not a desktop component (but a reference for sidecar proxying).
- fa-core-py (PyO3 abi3-py312), fa-ingest-cli (batch runner; bins incl. fa-split-chunk-cli).
- Tauri: NONE. No src-tauri, tauri.conf.json, Tauri crate or @tauri-apps package anywhere (find/grep of Cargo.toml, package.json, *.yml). Clean slate.

## 2. cl100k ranks (packaging blocker)
- File: rust/fa-ingest/data/cl100k_base.bpe.gz (456,289 bytes), included with include_bytes! at rust/fa-ingest/src/bpe.rs:33; also rust/fa-ingest/data/NOTICE-cl100k_base.txt; generator rust/fa-ingest/tools/gen_bpe.py (RANKS_URL line 40); hashes in rust/fa-ingest/src/bpe_tables.rs:6-8.
- Used by fa-ingest (bpe::cl100k()), hence fa-ingest-cli, fa-ingest-py, and anything linking fa-ingest (a desktop shell would embed it in the binary).
- Provenance: converted from tiktoken 0.14.0's locally cached copy of openaipublic cl100k_base.tiktoken after checking sha256 223921b7...b2a7; lossless, tested by bpe::tests::vendored_ranks_rebuild_tiktokens_file.
- Licence: NOTICE says the ranks file "has no licence statement of its own", treated as covered by tiktoken's MIT (Copyright 2022 OpenAI, Shantanu Jain), and explicitly: "Confirm this reading before shipping the data inside a distributed product binary." SESSION-3-HANDOFF.md:110-ish repeats it. Status: OPEN, needs a human/legal call (options: ship with MIT notice, or fetch at first run into the user cache instead of embedding).
- Python side also pulls it at image build (Dockerfile:85, deploy/gateway/Dockerfile:122) via tiktoken; already shipped in the web image.

## 3. Web app
- web/package.json scripts: dev (vite --port 5173), build (tsc -b && vite build), preview, test (vitest run), lint (tsc --noEmit), types (openapi-typescript), e2e (playwright). React 19, react-router-dom, tanstack query, zustand, recharts, vite 6. Node 22 local.
- web/vite.config.ts: no `base` set (defaults "/"), outDir dist, manualChunks charts/vendor; dev proxy "/api" -> http://127.0.0.1:8530 (line 8). Comment: production serves web/dist from the same FastAPI process so /api is same-origin.
- API access: web/src/api/client.ts:1-2,24 `fetch(path)` with RELATIVE paths ("/api/..."), no base URL setting, no import.meta.env / VITE_ use anywhere in web/src (grep). Mutations send CSRF_HEADERS {"X-Requested-With":"filings-analyst"} (client.ts:44) and credentials "same-origin" (client.ts:51; also research/economicSourceAssets.ts:247). Session is an httponly SameSite=Lax cookie set by api/session.py:121-123 (CSRF header check at session.py:31,150). Streams: web/src/api/stream.ts (SSE over POST).
- Tauri implication: the webview origin is tauri://localhost (macOS/Linux) or http://tauri.localhost (Windows), so relative /api breaks and cross-site cookies with SameSite=Lax will not be sent. Options: (a) run a local FastAPI/uvicorn sidecar and have the webview load http://127.0.0.1:PORT (same-origin, zero web change; simplest); (b) add an API_BASE setting in client.ts/stream.ts/economicSourceAssets.ts plus CORS and cookie changes on the API (api has no CORSMiddleware; grep found none). Needs a decision.
- Routing: D1 in docs/terminal/PHASE-3-SPEC.md:40: terminal at /terminal via path check in web/src/main.tsx:11-20 (isTerminalPath, lazy chunk, no react-router); classic stays default at "/" with "Open terminal" link; switching default deferred until A1-A15 pass. docs/handoffs/SESSION-3-HANDOFF.md:109 says decide D1 as part of the web release or record as a question. Tauri needs history fallback for /terminal (FastAPI provides it; a static tauri asset protocol would not).

## 4. FastAPI start and run modes
- Dockerfile:117 CMD python -m uvicorn api.main:app --host 0.0.0.0 --port 8080 --timeout-graceful-shutdown 95; EXPOSE 8080; healthcheck /api/health/live (line 110); web/dist copied in (line ~99); one worker by design.
- Makefile: run (uvicorn api.main:app --port 8530), api (--reload), demo-api (`APP_MODE=demo`, line 28-29), web, build-web, e2e (Playwright against demo API on port 8531, builds web first), types.
- Env vars (api/ and fa/config.py greps): APP_MODE (demo|live|auto; fa/config.py:152, api/runtime.py:65), DATABASE_URL (required for live, config.py:270), OPENAI_API_KEY, SESSION_SECRET, SESSION_COOKIE_SECURE, SEC_USER_AGENT, CACHE_DIR, WEB_DIST (api/main.py:39), model/cost/limit knobs (GEN_MODEL, FAST_MODEL, EMBED_*, ANSWER_*, INGEST_*, RESPONSE_CACHE_*, SESSION_QUESTION_LIMIT, OPERATOR_DAILY_SPEND_LIMIT_USD, WEB_ENRICH, WATCHER_ACTIVE_DAYS, ...).
- Without Postgres: yes in APP_MODE=demo ("synthetic fixtures, no keys, no database", docs/DEPLOY.md:50-51; api/runtime.py:3). UI shows "Demo data - synthetic" badge (web/src/terminal/Terminal.tsx:183) and charts mark is_synthetic. Live mode needs Postgres+pgvector (Supabase prod) and an OpenAI key, so a desktop build is demo-only until a hosted-API/remote-base-URL or local-store decision is made. A desktop sidecar would need bundled Python (PyInstaller or similar) with the native wheels, or a thin remote client against the hosted API.

## 5. Notifications
- None. No Notification API, no service worker, no manifest (grep of web/src, web/index.html). web/src/features/calendar/savedEvents.ts:9-10 states saving is a browser bookmark because "notification delivery requires the accounts/scheduler stage". Alerts are app-open checks only (docs/PROTOTYPE-CAPABILITY-MATRIX.md:35; web/src/features/alerts/). OS notifications on desktop would use tauri-plugin-notification fed by phase 8 watcher/alert rules; no server push exists yet.

## 6. Local toolchain (this Mac, no installs done)
- rustc 1.99.0 (b940084d7 2026-09-28), cargo 1.99.0, node v22.22.0, npm 10.9.4, xcode-select /Applications/Xcode.app/Contents/Developer.
- ~/.cargo/bin: cargo, cargo-clippy, cargo-fmt, cargo-miri, clippy-driver, rls, rust-analyzer, rust-gdb(gui), rust-lldb, rustc, rustdoc, rustfmt, rustup. `cargo install --list` empty. `cargo tauri` -> "no such command"; no @tauri-apps/cli in web/node_modules (web/node_modules absent in this worktree anyway). wasm-pack and wasm-bindgen not installed.
- rustup targets installed: aarch64-apple-darwin, wasm32-unknown-unknown, wasm32-wasip1. No x86_64-apple-darwin (needed for universal mac build) and no Windows targets.
- DISK: 8.8 GiB free of 460 GiB (98% full). Rust workspace comment (Cargo.toml:21) already notes the nearly full host disk. A Tauri build (cargo-tauri install plus target dir, plus node_modules) can take several GB; plan to use a lean profile and clean target dirs.

## 7. CI (.github/workflows/ci.yml, single workflow, push + pull_request)
- Jobs: test (:11), web (:60), e2e (:82), image (:134), rust (:158), python-shadow (:238). ALL runs-on ubuntu-24.04. No macOS or Windows runners, no matrix, no release/tag workflow. rust job installs wasm targets and wasmtime and runs the fa-core/fa-ingest wasm tests and builds. Phase 6 "install and update tested on macOS and Windows" needs new jobs on macos-latest and windows-latest (and real signing secrets, which are a gate).

## 8. Docs on desktop, Tauri, signing, update
- docs/HANDOFF-terminal-v3-modern-rust.md:76-121: Option A chosen: Rust core + Tauri 2 shell + web UI; UI stays TypeScript/React inside Tauri and ships unchanged as web for individuals.
- docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md:37: row 6, depends on 5 and 11; acceptance text as in the brief.
- docs/AUTONOMOUS-BUILD-SESSIONS.md:83,90: code-signing certificates are an accounts gate; Phase 6 external dependency is Apple and Windows signing identities; agent prepares and marks blocked, never counts untested as done.
- docs/handoffs/SESSION-2B-HANDOFF.md:14 (phase 6 not started, needs phase 3 done); docs/handoffs/SESSION-3-HANDOFF.md:103,109-110 (scout list, D1, build unsigned and record the gate, cl100k licence).
- docs/rust/S5.8-REPORT.md:173 (desktop caller of fa_ingest::cache is future work).
- Planned but nonexistent: auto-update server/feed, signing keys, notarization, updater signing key (Tauri updater needs its own minisign key pair and a hosted latest.json). Nothing written beyond the above. docs/desktop/ did not exist before this file.

## Gaps and gates for the spec
1. Backend topology decision: local sidecar vs hosted API base URL (item 3, 4). Biggest design fork.
2. Local cache: define on top of fa-cache (manifest) and fa-search (index); no runtime store exists.
3. cl100k licence confirmation (item 2) before any distributed binary.
4. Signing identities (Apple Developer ID plus notarization, Windows cert) and Tauri updater keypair: accounts gate; build unsigned meanwhile.
5. CI: add macOS and Windows jobs; verifying install and update on Windows cannot be done on this Mac.
6. Disk: 8.8 GiB free.
7. D1 default-route decision for web release.
