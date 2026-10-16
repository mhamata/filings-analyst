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

### Q4. Industry revenue concepts on the `revenue` line (utilities, REITs) — Session 2, 2026-10-15

- **Finding.** DTE and XEL (utilities) file total revenue only as `RegulatedAndUnregulatedOperatingRevenue`; VMRK (REIT) only as `OperatingLeaseLeaseIncome`. Neither concept is in the revenue catalog, so their income statements are empty ([diagnosis](../coverage/NO-FACT-COMPANIES-2026-10-15.md)). Appending them blindly would put lease sub-components into a bank's revenue (FITB: −368M) and mix concepts across AWK's quarters.
- **Reading taken.** The utility concept is treated as total operating revenue and used **only** for a company with no standard revenue concept anywhere in its window, one concept for all periods (planned slice S4.2). Lease income is **not** treated as revenue.
- **Needed from you.** Confirm the utility rule, and say whether a REIT's lease income may stand for revenue (and under what guard).

### Q5. Derived "net revenue" for banks — Session 2, 2026-10-15

- **Finding.** SYF and TFC (and RF since 2022, FITB since Q4 2024) file no total-revenue concept, only net interest income and noninterest income. The efficiency ratio already calls their sum "net revenues".
- **Reading taken.** No derived revenue is shown. These banks get balance-sheet and cash-flow analysis (slice S4.1) and a note saying why income-based figures are absent.
- **Needed from you.** May the product show NII + noninterest income as a derived `[D#]` "net revenue" line (with both inputs cited), and if so on the revenue line or on a separate bank line?

### Q6. Stale income axis — Session 2, 2026-10-15

- **Finding.** When the income statement's latest period is older than the balance sheet's (FITB ends 2024-09-30, RF 2021-12-31), analysis stops at the income axis and later quarters are silently missing.
- **Reading taken.** Numbers are unchanged; a coverage note now names both end dates (slice S4.1). The axis falls back to another statement only when the income table has **no** usable periods.
- **Needed from you.** Should balance-sheet and cash-flow figures be derived for periods after a stale income axis? (This changes XOM, RF and FITB results.)

### Q7. Revenue that exists only in an issuer extension (APA, likely XOM) — Session 2, 2026-10-15

- **Reading taken.** Not derived and not invented; recorded as unavailable. APA gets balance-sheet and cash-flow analysis only.
- **Needed from you.** Is a derived total (for example `OperatingIncomeLoss + CostsAndExpenses`) acceptable, or must the product say revenue is unavailable? Reading issuer extension concepts from filing XBRL is possible later (companyfacts omits extensions).

### Q8. Exact-date period labels for 51 companies — Session 2, 2026-10-15

- **Finding.** 51 companies have some periods labelled `Quarter ended YYYY-MM-DD` because their fiscal identity was withheld (ambiguous, invalid or repeated names; [FISCAL-IDENTITY decision](../FISCAL-IDENTITY-2026-09-07.md)). Those periods drop out of quarter-based analysis.
- **Reading taken.** Rules unchanged. The phase-4 period inventory classifies each withheld identity by rule.
- **Needed from you.** Should an unambiguous SEC `fy/fp` on a clean own-period filing be trusted when another end repeats the name?

## Open questions about scope (drafts proceed meanwhile)

### Q9. Phase 5 ingest port: four scope readings — Session 2, 2026-10-15

From the [ingest inventory](../rust/INGEST-INVENTORY.md) §8. Readings taken (say if you want otherwise):
1. **Re-ingest policy:** the Rust ingest must equal *current* Python output. Existing documents and chunks are left untouched; only new filings would ever use a Rust path, and a drift report is published (current Python reproduces stored chunks for 4 of 10 sampled filings).
2. **"10-Q/10-K diff":** first an exact port of today's 10-K Item 1A heading diff, then the same algorithm extended to 10-K MD&A and 10-Q risk-factor parts, in Python and Rust together.
3. **Search:** a tantivy index is accepted on recall@10 and MRR against captured Postgres result lists (100+ queries) with identical filters, not on score parity. Dense search and `chunks` stay in Postgres.
4. **HTML parser:** html5ever is measured first and accepted only if exact or if every difference is listed. Local cache index: SQLite.

### Q3. Client journeys and the manual-baseline protocol — Session 1, 2026-10-15

