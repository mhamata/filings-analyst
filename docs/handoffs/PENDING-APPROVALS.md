# Pending approvals and open questions

Maintained by the autonomous build sessions ([protocol](../AUTONOMOUS-BUILD-SESSIONS.md)). Each entry states the exact request, what is already prepared, and what proceeds meanwhile. Nothing here has been done without approval.

## Open questions about calculation rules (conservative reading taken meanwhile)

### Q1. Earnings surprise: formula, data source and near-zero rule — Session 1, 2026-10-15

- **Finding.** The phase-1 plan asks the Rust core to match Python "surprise" outputs, including near-zero estimates. No surprise calculation exists anywhere in the code, there is no estimates/consensus data and no estimate table ([inventory finding 1](../rust/fa-core-inventory.md)). The only "estimate" in the code is an earnings-*date* estimate.
- **Conservative reading taken.** Surprise is **not ported** and not invented. Phase 1 is reported as complete except this item.
- **Needed from you.** (a) The formula (for example `(actual − estimate) / |estimate|`, and whether EPS, revenue or both); (b) the near-zero suppression rule (absolute or relative epsilon, and the behaviour at zero or when signs differ); (c) the estimates source, which is the phase-4 external dependency (approved estimates/consensus provider access, a paid-spend gate).

### Q2. Which "EV bridge" phase 1 means — Session 1, 2026-10-15

- **Finding.** The only enterprise-value arithmetic is the EV/EBITDA ratio `(market cap + total debt − cash and securities) / TTM EBITDA` in `api/services/company_metrics.py`. It excludes minority interest, preferred stock and leases. Separately, `analytics.bridge_facts` is a *change* bridge.
- **Conservative reading taken.** Both are ported at exact parity. The EV/EBITDA arithmetic is first extracted into a pure Python function so it can be golden-tested. No new EV components are added.
- **Needed from you.** Confirm, or say whether you want a standalone enterprise value with more components (a new calculation, not parity).

## Open questions about scope (drafts proceed meanwhile)

### Q3. Client journeys and the manual-baseline protocol — Session 1, 2026-10-15

[Client journeys v1](../baseline/CLIENT-JOURNEYS-v1.md) and [the manual-baseline protocol](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md) are written. Six of the seven journeys are drafts.
1. Do the six draft journeys (hedge-fund analyst to reviewer, advisor client brief, asset-manager committee preparation, research team, family office, corporate research/IR) describe your intended clients? Should "research team" follow an independent research firm (as drafted) or a hedge fund's in-house team?
2. Should "financially curious users" get their own journey? Not drafted.
3. Protocol settings, proposed as defaults until you say otherwise: a 240-minute time cap per task; performers find the filings themselves; product time includes waiting for generation, with the waits also logged separately; HPE's product run waits for its filings to be indexed rather than switching company.
4. Today's investigation export includes private notes, so an advisor must clean a client brief by hand. Should exports leave private notes out by default? (A product change; not made.)

## Gates (prepared work waiting for your yes)

### G1. Free disk space on this Mac — Session 1, 2026-10-15T03:00Z — **resolved**

- **Resolution.** You approved the deletions. The session ran `docker builder prune -af` (5.3 GB of build cache) and `docker image prune -af` (0.7 GB of images not used by any container; volumes untouched). Free space rose from 0.7 GB to 7.3 GB. `~/Library/Caches` was not touched. The two other projects' containers that OrbStack auto-started were stopped again (they were not running before the session).


