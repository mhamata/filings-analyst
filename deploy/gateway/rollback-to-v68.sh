#!/usr/bin/env bash
# Roll production back to release v68 and remove the gateway group:
# image registry.fly.io/filings-analyst:community-pass-20260911-465fa7b, the
# repository-root fly.toml, no `gateway` machines. Prepared for
# docs/rust/GATEWAY-DEPLOY-RUNBOOK.md. It changes production, so it runs only
# with the user's approval (the go-live approval covers it).
#
#   deploy/gateway/rollback-to-v68.sh --confirm      # from the repository root
#
# Works from any rollout step. Three fly commands, each waiting for the last,
# so the public URL always has a working target:
#   1. app back into the public pool, still listening on IPv4 and IPv6, so the
#      gateway keeps working while both serve (transition config, v68 image);
#   2. destroy the gateway machines (stateless: no volume and nothing of their
#      own to lose; the next gateway deploy recreates them);
#   3. app back to the root fly.toml exactly (uvicorn on 0.0.0.0), v68 image.
# Steps 1 and 3 each restart the app machine once (rolling), as any release
# does. Watcher machines are never touched. fly asks before destroying anything.
set -euo pipefail

APP="filings-analyst"
V68_IMAGE="registry.fly.io/filings-analyst:community-pass-20260911-465fa7b"
# The root fly.toml as reviewed on 2026-10-14 (build/session-1). If it changed
# since, review the change, then rerun with EXPECTED_FLY_TOML_SHA256=<new hash>.
EXPECTED_FLY_TOML_SHA256="${EXPECTED_FLY_TOML_SHA256:-910930a11511f3aaddeab0c22b566aa36d511199dd11848f06298928c9eb12ca}"

die() { echo "rollback: $*" >&2; exit 1; }
run() { echo; echo "+ $*"; "$@"; }

[[ "${1:-}" == "--confirm" ]] || die "pass --confirm; this changes production (see docs/rust/GATEWAY-DEPLOY-RUNBOOK.md)"
[[ -f fly.toml && -f deploy/gateway/fly.transition.toml ]] || die "run from the repository root"
command -v fly >/dev/null || die "flyctl (fly) is not on PATH"
actual="$(shasum -a 256 fly.toml | cut -d' ' -f1)"
[[ "$actual" == "$EXPECTED_FLY_TOML_SHA256" ]] || die "fly.toml is not the reviewed file (sha256 $actual)"

echo "Step 1/3: app back into the public pool (v68 image, transition config)"
run fly deploy . --app "$APP" --config deploy/gateway/fly.transition.toml \
  --image "$V68_IMAGE" --process-groups app --strategy rolling

echo "Step 2/3: destroy the gateway machines (stateless)"
if ! run fly scale count gateway=0 --app "$APP"; then
  echo "Step 2 failed. Destroy each gateway machine by hand, then rerun this script:" >&2
  echo "  fly machines list --app $APP        # the PROCESS column shows 'gateway'" >&2
  echo "  fly machine destroy <id> --app $APP --force" >&2
  die "stopped before step 3, so the app stays reachable through both paths"
fi

echo "Step 3/3: app back to the root fly.toml (uvicorn on 0.0.0.0)"
run fly deploy . --app "$APP" --config fly.toml \
  --image "$V68_IMAGE" --process-groups app --strategy rolling

run fly status --app "$APP"
run curl --silent --show-error --fail --max-time 10 "https://$APP.fly.dev/api/health/live"
echo; echo "Rolled back to $V68_IMAGE with the root fly.toml; no gateway group remains."