[Client journeys v1](../baseline/CLIENT-JOURNEYS-v1.md) and [the manual-baseline protocol](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md) are written. Six of the seven journeys are drafts.
1. Do the six draft journeys (hedge-fund analyst to reviewer, advisor client brief, asset-manager committee preparation, research team, family office, corporate research/IR) describe your intended clients? Should "research team" follow an independent research firm (as drafted) or a hedge fund's in-house team?
2. Should "financially curious users" get their own journey? Not drafted.
3. Protocol settings, proposed as defaults until you say otherwise: a 240-minute time cap per task; performers find the filings themselves; product time includes waiting for generation, with the waits also logged separately; HPE's product run waits for its filings to be indexed rather than switching company.
4. Today's investigation export includes private notes, so an advisor must clean a client brief by hand. Should exports leave private notes out by default? (A product change; not made.)

### Q10. What a 10-Q risk-factor comparison is measured against — Session 2, 2026-10-15

- **Reading taken (S5.3, [report](../rust/S5.3-REPORT.md)).** The base is the most recent earlier 10-Q or 10-K whose risk-factor section has headings, looking back up to four reports ("what changed since the last filing I read"). About half of 10-Q risk sections only refer back to the 10-K. In 423 of 1,814 comparisons an updates-only 10-Q is compared with a full base, so most rows come out as "removed"; the web labels these "not repeated in this 10-Q".
- **Alternative.** Always compare with the latest 10-K. That gives cumulative change since the annual report and fewer "removed" rows.
- **Needed from you.** Keep the reading, switch to the alternative, or offer both.

### Q11. Wrong fiscal names: withhold by majority sequence — Session 2, 2026-10-15

- **Reading taken (S4.7, [report](../coverage/S4.7-REPORT.md)).** A filing's own `fy`/`fp` can be wrong (STX's 10-K for the year ended 2025-06-27 says fiscal 2027). A proven name that disagrees with the sequence a strict majority of the issuer's other names follow is withheld, and the period shows its exact date. With no majority, all of that issuer's names are withheld. Corpus effect: 30 names in 19 companies withheld, none renamed. Ferguson's genuine calendar change loses its new-calendar Q2 2026 name.
- **Needed from you.** Confirm, or say whether a documented calendar change should be accepted from an 8-K or 10-K transition report.

### Q12. Which filings may supply financial figures — Session 2, 2026-10-15

- **Finding (S4.8, [report](../coverage/S4.8-REPORT.md)).** 1,003 statement cells in 151 companies came from DEF 14A pay-versus-performance tags, some in unscaled millions (PG&E FY2025 net income shown as $2,593). Another 1,485 cells came from 8-Ks, mostly identical to the periodic reports. Some 8-Ks are the issuer's own recasts (GPN, KMB, D, GE, CVS), but one is an acquired company's statements filed under the buyer's CIK (Amcor showing Berry Global's fiscal years as its own).
- **Reading taken.**
  - Figures come from periodic reports: 10-K, 10-Q, 10-KT, 10-QT, 20-F, 40-F and their amendments.
  - Proxies and registration forms are excluded.
  - An 8-K row is admitted only when it restates a period the issuer's own periodic reports cover (slice S4.9).
  - A derived fourth quarter is withheld when the year was restated after its quarters were filed. Example: GPN's Q4 2024 would otherwise be the recast year minus as-filed quarters.
- **Needed from you.** Confirm, or say if recast 8-K figures should be shown differently (for example side by side with the as-filed figures).
- **Outcome (S4.9, Session 2B, [report](../coverage/S4.9-REPORT.md)).**
  - 335 admitted 8-K filings (201,791 rows) in 168 companies were audited; 18 were flagged, and all are the issuer's own recasts.
  - A latent gap remains. Another entity's statements tagged in the buyer's 8-K with the **same** fiscal year end would be admitted. There is no instance today. The proposed guard (exclude a filing whose Assets and Liabilities both disagree with the periodic values on a covered date) is not implemented.

### Q13. A derived fourth quarter after a restated year — Session 2B, 2026-10-15

- **Finding (S4.9, [report](../coverage/S4.9-REPORT.md)).**
  - The rule withholds Q4 whenever the year was filed after any of its quarters and differs from its first-filed amount.
  - That withholds 583 cells in 143 companies and removes 357 TTMs. 124 of those cells are restatements under 0.1% (rounding across filings), and 72 are under 1%.
  - It also withholds when the quarters were recast too. GPN's Q1 2024 comes from the 8-K recast and its Q2 and Q3 from post-sale 10-Q comparatives, so the true 1,933M is withheld.
- **Reading taken.** Withhold, with a note naming the restated year, its original amount and the quarters' filings. No such Q4 is shown or used in a calculation. GPN Q4 2024 never reads 1,347M.
- **Options.**
  - (a) Treat a quarter as sharing the year's restatement when the quarter itself was restated after the year's original filing. This would recover GPN's 1,933M.
  - (b) Ignore restatements below a materiality threshold, for example 0.1%.
  - Both change a calculation, so the chosen one is recorded in DECISIONS-v1.2 before it is built.