- **Finding.** The data volume is full: 460 GB with about 0.7 GB free (it reached 287 MB during the tier-1 port). This session's own build output is now lean (Rust dev builds without debug info: `rust/target` 77 MB instead of 439 MB) and its scratch copies were deleted. OrbStack was stopped to protect the local Postgres volumes from a disk-full write, which also stopped the two other projects' containers it had auto-started.
- **What remains blocked.** The phase-1 shadow benchmark over the 501-company local corpus copy needs OrbStack and Postgres running (its VM disk grows on the host); the PyO3 extension and the gateway release build each need a few hundred MB. About 3 GB of headroom is enough.
- **Request (your choice; nothing was deleted).** For example: `docker builder prune` (Docker reports 3.8 GB of reclaimable build cache), removing unused Docker images (4.0 GB reclaimable), or clearing application caches (`~/Library/Caches` is 12 GB). Any of these is your data, so the session will not delete it without your yes.
- **Meanwhile.** Work that fits in the remaining space continues one build at a time.

### G2. Put the Rust gateway in front of production (phase 2, Option B) — Session 1, 2026-10-15

- **Prepared, not applied.** `deploy/gateway/` (image build with a Rust release stage, final and transition fly configs, static and smoke checks, a guarded one-command rollback) and [the runbook](../rust/GATEWAY-DEPLOY-RUNBOOK.md). The root `Dockerfile` and `fly.toml` are unchanged. Verified locally: 182 gateway tests (all 16 answer-stream invariants), the 138 API contract cases passing identically in process, direct and through the gateway with native sessions, Python accepting gateway-minted cookies, a `--locked` release build, and a rehearsal against the demo app (cookie continuity, IPv6 upstream, 503 envelope, clean drain). Not verified: anything on Fly, and every item the runbook marks "(external, verify)".
- **What you would see.** The same site at the same address. The app keeps its v68 code and volume; a new small machine in front of it mints and checks session cookies (your current cookie keeps working), logs what edge limits *would* block without blocking anything, and proxies everything else. The edge cache ships **off** (it would let a quote reach 150 s instead of 120 s).
- **Request.** Approve, as one change window that you run or watch:
  1. Building the gateway image on Fly's remote builder (no local Docker).
  2. Three production deploys in order (runbook section 3): (a) the app group on the v68 image, listening on IPv4 and IPv6; (b) one new `gateway` machine, shared-cpu-1x with 512 MB (a new monthly machine cost, about $3, external, verify); (c) moving the public service to the gateway.
  3. One `fly ssh console` on the app machine (issues an SSH credential) for the private-network probe.
  4. Running `deploy/gateway/rollback-to-v68.sh --confirm` without asking again if a rollback trigger in runbook section 5 fires. It destroys only the stateless gateway machines and restores release v68.
  5. Optional, a separate yes: one real streamed answer through the gateway. With `REQUIRE_USER_KEY=0` it costs one operator-funded question.
- **Decisions needed with it.** (a) `GATEWAY_SESSIONS=native` (proposed) or `passthrough` for the first release. (b) One gateway machine (proposed) or two. (c) Keep `kill_timeout` at 120 s (proposed) or raise it toward 190 s to cover the 185 s worst case of a stopping app machine. (d) When to promote `deploy/gateway/fly.toml` to the repository root; until then a bare `fly deploy` from the root would undo the topology **and ship this branch's undeployed Python**.
- **Before switching edge limits from log to enforce (later, separate yes).** `GATEWAY_TRUST_FLY_HEADERS=1` must stay set (or every visitor shares Fly's proxy address); the session-mint cap (120 per IP per hour) is exceeded by a contract run, office NATs and probably Fly's health checker, so read a week of log-mode data first; thresholds are per gateway machine; `SESSION_SECRET` must be identical in both groups.
- **Meanwhile.** Nothing changes in production. Gateway work continues locally.

## Human or external items

- **Timed manual baselines** (phase 0, goal items 13/14): need a person with a timer following [the protocol](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md). An agent must not supply these numbers.
- **Production cutover measurements** still "to be recorded" in [PRODUCTION.md](../PRODUCTION.md): idle RSS and start-to-healthy time need `fly ssh` (issues an SSH credential) or your own check. The three-turn HOOD smoke spends model budget.
- **Branch protection and required checks** on GitHub cannot be read from files; please confirm what is enforced on `main`.
