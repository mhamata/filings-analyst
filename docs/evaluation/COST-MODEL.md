# Cost model v1 (phase 10 pricing input)

Written 2026-10-15. Every number below is labelled **measured**, **configured**, **recorded** (in a dated repository document), **quoted** (from a dated assessment) or **unknown**. This document makes **no new price claim**. The only dated pricing proposal is the 2026-09-03 business assessment (§5); prices there are a proposal from that date, not a decision.

## 1. Unit of cost

A **task** is one graded-tasks-v1 question or one journey deliverable. Its cost to serve is

```
cost_per_task = questions_per_task × cost_per_question            (generation)
              + retrieval_and_storage_share                        (infrastructure, per task)
              + alert_work_share                                   (if the account watches companies)
              + review_and_correction_time × reviewer_rate          (client-side, item 14)
```

and the cost per account per month is the sum over its tasks plus fixed infrastructure divided by active accounts.

## 2. Measured inputs

| Input | Value | Basis | Source |
|---|---|---|---|
| Cost per question, `analysis` route (statement reports) | median $0.144, p90 $0.255, mean $0.164 (n = 40) | **measured**, local copy of the `queries` log, 2026-09-03 to 2026-09-07, model `gpt-5.4` | read-only query of `queries.cost_usd > 0` on the local corpus copy, 2026-10-15 |
| Cost per question, `narrative` route | $0.104 median (n = 2) | **measured**, too few to generalise | same |
| Cost per question, `numeric` route | $0.0065 (n = 1) | **measured**, one sample | same |
| Cost per question, `out_of_scope` refusal | $0.0024 (n = 1) | **measured**, one sample | same |
| Median latency, analysis route | 43.2 s | **measured** (n = 40); latency, not client effort | same |
| Session usage in the local copy | 1,848 questions, $0.0089 total, 2026-08-31 to 2026-09-26 | **measured**; almost all zero-cost (demo, cached or test traffic), so not a per-question cost | `session_usage` |
| Earlier per-route costs: numeric ~$0.01, narrative ~$0.06 (+$0.035 web card), report ~$0.10 | — | **quoted** from the 2026-09-03 assessment (§5) | assessment artifact, not in this repository |
| One approved ingestion retry (LULU, one document, 178 passages) | $0.00119 reserved | **recorded** | docs/SHIPPED.md |
| Alert work per account (SEC requests, evaluation time) | report exists, numbers not yet measured on real accounts | **implemented, verified on synthetic data only** | `fa/alerts/cost.py`, `scripts/cost_report.py`, docs/monitoring/S8-SERVER-REPORT.md (M6) |
| Alert discovery load | one SEC current-feed request per minute plus one submissions request per watched company per 15 minutes; no ingestion, no model calls | **recorded** | PENDING-APPROVALS G9; docs/monitoring/S8.4-LIVE-DELIVERY.md |

## 3. Configured and recorded infrastructure facts

| Item | Value | Basis | Source |
|---|---|---|---|
| Generation model prices | input $2.50, cached input $0.25, output $15.00 per million tokens | **configured** (operator-supplied list prices) | `fly.toml` `GEN_*` |
| Fast model prices | input $0.75, cached $0.075, output $4.50 per million tokens | **configured** | `fly.toml` `FAST_*` |
| Web search tool | $0.01 per call | **configured** | `fly.toml` |
| Embeddings | `text-embedding-3-small`, $0.02 per million tokens; ingest cap $1.00 per run | **configured** | `fly.toml` |
| Database | Supabase Micro, Postgres 17 + pgvector, $10/month | **recorded** | docs/PRODUCTION.md |
| App machine | Fly shared-cpu-1x, 2 GB (app); 1 GB (watcher) | **configured** | `fly.toml`; monthly price **unknown** (not recorded in the repository; check Fly's price page) |
| Gateway machine (if G2 is approved) | about $3/month | **recorded estimate**, marked "verify" | PENDING-APPROVALS G2 |
| Ingestion retry for G4 | about $3 of embeddings, plus 400k–600k new rows; storage headroom on Micro unknown | **recorded estimate** | PENDING-APPROVALS G4 |
| Consensus and price data (G3) | from $333/month for prices only (Intrinio Startup, seen 2026-10-15); estimates tier unknown until quoted | **quoted** in the provider research | docs/coverage/PROVIDER-OPTIONS-2026-10-15.md |
| Desktop signing (G7) | Apple Developer ID and Windows code-signing certificate fees | **unknown** in the repository | — |

## 4. Cost per task: worked ranges with every unknown named

| Task type (graded-tasks-v1 answer type) | Questions per task | Cost per question used | Generation cost per task |
|---|---|---|---|
| numeric_with_period | 1 (assumed) | $0.0065 (n = 1) to $0.144 if routed to analysis | $0.007–$0.14 |
| explanation_with_citations | 1–2 (assumed) | $0.104 (n = 2) | $0.10–$0.21 |
| comparison_table, conflict_disclosure | 1–3 (assumed) | $0.144 median, $0.255 p90 | $0.14–$0.77 |
| deliverable_brief | 2–4 (assumed) | $0.144–$0.255 | $0.29–$1.02 |
| partial_with_boundary | 1–2 (assumed) | $0.104–$0.255 | $0.10–$0.51 |
| abstain_with_reason | 1 | $0.0024 (n = 1) | ~$0.002 |

Whole graded-tasks-v1 run: the set has 21 numeric, 26 explanation, 20 comparison, 15 conflict, 10 partial, 5 deliverable and 11 abstain tasks, so about 113–229 questions and **about $10–$46** of generation (the per-type ranges above times the counts), the basis of request E2. This is an estimate from small samples; the run itself will measure it.

Unknowns that a launch price needs (each must be measured or decided, not assumed):

1. Questions per task and per active account per month (needs E2 and E4 usage).
2. Cost per question by route on the current model and prompts (n is 1–40 today; E2 measures it per task).
3. Cache hit rate in real use (cached input is priced at a tenth of input).
4. Fly machine monthly cost and how many accounts one machine serves (phase 11 profiling informs this).
5. Database storage growth after G4 and broader coverage, and whether Micro suffices.
6. Market-data and estimates licence cost (G3), which is fixed per month and may dominate at low account counts.
7. Alert cost per account on real accounts (M6 measured on synthetic data only).
8. Client-side review and correction time (item 14 measurements), which is the main cost for clients and the basis of any value claim.
9. Support, signing certificates and payment-processing fees.

## 5. The dated pricing assessment (cited, not re-made)

On 2026-09-03 a business assessment for the user (report artifact "Filings Analyst Business Case", outside this repository) proposed a wedge of small professional firms at **$49 per seat (Analyst) and $149 per seat (Pro)**, with a free bring-your-own-key tier. It quoted competitor figures as of September 2026 (for example AlphaSense about $18K per seat, Fiscal.ai $39 and $199–250, Koyfin $39 and $79, BamSEC $828 per year) and reported generation margins of 78–91% at "typical usage". Those figures are from that date and that assessment; they have not been re-verified here, competitor prices must be re-checked on vendor pages before any use, and the margin estimate rests on the per-question costs in §2, which are small samples. No usage measurement since then supports or revises it.

## 6. What to record during E2 and E4

Per task: questions asked, route, model, tokens, `cost_usd`, cache state, wall time. Per session: questions, cost. These feed `docs/evaluation/cost-ledger-v1.csv` with basis "measured".