- **Needed from you.** Keep withholding, or choose (a), (b) or both, and the threshold for (b).

### Q14. Shipping the cl100k ranks file inside a distributed binary — Session 3, 2026-10-15

- **Finding.** `rust/fa-ingest/data/cl100k_base.bpe.gz` has no licence statement of its own. `NOTICE-cl100k_base.txt` reads it as covered by tiktoken's MIT licence and asks for confirmation before shipping.
- **Reading taken.** The phase 6 desktop app does not link `fa-ingest`. A CI check enforces that, so this does not block the desktop build. Any later desktop or browser build that embeds the ranks waits for your answer.
- **Needed from you.** Confirm the MIT reading, or choose to download the ranks at first run instead of embedding them.

### Q15. What happens to research a member shared when they delete their account — Session 4, 2026-10-15

- **Finding.** Phase 9 shares an exact saved version by copying it into a team space, so reviewers can rely on the bytes they approved. Account deletion today promises to remove "all my saved research". The two conflict for items already shared.
- **Reading taken** ([phase 9 spec D9.6](../collaboration/PHASE-9-SPEC.md)). Shared copies are the team's: they stay in the space, attributed to "Deleted member" and a short id. The member's display name and account link are removed. A space the member was the only member of is deleted with the account. The deletion dialog lists both cases before the user confirms, and PRIVACY.md says so.
- **Needed from you.** Confirm, or choose that account deletion also removes every item the member shared (reviewers then lose those versions and their approvals).

## Gates (prepared work waiting for your yes)

### G1. Free disk space on this Mac — Session 1, 2026-10-15T03:00Z — **resolved**

- **Resolution.** You approved the deletions. The session ran `docker builder prune -af` (5.3 GB of build cache) and `docker image prune -af` (0.7 GB of images not used by any container; volumes untouched). Free space rose from 0.7 GB to 7.3 GB. `~/Library/Caches` was not touched. The two other projects' containers that OrbStack auto-started were stopped again (they were not running before the session).


- **Finding.** The data volume is full: 460 GB with about 0.7 GB free (it reached 287 MB during the tier-1 port). This session's own build output is now lean (Rust dev builds without debug info: `rust/target` 77 MB instead of 439 MB) and its scratch copies were deleted. OrbStack was stopped to protect the local Postgres volumes from a disk-full write, which also stopped the two other projects' containers it had auto-started.
- **What remains blocked.** The phase-1 shadow benchmark over the 501-company local corpus copy needs OrbStack and Postgres running (its VM disk grows on the host); the PyO3 extension and the gateway release build each need a few hundred MB. About 3 GB of headroom is enough.
- **Request (your choice; nothing was deleted).** For example: `docker builder prune` (Docker reports 3.8 GB of reclaimable build cache), removing unused Docker images (4.0 GB reclaimable), or clearing application caches (`~/Library/Caches` is 12 GB). Any of these is your data, so the session will not delete it without your yes.
- **Meanwhile.** Work that fits in the remaining space continues one build at a time.

### G2. Put the Rust gateway in front of production (phase 2, Option B) — Session 1, 2026-10-15

- **Prepared, not applied.** `deploy/gateway/` (image build with a Rust release stage, final and transition fly configs, static and smoke checks, a guarded one-command rollback) and [the runbook](../rust/GATEWAY-DEPLOY-RUNBOOK.md). The root `Dockerfile` and `fly.toml` are unchanged. Verified locally: 182 gateway tests (all 16 answer-stream invariants), the 138 API contract cases passing identically in process, direct and through the gateway with native sessions, Python accepting gateway-minted cookies, a `--locked` release build, and a rehearsal against the demo app (cookie continuity, IPv6 upstream, 503 envelope, clean drain). Not verified: anything on Fly, and every item the runbook marks "(external, verify)".
- **Changed since the rehearsal (Session 2B, 2026-10-15).**
  - The root Dockerfile, and with it the gateway's embedded copy, now builds `fa_ingest_native` in an `ingest-native` stage (4e947d8, resynced in the following commit).
  - The module is inactive unless `FA_INGEST` or `FA_DIFF` is set, and it adds 2.6 MB compressed.
  - `check_gateway_deploy.py` passes. CI's `image` job builds the amd64 image; the rehearsal above predates it.
  - Do not combine G2 and G6 in one release (G6 prerequisite 3).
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

### G3. Consensus-estimates and price provider access (phase 4 exit item C5) — Session 2, 2026-10-15

