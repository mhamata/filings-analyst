# Launch readiness v1

Written 2026-10-15 from [PENDING-APPROVALS](../handoffs/PENDING-APPROVALS.md) (as of this date, G1–G11 and Q1–Q15), [the Session 4 handoff §3](../handoffs/SESSION-4-HANDOFF.md) and [the phase 10 plan](PHASE-10-PLAN.md). **Launch is not ready.** No line below has been changed by this preparation; statuses are as recorded in those documents on this date. "Launch" here means offering the product to paying clients: production carries the accepted scope, the evaluation gates (goal items 13–15) have results, and the open approvals that block client-facing behaviour are answered.

Status words: **open** (waiting for the user), **prepared** (work done locally, waiting for a yes), **resolved**, **planned** (not started).

## 1. Evaluation gates (phase 10)

| Item | Needed for launch | Status |
|---|---|---|
| Graded benchmark ≥90% correct and useful overall and per audience; all mandatory cases pass (item 13) | yes, before any quality claim | task set frozen (graded-tasks-v1); answer key E1 open; product run E2 open; graders E3 open |
| Real-client usability sessions without developer assistance (item 13) | yes | protocol written; E4 open |
| ≥50% median effort reduction without lower correctness; costs accounted (item 14) | yes, before any efficiency claim | sheet written; E5 open; no timings exist |
| Dated competitive evaluation (item 15) | only before a comparative claim; launch without any comparative claim is possible | protocol written; E6 open |
| Pricing (phase row) | yes | cost model written; E7 (user decision) open |

## 2. Gates G1–G11

| Gate | What | Blocks launch? | Status |
|---|---|---|---|
| G1 | Free disk space on the build Mac | no | resolved |
| G2 | Rust gateway in front of production | no (production runs without it); needed for edge limits at scale | prepared |
| G3 | Consensus-estimates and price provider access; licensing of delayed quotes to paying clients (unverified compliance question) | **yes for any paid display of quotes**; estimates windows show "not available" meanwhile | open |
| G4 | Retry failed ingestion, refresh stale facts | **yes for coverage claims**: 1,857 primary documents across 176 companies unindexed; 11 benchmark tasks blocked | prepared |
| G5 | Small paid answer run for the terminal AI dock (A8, A9) | yes for the dock's acceptance on real answers | prepared |
| G6 | Production shadow ingest cycle (Rust ingest retirement) | no | prepared |
| G7 | Desktop signing identities, updater key and feed | **yes for a desktop launch**; web launch unaffected | open |
| G8 | Migrations 017 and 018 in production plus `WORK_STORE_ENABLED` | **yes**: research accounts, notes, history and alerts are unavailable in production without it | prepared |
| G9 | Deploy the branch and run alerts in production (resolve `WATCHER_ENABLED` contradiction) | **yes for alerts**; production still runs v68 | prepared |
| G10 | External uptime probe | yes for an availability SLO claim | open |
| G11 | Verified identity for team members (phase 9) | yes for team or reviewer features sold as authenticated | open |

## 3. Open questions Q1–Q15

All open as of 2026-10-15; conservative readings are in force.

| Q | Topic | Affects launch because |
|---|---|---|
| Q1 | Earnings surprise formula and source | Surprise not shown until answered (and G3) |
| Q2 | EV bridge components | EV/EBITDA excludes minority interest, preferred and leases |
| Q3 | Client journeys and baseline protocol settings; exports include private notes | Usability sessions and baselines (E4, E5) need these answers; advisor client briefs need manual cleaning |
| Q4 | Utility and REIT revenue concepts | Benchmark tasks GT1-031, -032, -054 depend on it |
| Q5 | Derived bank "net revenue" | GT1-019, -061 depend on it |
| Q6 | Stale income axis | GT1-047; RF, FITB and XOM results |
| Q7 | Extension-only revenue (APA) | GT1-055 |
| Q8 | Exact-date period labels for 51 companies | Quarter-based analysis gaps |
| Q9 | Phase 5 ingest port readings | Rust ingest only |
| Q10 | 10-Q risk-factor comparison base | Risk-change outputs |
| Q11 | Wrong fiscal names withheld | GT1-027 (STX), FERG |
| Q12 | Which filings supply figures (8-K recasts) | Recast presentation (GT1-026, -036, -064) |
| Q13 | Derived Q4 after a restated year | GT1-035 (GPN must never read 1,347M) |
| Q14 | cl100k ranks licence in a distributed binary | Any binary embedding it |
| Q15 | Shared research after account deletion | Phase 9 deletion promise |

## 4. Human or external items (from PENDING-APPROVALS)

| Item | Status |
|---|---|
| Timed manual baselines | open (E5) |
| Production cutover measurements (idle RSS, start-to-healthy time; three-turn HOOD smoke spends model budget) | open |
| Two desktop sights (macOS notification banner, in-window offline banner) | open |
| Branch protection and required checks on `main` | open (cannot be read from files) |

## 5. Open defects and restrictions (Session 4 handoff §3)

| Area | Defect or restriction | Launch relevance |
|---|---|---|
| Desktop | Notification click does not navigate; Fetch Metadata fallback for macOS < 13.4 unobserved; Intel and universal builds untested; two sights need a person | desktop launch |
| Research account | Cross-device durability verified locally only (G8); restore lists at most 50 investigations; exports omit calendar preparations and answer report tables; first `/api/runtime` after start can report `unavailable`; text record ids; owner deletion needs only cookie and typed phrase (per spec) | web launch with accounts |
| Alerts | Guidance alerts flag Items 2.02/7.01 without comparing guidance; `figure_revised` not real-time; thesis rule uses private grader functions with a hand-typed checklist id; QM count covers browser rules only; `ALRT` reachable by command only; not wired into the watcher or `fly.toml` (G9); availability unmeasured (G10); public status timing could hint at user activity with very few users | alerts launch; the last is a confidentiality concern to resolve before public status is shown with few users |
| Operations | Unexplained clean shutdown of local containers on 2026-10-15 (local only); quiet-machine rerun of the Rust speed benchmark pending | not production |
| Carried from Sessions 1–2 | Q13 derived-Q4 withholding; latent 8-K same-year-end gap; CVS H1 2018 recast; TKO and BKNG items; ingest defects I1–I3; do not set `FA_CORE=rust` or `FA_INGEST=rust` in production without a decision; edge-cache freshness, shutdown ordering, drift between deploy docs and `fly.toml` | correctness defects stay open with their acceptance restrictions |

## 6. Minimum path to a first paid launch (proposal for the user)

1. Answer Q3, Q4, Q5, Q12, Q13 (they decide benchmark expectations).
2. G4, then G8 and G9 in one change window (with G2/G6 ordering per their notes).
3. E1 → E2 → E3: graded benchmark result.
4. E5 and E4: effort and usability evidence.
5. G3 decision on quotes licensing (or remove delayed quotes from the paid product).
6. E7 pricing; G10 probe.
7. Launch claims limited to what 3–6 measured. E6 only if a comparative claim is wanted.
