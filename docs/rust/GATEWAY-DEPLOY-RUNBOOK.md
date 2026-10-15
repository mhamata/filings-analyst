# fa-gateway deploy runbook: a blue-green gateway group in front of the unchanged app

Prepared 2026-10-14 (2026-10-15 UTC) by Session 1, slice G3, for [Phase 2 decision 1](PHASE2-SPEC.md). **Status: planned and checked locally; nothing is built on Fly or deployed.** This runbook authorizes nothing: every step that changes production waits for the approval in [section 9](#9-approval-request-for-docshandoffspending-approvalsmd). Evidence for every "checked locally" claim is in [the G3 report](reports/G3-deploy-prep.md). A claim marked "(external, verify)" comes from general knowledge of Fly.io or flyctl, not from this repository or a test. Confirm it before relying on it.

**Client outcome.** When the user approves, the Rust gateway becomes the public entry point as its own process group, released blue-green, in front of the `app` group. The `app` group keeps its v68 image, its volume and its rolling strategy. A visitor's existing session cookie keeps working across the switch, and one command restores today's release.

## 0. Summary

| | |
|---|---|
| Topology after go-live | Fly proxy → `gateway` machines (fa-gateway on `0.0.0.0:8080`) → private network → `app` machine (uvicorn, v68 image, volume) |
| What changes for `app` | Listen address only (`--host 0.0.0.0` → `--host=`, IPv4 and IPv6), no public service, its own liveness check. Same image (v68), same command otherwise, same volume, same env |
| Steps | 1 app dual-stack (still public) → 2 gateway created (both groups public) → 3 app leaves the public pool → 4 optional streamed answer (model spend). The public URL has a healthy target throughout |
| Rollback | `deploy/gateway/rollback-to-v68.sh --confirm` (section 6) |
| Time | About 45 minutes including a 30-minute hold in step 2 |

| File | Role |
|---|---|
| [`deploy/gateway/Dockerfile`](../../deploy/gateway/Dockerfile) | The root Dockerfile verbatim, plus a pinned Rust 1.99 stage that builds `fa-gateway --release --locked`, plus one layer with the binary. `APP_BASE` chooses the Python base: this checkout's stages (default) or the v68 image |
| [`deploy/gateway/Dockerfile.dockerignore`](../../deploy/gateway/Dockerfile.dockerignore) | The root `.dockerignore` verbatim plus `rust/target*` and `.claude/` |
| [`deploy/gateway/fly.toml`](../../deploy/gateway/fly.toml) | Final topology |
| [`deploy/gateway/fly.transition.toml`](../../deploy/gateway/fly.transition.toml) | Same, but `[http_service]` serves both `app` and `gateway` (steps 1 to 3 and the rollback) |
| [`deploy/gateway/check_gateway_deploy.py`](../../deploy/gateway/check_gateway_deploy.py) | Static checks: tomllib parse, allowed differences, Dockerfile parity, shutdown-window order, root files unchanged |
| [`deploy/gateway/smoke_gateway.py`](../../deploy/gateway/smoke_gateway.py) | Black-box smoke checks against any base URL; no model spend unless `--allow-model-spend` |
| [`deploy/gateway/rollback-to-v68.sh`](../../deploy/gateway/rollback-to-v68.sh) | One-command rollback and removal |

## 1. Facts and assumptions behind the plan

| # | Fact or assumption | Evidence | Consequence |
|---|---|---|---|
| 1 | The `app` group must stay `rolling`: its corpus volume cannot be shared by blue-green replacements | `fly.toml:95-98`, inventory section 0 item 4 | `[deploy] strategy = "rolling"` is kept |
| 2 | `[deploy]` is app-wide; fly.toml has no per-group strategy | (external, verify) | Blue-green for the gateway is chosen per invocation: `--process-groups gateway --strategy bluegreen` |
| 3 | `fly deploy --process-groups <group>` limits a release to one group and leaves the others on their images | Release 67 used `--process-groups app` and kept the watcher's prior image (`docs/PRODUCTION.md:156-158`) | Every command here names its group |
| 4 | flyctl may refuse `bluegreen` while any group of the app mounts a volume | (external, verify) | Fallback in section 4: two gateway machines released `rolling` (one always serves) |
| 5 | `uvicorn --host ::` listens on IPv6 only, because asyncio sets `IPV6_V6ONLY`; `--host=` (empty) listens on IPv4 and IPv6 | Checked locally with uvicorn 0.52.4 and click 8.5.0, the versions in `requirements.lock` (G3 report) | The app command uses `--host=`, so the private network (IPv6) and IPv4 probes both work |
| 6 | Fly's proxy reaches machines over IPv4 | Production today: uvicorn binds `0.0.0.0` and serves through `[http_service]` | The gateway listens on `0.0.0.0:8080`. It is then not reachable over the IPv6 private network, which is what makes `GATEWAY_TRUST_FLY_HEADERS=1` safe |
| 7 | Fly's private network is IPv6, and `app.process.filings-analyst.internal` resolves to the started machines of the `app` group | (external, verify); step 1 probes it before anything depends on it | `GATEWAY_UPSTREAM = "http://app.process.filings-analyst.internal:8080"`. The gateway resolves the name again for each new upstream connection (`upstream.rs:76-82`, hyper `HttpConnector`) |
| 8 | Fly secrets are app-wide, so the gateway machines receive the same `SESSION_SECRET` | (external, verify) | Proven at go-live without printing the secret: the startup log field `session_secret_set: true` and the cookie-continuity smoke |
| 9 | `[env]` is app-wide; the Python code never reads `GATEWAY_*` | `grep -rln GATEWAY_ --include=*.py api fa services` finds nothing | Gateway settings sit in `[env]` harmlessly |
| 10 | This branch carries Python commits newer than production's `465fa7b` | `docs/baseline/PRODUCTION-CUTOVER-CHECK-2026-10-15.md:18` | The `app` group is always deployed with `--image $V68_IMAGE`, never built from this branch during go-live. The gateway image is built with `APP_BASE=$V68_IMAGE` |
| 11 | The current gateway build requests modes it does not implement yet: it reports `sessions_effective: Passthrough`, `limits_effective: Off` and `cache_effective: Off` | Startup log in the local rehearsal (G3 report) | What goes live is what the startup log's `*_effective` fields say. Record them; do not describe edge limits or caches as live until they say so |
| 12 | Once `app` leaves `[http_service]`, Fly's proxy no longer auto-starts the stopped spare `app` machine if the running one fails | (external, verify) | If the running app machine dies, start the spare by hand: `fly machine start <id>`. Do not keep both started, because per-session counters are per process (`docs/PRODUCTION.md`, Scale) |
| 13 | `kill_timeout` (120 s) applies to all groups. Order: uvicorn graceful 95 s ≤ gateway drain 100 s < 120 s | `fly.toml:13`, `config.rs` `DEFAULT_DRAIN_SECONDS`, checked by `check_gateway_deploy.py` | A stopping gateway keeps proxying every stream the app would finish, and exits before it is killed |
| 14 | A stopping app machine can need about 185 s in the worst case (95 s connection wait, then the 90 s detached-worker drain) | Inventory section 5.1 | Pre-existing and unchanged here. Raising `kill_timeout` is decision (c) in section 9 |
| 15 | Whether a blue-green release stops the old gateway with SIGTERM and `kill_timeout`, or destroys it outright | (external, verify) | If destroyed outright, a stream in flight on the old gateway ends early. The visitor sees the `stream_ended` card, and the app still finishes and settles the work (inventory section 5 invariant 9). Release the gateway when no answer is streaming |
| 16 | Fly's `fly-force-instance-id` request header routes a public request to one machine; Fly's edge does not add `x-request-id` | (external, verify) | The smoke checks use the header to compare the two paths in step 2. If the edge does add `x-request-id`, the step 1 run with `--expect direct` fails on that marker alone; rerun with `--expect any` and use the `fly ssh` fallback in step 2 |

## 2. Preconditions (all must hold before step 1)

1. **Approval.** The user has approved G3 ([section 9](#9-approval-request-for-docshandoffspending-approvalsmd)) and answered decisions (a) to (d).
2. **Gateway build green.** `cd rust && cargo test -p fa-gateway` passes. The contract tests pass in equal numbers direct and through the gateway, and the latency report exists ([PHASE2-SPEC.md](PHASE2-SPEC.md), "Tests and evidence"). If the release is to run with native sessions, that slice is merged and its Python cross-verification test (`api.session.parse_token` on gateway-minted tokens) is green.
3. **Static checks.** From the release checkout: `python3 deploy/gateway/check_gateway_deploy.py` ends with `all checks passed`. This also proves the root `Dockerfile`, `fly.toml` and `.dockerignore` are unchanged.
4. **The image has been built once outside production.** Either the CI job in [section 8](#8-proving-the-image-before-production-proposed-ci-job) is green, or a `fly deploy --build-only` on Fly's remote builder succeeded (covered by approval item 1). Record the linux/amd64 binary and image sizes.
5. **Rust base pinned.** Replace `rust:1.99.0-slim-bookworm` in `deploy/gateway/Dockerfile` with `rust:1.99.0-slim-bookworm@sha256:<digest>` (from `docker buildx imagetools inspect rust:1.99.0-slim-bookworm`), then rerun the static checks.
6. **Clean release checkout.** Build from a checkout of the approved commit, so the build context holds only reviewed files: `git worktree add /tmp/fa-gateway-release <approved-commit> && cd /tmp/fa-gateway-release`. Local Docker is not needed; Fly's remote builder compiles the image.
7. **Production snapshot (read-only).**

   ```bash
   export APP=filings-analyst
   export V68_IMAGE=registry.fly.io/filings-analyst:community-pass-20260911-465fa7b
   export BASE=https://filings-analyst.fly.dev
   export EVID="$HOME/fa-gateway-golive-$(date -u +%Y%m%dT%H%MZ)"; mkdir -p "$EVID"
   fly status --app "$APP" | tee "$EVID/before-status.txt"
   fly releases --app "$APP" --image | head -5 | tee "$EVID/before-releases.txt"
   fly machines list --app "$APP" | tee "$EVID/before-machines.txt"
   fly secrets list --app "$APP" | tee "$EVID/before-secrets.txt"     # names and digests only
   fly config show --app "$APP" > "$EVID/before-config.json"
   python3 - "$EVID/before-config.json" <<'PY'
   import json, sys, tomllib
   deployed = json.load(open(sys.argv[1]))
   local = tomllib.load(open("fly.toml", "rb"))
   for key in ("processes", "env"):
       print(f"{key:10} {'same' if deployed.get(key) == local.get(key) else 'DIFFERENT'}")
   print("http_service (compare by eye):", json.dumps(deployed.get("http_service"), sort_keys=True))
   PY
   export APP_MACHINE=<id of the started app machine; 8ee33da7309308 on 2026-10-15>
   ```

   Go on only if: the latest release is v68 with image `$V68_IMAGE`; one `app` machine is started; `SESSION_SECRET` is listed; and `processes` and `env` print `same`. If they differ, the root `fly.toml` is not today's release, and the rollback would not restore it. Reconcile first.
8. **Effective `REQUIRE_USER_KEY` known** (`fly.toml:27` says `"0"`; `docs/PRODUCTION.md` says `1`; a secret can override). It decides whether step 4 spends operator money.
9. **Quiet window.** No ingestion or answer streaming (check `fly logs` for `/api/answers` and `/ingest`). Someone who can act on a rollback is present.

## 3. Go-live

Run from the root of the release checkout, with the variables from precondition 7 set.

### Step 1: app group listens on IPv4 and IPv6 (still public, still v68)

```bash
fly deploy . --app "$APP" --config deploy/gateway/fly.transition.toml \
  --image "$V68_IMAGE" --process-groups app --strategy rolling
```

Expected: the app machine restarts once (the same short gap as any release today), on the same v68 image, with `--host=`. The watcher is untouched, and no gateway machine exists yet.

```bash
python3 deploy/gateway/smoke_gateway.py --base-url "$BASE" --expect direct \
  --save-cookie "$EVID/cookie-before" | tee "$EVID/smoke-step1.txt"
fly ssh console --app "$APP" --machine "$APP_MACHINE" --command \
  "python -c \"import urllib.request as u; print(u.urlopen('http://app.process.filings-analyst.internal:8080/api/health/live', timeout=5).read())\""
```

Pass: all required smoke checks pass, and a session cookie minted by Python is saved for later. The `fly ssh` probe prints `b'{"status":"ok"}'`, which proves that the `.internal` name resolves and that the app accepts private-network (IPv6) connections. `fly ssh` issues an SSH credential (approval item 3). If either check fails, run the rollback (section 6) and stop.

### Step 2: create the gateway group (it joins the public pool beside the app)

```bash
fly deploy . --app "$APP" --config deploy/gateway/fly.transition.toml \
  --dockerfile deploy/gateway/Dockerfile \
  --ignorefile deploy/gateway/Dockerfile.dockerignore \
  --build-arg APP_BASE="$V68_IMAGE" \
  --process-groups gateway --ha=false \
  --image-label "gateway-$(date -u +%Y%m%d)-$(git rev-parse --short HEAD)"
```

Expected: the remote builder compiles `fa-gateway`. The image is v68's layers plus one binary layer. One `gateway` machine (shared-cpu-1x, 512 MB) starts, passes `/api/health/live` and begins taking part of the public traffic. `--ha=false` keeps it to one machine (external, verify); drop it if decision (b) is two. If the builder cannot pull `$V68_IMAGE` for `APP_BASE` (external, verify), drop that `--build-arg`. The Python stages are then built from the checkout, which gateway machines never run, and the app group keeps the v68 image regardless.

```bash
fly machines list --app "$APP"
export GATEWAY_MACHINE=<id of the new gateway machine>
fly logs --app "$APP" --machine "$GATEWAY_MACHINE" --no-tail | grep '"gateway starting"' | tee "$EVID/gateway-startup.txt"
python3 deploy/gateway/smoke_gateway.py --base-url "$BASE" --via-machine "$GATEWAY_MACHINE" \
  --expect gateway --check-cookie "$EVID/cookie-before" --repeat 20 | tee "$EVID/smoke-step2-gateway.txt"
python3 deploy/gateway/smoke_gateway.py --base-url "$BASE" --via-machine "$APP_MACHINE" \
  --expect direct --repeat 20 | tee "$EVID/smoke-step2-direct.txt"
```

Pass:

- The startup line shows `listen 0.0.0.0:8080`, the `.internal` upstream, `session_secret_set: true`, `trust_fly_headers: true` and `drain_seconds: 100`. Its `*_effective` fields are recorded as what is live.
- All required smoke checks pass on both paths.
- **Cookie continuity:** the cookie Python minted in step 1 is accepted through the gateway (no new `fa_session`), and the tampered-cookie control is replaced.
- The two `--repeat 20` runs, taken in the same minute against the same app machine, are the production before (direct) and after (gateway) p50/p95 for section 5.

If `fly-force-instance-id` turns out not to route by machine (fact 16), probe the gateway from inside instead:

```bash
fly ssh console --app "$APP" --machine "$GATEWAY_MACHINE" --command \
  "python -c \"import urllib.request as u; r=u.urlopen('http://127.0.0.1:8080/api/health/ready', timeout=10); print(r.status, r.headers.get('x-request-id'), r.read()[:200])\""
```

Hold this state for at least 30 minutes and watch section 5. Both paths serve, so a fault here touches only part of the traffic.

### Step 3: the switch (the app leaves the public pool)

```bash
fly deploy . --app "$APP" --config deploy/gateway/fly.toml \
  --image "$V68_IMAGE" --process-groups app --strategy rolling
```

Expected: the app machine restarts once more. Meanwhile the gateway stays healthy and answers proxied requests with `503 {"error":{"code":"unavailable",...}}` and `Retry-After: 5`. Afterwards the app has no public service but has its `app_live` check, and every public request goes through the gateway.

```bash
fly checks list --app "$APP" | tee "$EVID/checks-after.txt"
python3 deploy/gateway/smoke_gateway.py --base-url "$BASE" --expect gateway \
  --check-cookie "$EVID/cookie-before" --repeat 20 | tee "$EVID/smoke-step3.txt"
```

Pass: the `app_live` check and the gateway's service check are passing. Every response carries `x-request-id` without any routing header, and the step 1 cookie is still accepted.

### Step 4 (optional, separate approval: model spend): one streamed answer through the gateway

```bash
python3 deploy/gateway/smoke_gateway.py --base-url "$BASE" --expect gateway \
  --check-cookie "$EVID/cookie-before" --sse-answer --allow-model-spend \
  --question "What was Apple's revenue in its latest fiscal year?" --ticker AAPL | tee "$EVID/smoke-step4-sse.txt"
```

Pass: `200 text/event-stream` with headers flushed at once. The first frame is `status`, `answer` comes before `done`, and there is exactly one terminal frame, at the end. No gap is longer than about 15 s plus network time (keepalives). Cost: one question at the operator's expense when `REQUIRE_USER_KEY=0`. When it is `1`, the app answers `409 api_key_required` before any generation (free), and this check fails by design; run the question in a browser with your own key instead.

### Step 5: record

Add to `docs/PRODUCTION.md`: the release numbers, image labels, machine ids, the startup line's effective modes, the smoke results with dates, and the direct vs gateway p50/p95 from step 2. Store the evidence directory alongside.

## 4. Later gateway releases (blue-green)

```bash
fly deploy . --app "$APP" --config deploy/gateway/fly.toml \
  --dockerfile deploy/gateway/Dockerfile --ignorefile deploy/gateway/Dockerfile.dockerignore \
  --build-arg APP_BASE="$V68_IMAGE" \
  --process-groups gateway --strategy bluegreen \
  --image-label "gateway-$(date -u +%Y%m%d)-$(git rev-parse --short HEAD)"
```

- Never omit `--process-groups gateway`, or the release also rolls `app` and `watcher` onto this image.
- If flyctl refuses `bluegreen` because of the volume (fact 4), run `fly scale count gateway=2 --app "$APP"` once (a second machine's cost) and release with `--strategy rolling`: one gateway serves while the other restarts.
- **Escape hatches.** Change one value in `deploy/gateway/fly.toml` and release as above: `GATEWAY_SESSIONS = "passthrough"`, `GATEWAY_LIMITS = "off"`, `GATEWAY_CACHE = "off"`.
- **App releases after go-live** use `--config deploy/gateway/fly.toml --process-groups app --dockerfile Dockerfile`, or `--image <tag>`. ⚠️ Until `deploy/gateway/fly.toml` is promoted to the repository root (decision (d)), **never run a bare `fly deploy` from the root**. The root config has no `gateway` group and puts the public service back on `app` with an IPv4-only listener. flyctl would offer to destroy the gateway machines (external, verify) and ship this branch's Python code at the same time.

## 5. What to watch (first hour closely, then daily for a week)

```bash
fly status --app "$APP"; fly checks list --app "$APP"
fly logs --app "$APP" --machine "$GATEWAY_MACHINE" --no-tail > "$EVID/gateway-logs.txt"
python3 - "$EVID/gateway-logs.txt" <<'PY'
import json, sys
rows = []
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    start = line.find("{")
    try:
        record = json.loads(line[start:]) if start >= 0 else {}
    except ValueError:
        continue
    if record.get("target") == "fa_gateway::access":
        rows.append(record)
def p95(values):
    values = sorted(values)
    return values[max(0, -(-len(values) * 95 // 100) - 1)] if values else float("nan")
errors = [r for r in rows if r["status"] >= 500]
gets = [r["duration_ms"] for r in rows if r["method"] == "GET"]
answers = [r["ttfb_ms"] for r in rows if r["path"] == "/api/answers"]
print(f"requests {len(rows)}  5xx {len(errors)} ({100 * len(errors) / max(1, len(rows)):.2f}%)  "
      f"GET p95 {p95(gets):.1f} ms  /api/answers time-to-headers p95 {p95(answers):.1f} ms")
print("outcomes:", sorted({str(r.get("outcome")) for r in rows}))
PY
grep -c 'sk-' "$EVID/gateway-logs.txt"     # must print 0
```

The gateway logs one JSON line per request (`target: fa_gateway::access`) with `method`, `path` (no query string, `sk-` redacted), `status`, `ttfb_ms`, `duration_ms`, `bytes`, `request_id` and `outcome` (`complete`, `upstream_idle_timeout`, `upstream_error`, ...). It logs `WARN fa_gateway::upstream "upstream did not answer"` when the app is unreachable. `--no-tail` returns only recent lines (external, verify); for longer windows use the Fly dashboard's log search.

| Signal | Healthy | Roll back (section 6) when |
|---|---|---|
| Gateway 5xx share | Under 1%, apart from 503s during an app restart | Above 1% over 10 minutes outside a restart, or repeated `502 bad_gateway` |
| GET p95 through the gateway | Within 25 ms or 20% (whichever is larger) of step 2's direct p95 for the same paths | Above that for 10 minutes |
| Streams | `/api/answers` lines end `complete` | Any `upstream_error` or `upstream_idle_timeout` on `/api/answers` while the app's log shows the answer finished |
| Sessions | Visitors keep their question counter | Reports of losing it, or the cookie-continuity smoke fails |
| Logs | `grep -c 'sk-'` prints 0 | Any `sk-` (also report it as a bug) |
| Gateway memory (Fly dashboard) | Flat, well under 512 MB | Rising toward the limit |
| App machine | `app_live` passing | Down with the spare stopped: start the spare (`fly machine start <id>`), no rollback needed |

## 6. Rollback in one command

```bash
deploy/gateway/rollback-to-v68.sh --confirm      # from the repository root of the release checkout
```

It works from any step and restores image `registry.fly.io/filings-analyst:community-pass-20260911-465fa7b` (release v68) with the root `fly.toml`. It refuses to run if the root `fly.toml` differs from the reviewed file (sha256 `910930a11511f3aaddeab0c22b566aa36d511199dd11848f06298928c9eb12ca`). The three commands it runs, each waiting for the last:

1. `fly deploy . --config deploy/gateway/fly.transition.toml --image $V68_IMAGE --process-groups app --strategy rolling` puts the app back in the public pool while it still listens on IPv6, so the gateway keeps working.
2. ⚠️ `fly scale count gateway=0` destroys the gateway machines. They are stateless (no volume, no secrets of their own), and the next gateway deploy recreates them. fly asks for confirmation. If this step fails, the script stops before step 3 and prints the manual commands (`fly machines list`, then `fly machine destroy <id> --force`).
3. `fly deploy . --config fly.toml --image $V68_IMAGE --process-groups app --strategy rolling` restores today's exact app command (`--host 0.0.0.0`) and the public service on `app`.

It ends with `fly status` and a liveness request. Steps 1 and 3 each restart the app machine once, which is the same short gap as any release. The watcher is never touched. Afterwards, run `python3 deploy/gateway/smoke_gateway.py --base-url "$BASE" --expect direct`.

## 7. Removing the gateway entirely

1. Run the rollback (section 6). Production is then release v68's image, the root `fly.toml` and no `gateway` machines.
2. Nothing else needs cleaning: go-live creates no volume, IP address, certificate or secret. The gateway image stays in `registry.fly.io`, unused.
3. The repository is unaffected: the root `Dockerfile` and `fly.toml` never changed. `deploy/gateway/` and this runbook are inert and can stay or go in a normal commit.

## 8. Proving the image before production (proposed CI job)

Not applied. The main loop owns `.github/workflows/ci.yml`. The job builds the gateway image the way Fly would, boots the app and the gateway as two containers, runs the smoke checks through the gateway and checks the logs for `sk-`.

```yaml
  gateway-image:
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4
      - name: Static checks for the gateway deploy proposal
        run: python3 deploy/gateway/check_gateway_deploy.py
      - name: Build the gateway image (production stages plus fa-gateway)
        run: DOCKER_BUILDKIT=1 docker build --file deploy/gateway/Dockerfile --tag filings-analyst-gateway:ci .
      - name: Boot the app and the gateway in demo mode and smoke-test through the gateway
        run: |
          docker network create fa-net
          docker run --detach --name fa-app --network fa-net \
            --env APP_MODE=demo --env WEB_ENRICH=0 --env ALLOW_PUBLIC_INGEST=0 --env WATCHER_ENABLED=0 \
            --env SESSION_SECRET=ci-only-secret --env SESSION_COOKIE_SECURE=1 \
            --env "SEC_USER_AGENT=Filings Analyst CI ci@example.invalid" \
            filings-analyst-gateway:ci python -m uvicorn api.main:app --host= --port 8080 --timeout-graceful-shutdown 95
          docker run --detach --name fa-gateway --network fa-net --publish 127.0.0.1:8080:8080 \
            --env GATEWAY_LISTEN=0.0.0.0:8080 --env GATEWAY_UPSTREAM=http://fa-app:8080 \
            --env SESSION_SECRET=ci-only-secret --env SESSION_COOKIE_SECURE=1 \
            filings-analyst-gateway:ci /usr/local/bin/fa-gateway
          for attempt in $(seq 1 60); do
            if curl --silent --fail http://127.0.0.1:8080/api/runtime > /dev/null; then break; fi
            sleep 1
          done
          python3 deploy/gateway/smoke_gateway.py --base-url http://127.0.0.1:8080 --expect gateway
          docker logs fa-gateway | grep -c "sk-" | grep -q '^0$'
          docker rm --force fa-app fa-gateway
```

If the runner's containers have IPv6 disabled, uvicorn's `--host=` may fail to bind `::`. That is worth knowing before Fly, where the private network needs IPv6. In that case use `--host 0.0.0.0` for this CI job only, and keep the Fly probe in step 1 as the IPv6 proof.

## 9. Approval request (for docs/handoffs/PENDING-APPROVALS.md)

Paste under "Gates (prepared work waiting for your yes)":

```markdown
### G3. Put the Rust gateway in front of production (Phase 2, Option B) — Session 1, 2026-10-15

- **Prepared, not applied.** `deploy/gateway/` (image build, fly configs, static checks, smoke checks, one-command rollback) and [the runbook](../rust/GATEWAY-DEPLOY-RUNBOOK.md). The root `Dockerfile` and `fly.toml` are unchanged. Checked locally: static checks, a `--locked` release build of the gateway, and a rehearsal against the demo app (cookie continuity, IPv6 upstream, 503 envelope, clean drain). Not yet checked: anything on Fly, and every item the runbook marks "(external, verify)".
- **What you would see.** The same site at the same address. The app keeps its v68 code and volume; a new small machine in front of it answers health checks and proxies everything else. Your current session cookie keeps working.
- **Request.** Approve, as one change window that you run or watch:
  1. Building the gateway image on Fly's remote builder (no local Docker).
  2. Three production deploys, in order (runbook section 3): (a) the app group on the v68 image, listening on IPv4 and IPv6; (b) one new `gateway` machine, shared-cpu-1x with 512 MB (a new monthly machine cost, about $3, external, verify); (c) moving the public service to the gateway.
  3. One `fly ssh console` on the app machine (issues an SSH credential) for the private-network probe.
  4. Running `deploy/gateway/rollback-to-v68.sh --confirm` without asking again if a rollback trigger in runbook section 5 fires. It destroys only the stateless gateway machines and restores release v68.
  5. Optional, a separate yes: one real streamed answer through the gateway. When `REQUIRE_USER_KEY=0`, it costs one operator-funded question.
- **Decisions needed with it.** (a) First release with `GATEWAY_SESSIONS=native` (proposed) or `passthrough`. (b) One gateway machine (proposed) or two. (c) Keep `kill_timeout` at 120 s (proposed), or raise it toward 190 s to cover the 185 s worst case of a stopping app machine. (d) When to promote `deploy/gateway/fly.toml` to the repository root; until then a bare `fly deploy` from the root would undo the topology.
- **Meanwhile.** Nothing changes in production. Gateway slices continue locally.
```