- **Why.** Consensus, revisions, earnings surprise, NTM multiples, the frozen pre-announcement snapshot and implied move have no source in the corpus. Without them the terminal's EE window and parts of ERN, EVT, DES, QM and CAL show "not available" (phase 3 spec A13). Phase 4 cannot close without approved access.
- **Prepared.** [Provider options](../coverage/PROVIDER-OPTIONS-2026-10-15.md): 12 candidates, published prices where they exist (seen 2026-10-15), and three tiers. Its §5 lists decisions D1–D5 and an 8-point contract checklist. This is research, not a recommendation to sign; re-check every price on the vendor page.
- **Exact request.** D1 first, at no spend: a named person (you) requests written quotes and draft terms from Zacks, Intrinio (Enterprise with Zacks EPS), Massive (Business plus Benzinga) and FMP (display agreement). Contacting vendors is outside the standing authorization, so nothing has been sent. Then choose D2 (prices only, Intrinio Startup, from $333/month for six months) and D3 or D4 (estimates) once quotes arrive.
- **Related compliance check (needs counsel or you).** Today's delayed quotes come from the unofficial Yahoo (`yfinance`) source. Whether they may be shown to paying clients was not researched and is unverified. A licensed price feed (D2) removes the question.
- **Meanwhile.** Windows that depend on these feeds render an explicit "not available" state; nothing is estimated or substituted.

### G4. Retry the rate-limited ingestion failures and refresh stale XBRL facts (phase 4, goal item 3) — Session 2, 2026-10-15

- **Why.** The [coverage matrix](../coverage/COVERAGE-MATRIX-2026-10-15.md) ([report](../coverage/S4.3-REPORT.md)) finds 1,857 primary 10-K/10-Q documents across 176 companies never indexed: 1,789 failed on `RateLimitError` and 64 on `APIConnectionError`. HD, HPE, JNJ, JPM, LOW and XOM have none indexed in the window. It also finds 2,832 missing 8-K Item 2.02 release cells across 282 companies (1,293 `RateLimitError`; 1,470 have no EX-99 exhibit, which is not retryable). For 65 companies the stored XBRL facts predate their latest 10-Q.
- **Exact request.** In production:
  - Re-run ingestion for the 1,789 + 64 primary documents and the 1,293 releases that failed transiently, with a lower request rate.
  - Refresh companyfacts for the 65 stale companies.
- **Spend.** Embeddings use `text-embedding-3-small` at $0.02 per million input tokens (configured). Rough estimate: about 150M tokens, about **$3** (assuming ~200 chunks of ~400 tokens per primary document and ~20 per release). Re-check with a dry-run token count before running.
- **Storage.** This also writes roughly 400k–600k new `chunks` rows to the production Supabase database (now ~1.83M), which is on the Micro plan. Check plan storage headroom first, because an upgrade would be new paid spend.
- **Prepared meanwhile.** Nothing runs without approval. The failure lists are in the matrix JSON. SEC fetches are free and the cache already holds every failed body, so a re-run mostly costs embeddings and writes.

### G5. A small paid answer run to accept the terminal AI dock on real answers (phase 3, A8 and A9) — Session 2, 2026-10-15

- **Why.** The dock's coverage block and citation-to-passage highlighting are verified on the demo answer stream and with fixtures ([acceptance](../terminal/S3.5-ACCEPTANCE.md)). Real answers need a paid model, so A8 and A9 are "partial" until a real answer is checked.
- **Exact request.** Run 5 questions through the local API on the local corpus with the configured OpenAI key, using the existing per-question cost settings. Two are company questions, one is filing-scoped, one should be refused and one narrative. Then check that the coverage block and the cited passage match `evidence_span.text`.
- **Spend.** Uses the configured `GEN_*`/`FAST_*` model prices. Expect well under $1 in total; the run stops after 5 questions. Nothing touches production.
- **Meanwhile.** Phase 3 is reported as "complete except gate G5" for A8/A9 on real answers.

### G6. Production shadow ingest cycle for R10 (Rust ingest retirement) — S5.10, 2026-10-15

**Request.** After this branch is deployed (see prerequisites), set `FA_INGEST=shadow` and `FA_DIFF=shadow` on the
`filings-analyst` app, for both the `app` and `watcher` process groups. Leave `FA_INGEST_STAGES` unset, so all seven
stages run in shadow: facts flatten, submissions → filings, press-release pick, HTML → text, section split, fiscal
label and chunking.

Keep shadow on for at least one full watcher ingest cycle, `fa.watcher --poll` every 900 s. Keep it on until the
totals below are reached. Python's results are the only ones used and written. Rust runs on the same inputs and its
output is discarded.

**Commands.**
1. `fly secrets set FA_INGEST=shadow FA_DIFF=shadow --app filings-analyst`. Machines restart.
2. `fly logs --app filings-analyst > g6-shadow-$(date -u +%Y%m%dT%H%MZ).log`. Stream for the whole window: Fly's
   log retention is short.

**Read afterwards.**
- `grep -c 'fa_ingest_shadow_mismatch' g6-*.log`: expect 0.
- `grep 'fa_ingest_shadow_mismatch' g6-*.log | sed 's/.*fa_ingest_shadow_mismatch //' | jq -c '{stage, source, first_difference: .first_difference.path, accepted_class_candidate, p1_markers}'`:
  one line per difference.
- `grep 'fa_ingest_rust_failure' g6-*.log | sed 's/.*fa_ingest_rust_failure //' | jq -c '{stage, error, message, source}'`.
- `grep 'fa_ingest_shadow_summary' g6-*.log | sed 's/.*fa_ingest_shadow_summary //' | jq -s '[.[].stages] | map(to_entries[]) | group_by(.key) | map({stage: .[0].key, calls: (map(.value.calls // 0) | max), compared: (map(.value.compared // 0) | max), matched: (map(.value.matched // 0) | max), mismatches: (map(.value.mismatches // 0) | max), rust_failures: (map(.value.rust_failures // 0) | max), skipped: (map(.value.skipped // 0) | max)})'`.
  Counters are cumulative per process, so the maximum per machine is the total. Sum the `app` and `watcher`
  machines.
- `grep -E 'fa_ingest_native is not importable|FA_INGEST=.* is not one of' g6-*.log`: expect nothing. Otherwise
  the image lacks the module and the cycle silently ran Python.
- `grep -c 'fa_diff_shadow_mismatch' g6-*.log`: expect 0. Otherwise
  `grep 'fa_diff_shadow_mismatch' g6-*.log | sed 's/.*fa_diff_shadow_mismatch //' | jq -c '{ticker, form, item, accessions, python_sha256, rust_sha256}'`:
  one line per differing comparison (bb6fbd4 puts the record in the message as JSON).
- `grep 'fa_diff_rust_failure' g6-*.log | sed 's/.*fa_diff_rust_failure //' | jq -c '{ticker, form, item, accessions, mode, error, message}'`:
  expect nothing.

**Per-stage success criteria for switching that stage.** Applied one stage at a time (`FA_INGEST=rust`
plus `FA_INGEST_STAGES=<stage>`):
1. `mismatches = 0`, with one exception. For `fiscal_label`, a mismatch tagged
   `accepted_class_candidate = P1-html.parser-3.12-vs-3.14` with non-empty `p1_markers` is the accepted S5.6 class.
   List each such filing and review it before the switch. Any untagged label mismatch blocks.
2. `rust_failures = 0`. An `Unsupported` failure is listed and accepted individually, or it blocks.
3. `skipped = 0` in production. Skips only occur with fakes or replaced functions.
4. Minimum coverage in the window:
   - `facts_flatten` ≥ 3 companies;
   - `submissions_filings` ≥ 3;
   - `press_release_pick` ≥ 3 earnings 8-Ks;
   - `html_to_text`, `split_sections`, `fiscal_label` and `chunking` ≥ 20 documents, including at least one 10-K,
     one 10-Q and one 8-K exhibit 99.

   If one cycle brings fewer new filings, keep shadow on through more cycles. R10 asks for at least one cycle, not
   an empty one.

**Rollback.** `fly secrets unset FA_INGEST FA_DIFF --app filings-analyst`. Machines restart in python mode, the
default, whose code path is byte-identical to before. Shadow never writes Rust output, so there is no data to undo.

**Cost.** No new spend is expected. Shadow makes no extra EDGAR requests, because Rust reuses the bytes Python
fetched. It makes no embedding or OpenAI calls and writes nothing. The local measurement on tier M (2,001 stage calls,
Python 3.12.10, one core) gave:
- CPU: +26 s over 131 s, about +20 % of ingest-stage CPU. Embedding calls dominate an ingest's wall time.
- Memory: +124 MB of peak RSS (396 → 520 MB).

The `watcher` VM has 1 GB, so check its RSS in the first cycle. If it is tight, start with
`FA_INGEST_STAGES=html_to_text,split_sections,fiscal_label,chunking,press_release_pick,submissions_filings` and add
`facts_flatten` later. Image and build, measured locally on 2026-10-15 (linux/arm64, OrbStack, 10-core Mac):
the image grows by 2.6 MB compressed (146.4 → 149.0 MB) and 7 MB on disk (683 → 690 MB): a 1.3 MB wheel layer and
a 3.7 MB installed-module layer. The new stage's steps take about 29 s (rust image pull 7.8 s, apt gcc 7.7 s,
maturin 2.0 s, cargo compile 9.3 s) and run in parallel with the web and requirements stages under BuildKit. The
linux/amd64 build (CI, Fly) was not timed; CI's `image` job is the first measurement.

**Prerequisites.**
1. **Deploy of this branch.** Production runs release v68 (image `filings-analyst:community-pass-20260911-465fa7b`).
   Enabling shadow means deploying `build/session-2`. That deploy ships every undeployed Python change since v68,
   including the S4.x figure changes, so G6 depends on that deploy being reviewed and approved on its own.
   Recommended order: deploy with `FA_INGEST` and `FA_DIFF` unset (python mode) and verify the release. Then set the
   two variables as a separate step.
2. **The image must contain `fa_ingest_native`.** Done in 4e947d8: the root `Dockerfile` builds the wheel in an
   `ingest-native` stage, installs it in the runtime, and fails the build if `fa.ingest_backend` cannot load it.
   `fa_core_native` stays out (FA_CORE runs Python). Verified locally with CI's `image` smoke (S5.10b below).
3. **G2 (the Rust gateway in front of production) is related.** Both change the production image. Do not combine
   them in one release. If G2 goes first, G6 rides on the next image.

### G7. Desktop signing identities, the production updater key and the update feed (phase 6) — Session 3, 2026-10-15

- **Why.** Row 6 asks for a *signed*, auto-updating desktop build. Signing needs accounts and credentials that only you can create.
- **Exact request.** Four things:
  1. An Apple Developer ID Application certificate, plus notarization credentials (an App Store Connect API key, or an Apple ID app-specific password), for `com.filingsanalyst.desktop`.
  2. A Windows Authenticode code-signing certificate. EV or OV, or Azure Trusted Signing.
  3. A production Tauri updater key pair, generated by you with `npx tauri signer generate`. Keep the private key in a CI secret; only the public key goes into the release config.
  4. A public HTTPS location for `latest.json` and the update bundles, for example GitHub Releases on a public repository or a static bucket.
- **Prepared.**
  - Unsigned builds, the release config template `desktop/release/updater.example.json`, and the Windows CI job.
  - Install and update tests with an ephemeral test key that is never committed. See [the phase 6 spec](../desktop/PHASE-6-SPEC.md).
- **Meanwhile.** Phase 6 can be at best "complete except gate G7". Unsigned macOS builds show a Gatekeeper warning on other machines.

### G8. Apply migrations 017 (research account) and 018 (alerts) to Supabase production (phases 7 and 8) — Session 3, 2026-10-15

- **Why.** Server-side notes, history, watchlists and alert rules need two new sets of additive tables. They are tested on a disposable Postgres locally and in CI.
- **Exact request.** Run `python scripts/migrate.py` against the production database. That applies `sql/017_user_work.sql` and `sql/018_alerts.sql`; both are additive and create new tables only. Then set `WORK_STORE_ENABLED=1` on the app. Until then the live app shows the research-account features as unavailable.
- **Rollback.** Unset `WORK_STORE_ENABLED`. The tables can stay, empty and unused.
- **Meanwhile.** Phases 7 and 8 are verified locally (disposable Postgres and the read-only corpus).
- **Extended by Session 4.** The same request now includes `sql/work/019_alert_audit_immutable.sql`, `sql/work/020_spaces.sql` and `sql/work/021_space_creations.sql` (phase 9 team spaces; additive: new tables, two nullable columns, one unique index replaced on `alert_events`). All work migrations are applied with `python scripts/migrate.py --work`.

### G9. Deploy this branch and run alert discovery and evaluation in production (phase 8) — Session 3, 2026-10-15

- **Why.** Alerts must be evaluated while the app is closed, which needs a server process.
- **Two problems to resolve first.**
  - The `watcher` process group has `WATCHER_ENABLED="0"` in `fly.toml`, but `docs/PRODUCTION.md` says `WATCHER_ENABLED=1`.
  - Production still runs release v68.
- **Exact request.** After G8, deploy `build/session-3` (it carries every undeployed change since v68: see G2 and G6 for the ordering advice). Then enable `ALERTS_ENABLED=1` with discovery and evaluation running as described in [the phase 8 spec](../monitoring/PHASE-8-SPEC.md), D8.2–D8.3. The exact process command is in [the phase 8 server report](../monitoring/S8-SERVER-REPORT.md).
- **Cost.** One SEC current-feed request per minute, plus one submissions request per watched company every 15 minutes. These are within SEC fair access. Discovery triggers no ingestion and no model calls.
- **Meanwhile.** Delivery is measured locally against live SEC data (M4).

### G10. An external uptime probe for the availability SLO (phase 8) — Session 3, 2026-10-15

- **Why.** API availability can only be measured honestly from outside the service. [SLO.md](../monitoring/SLO.md) marks it unmeasured until a probe exists.
- **Exact request.** Choose and create an uptime-check service, for example a free tier of an uptime monitor or a scheduled GitHub Action against `/api/health/live`. Creating an account, or scheduling against production, needs your yes.

### G11. Verified identity for team members (phase 9) — Session 4, 2026-10-15

- **Why.** Goal item 9 asks for named contributors and authenticated reviewer approval. A research account is an anonymous recovery-key holder, so phase 9 display names are typed by members and labelled "not verified".
- **Exact request.** Choose an identity method for members, for example email sign-in links (needs an email provider and sends messages to people) or single sign-on with a provider such as Google Workspace or Microsoft Entra (needs an OAuth client registration). Creating the provider account, credentials or client registration needs your yes.
- **Prepared.** Spaces, roles, exact-version sharing, review trails and revocation work with research accounts. Every name is shown with the member's short id. A verified identity would attach to the membership without changing the trail.
- **Meanwhile.** Phase 9 can be at best "complete except gates G8 and G11". Inviting real people is also a contact gate: invitations are codes an admin hands over themselves.

### G12–G18. Phase 10 evaluation needs people, spend and accounts — Session 4, 2026-10-15

Phase 10 is prepared but not accepted ([plan](../evaluation/PHASE-10-PLAN.md), [preparation report](../evaluation/S10-PREP-REPORT.md)). The frozen graded task set v1 has 108 tasks on 48 corpus issuers: 34 individual, 42 institutional and 32 advisor. Each item below is a separate yes. The full requests are in the plan, §4 (E1–E7).

- **G12. An independent answer key** (E1, goal item 13). One finance-literate verifier who is not the developer or a grader fills the expected answers for the 82 answerable tasks and confirms the 11 unanswerable and 4 unadjudicated ones. A second verifier is wanted for the 61 mandatory-correctness tasks. The key is frozen with a SHA-256 before any grading. Gate: engaging a person. No model spend.
- **G13. A paid product run of the task set** (E2). 108 tasks, roughly 113–229 questions, through the local API on the local corpus. The estimate is **$10–$46**, from small measured samples, with a proposed cap of $60. Gate: new paid spend.
- **G14. Independent graders** (E3, goal items 13 and 15). At least two blind graders per task, at least one per audience group with that audience's background, plus an adjudicator. Fees are to be quoted. Gate: engaging people.
- **G15. Real-client usability sessions** (E4). Proposed: 2 participants for each of the seven profiles (14 sessions of 60–90 minutes), and more if material obstacles appear. Incentives are your call; model spend is under $5 per session. Gates: contacting people, G8 for server-side accounts, and paid spend.
- **G16. Timed manual baselines with matched product runs** (E5, goal item 14). Performers and a timekeeper follow the [manual-baseline protocol](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md) and the [effort-and-cost sheet](../evaluation/EFFORT-AND-COST-SHEET.md). First the Gold.com and HPE pair (HPE waits for G4), then 10 pairs per audience group chosen before timing. Gates: people, and the Q3 answers. An agent must not supply these numbers.
- **G17. Competitive evaluation access** (E6, goal item 15). A dated AlphaSense tier (trial or paid), and other alternatives if you choose; a trained operator; confirmation that each product's terms permit evaluation and reporting. Gates: spend, accounts and contacting vendors.
- **G18. A pricing decision** (E7). You choose the list prices and tiers. No new price claim has been made; the only dated proposal is the 2026-09-03 assessment ([cost model §5](../evaluation/COST-MODEL.md)).
- **G4 (existing) also unblocks 11 graded tasks** whose sources failed ingestion: LULU, JPM ×3, HPE, FITB, NEE, FERG, HD/LOW, GE and JNJ. Until the retry, they are reported as excluded by coverage.

### G19–G25. Markets data licences and keys — Sessions M1 and M2, 2026-10-16

Raised by the Markets chain ([plan](../MARKETS-BUILD-PLAN.md), §7 licence register). Each item is a separate yes. Work continues on the licence-clean sources meanwhile.

- **G19. FRED written consent (optional).**
  - **Why.** FRED's full terms (fred.stlouisfed.org/legal, Prohibitions j and p; API prohibition l) bar "any commercial use without the prior written consent of the Bank" and bar storing or caching FRED content.
  - **Prepared.** ECST is built on the primary publishers instead (NY Fed, Federal Reserve Board, BLS), so it does not need FRED. Your FRED key stays unused in the git-ignored `.env`.
  - **Exact request.** Only if you want FRED's breadth: write to the St. Louis Fed for consent to display FRED API data to paying subscribers with short-lived caching. Contacting them is your call.
- **G20. FINRA licence for short interest and Reg SHO daily volume (SI window, M2).**
  - **Why.** The FINRA API terms (3.3(a), 3.6) allow publishing to third parties only where dataset-specific terms authorise it. The finra.org terms limit site content to non-commercial use.
  - **Meanwhile.** M2 re-reads the dataset-specific terms. If they do not authorise display, SI is skipped, OWN is unchanged, and this gate stays open.
  - **Exact request.** Ask FINRA Data licensing whether a commercial research app may show these datasets to subscribers, and at what cost. Contacting them, and any fee, is your call.
  - **M2 reading (2026-10-16): still open; SI skipped; OWN unchanged.** FINRA's "Specific Terms for Equity Data" (last updated 2022-12-20) cover the `otcMarket` group, which holds both datasets. They allow redistribution to end users with FINRA named as owner and source (§2.3), but limit use to "Developer's non-commercial personal or professional use" (§2.2), forbid charging end users "any fee" for the data and allow bundling only with "no additional or incremental fee" (§2.3(b)), and require FINRA Query API credentials (an account step). Ask FINRA whether a paid research product that does not price the data separately qualifies.
- **G21. BLS registration key (optional, account).**
  - **Why.** ECST reads BLS without a key, which carries a small daily query quota. The cache keeps reads to a few per day per server process.
  - **Exact request.** Register a free BLS API v2 key (bls.gov/developers) and add `BLS_API_KEY` to the local `.env` and the production secrets (with G24). Creating the account is your step.
- **G22. IMF permission (WMAC, M3).**
  - **Why.** The IMF terms say commercial reuse of IMF data needs permission from copyright@imf.org, and automated bulk download needs it too.
  - **Meanwhile.** WMAC uses the World Bank, and OECD once its terms are confirmed.
  - **Exact request.** Email the IMF if you want IMF series. Contacting them is your call.
- **G23. Ken French Data Library permission (FACT, M3).**
  - **Why.** The library page carries only a copyright line ("Copyright Eugene F. Fama and Kenneth R. French") and no terms. The returns derive from CRSP, a licensed database.
  - **Meanwhile.** M3 builds FACT behind a switch that is off by default.
  - **Exact request.** Ask Professor French (Tuck, Dartmouth) whether the factor returns may be shown in a paid product. Contacting him is your call.
- **G24. Production secrets for the markets keys.**
  - **Why.** NRG (M2) needs `EIA_API_KEY` in production, and ECST would use `BLS_API_KEY` if G21 is granted. Setting Fly secrets is a production change.
  - **Exact request.** When you deploy this work: `fly secrets set EIA_API_KEY=… [BLS_API_KEY=…]` on the app.
  - **Prepared.** Both keys are read from the environment; without them the windows show their one-line unavailable state.
- **G25. EIA spot prices: WTI, Brent and Henry Hub (NRG, raised by M2 on 2026-10-16).**
  - **Why.** EIA's spot-price tables name their source as "Refinitiv, an LSEG business" (petroleum spot table notes; Henry Hub: "Spot Price: Refinitiv, an LSEG business"). EIA's reuse page puts information "contributed or licensed by private individuals, companies, or organizations" under "Protected materials", which need the owner's written permission beyond fair use. Its public-domain grant covers EIA's own data, so these prices are not clearly licence-clean (the same reasoning that excluded the Freddie Mac mortgage rate).
  - **Meanwhile.** NRG ships EIA's own survey data: crude, gasoline and distillate stocks vs the 5-year range, and crude production. No spot price is shown.
  - **Prepared.** The NRG reader takes any EIA v2 series. Adding `RWTC` and `RBRTE` (route `petroleum/pri/spt`) and `RNGWHHD` (route `natural-gas/pri/fut`) is a catalog entry plus three table rows.
  - **Exact request.** Either confirm with EIA (or LSEG) that these republished spot prices may be shown in a paid product, or license spot prices from a vendor. Contacting them, and any fee, is your call.

## Human or external items

- **Timed manual baselines** (phase 0, goal items 13/14): need a person with a timer following [the protocol](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md). An agent must not supply these numbers.
- **Production cutover measurements** still "to be recorded" in [PRODUCTION.md](../PRODUCTION.md): idle RSS and start-to-healthy time need `fly ssh` (issues an SSH credential) or your own check. The three-turn HOOD smoke spends model budget.
- **Two desktop sights only a person can confirm** (phase 6): that the macOS notification banner appears (macOS asks you to allow notifications for the unsigned app; this session must not change that setting), and that the offline banner shows inside the app window. Steps: [S6.3-REPORT](../desktop/S6.3-REPORT.md).
- **Branch protection and required checks** on GitHub cannot be read from files; please confirm what is enforced on `main`.
