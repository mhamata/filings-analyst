# Gross-margin source consistency audit — 7 September 2026

This stage makes verified gross-margin calculations consistent across Company metrics, Grid, Financials TTM and Overview.
Four companies gain explicit revenue-minus-cost calculations; six retain their existing GrossProfit-based results.
Ford and Robinhood remain unavailable with the financing-scope explanation; Robinhood also lacks a matching cost input.
These are the latest periods in the audited local corpus, not a claim that every issuer's latest public filing has been ingested.

## Initial discrepancy and correction

META Overview showed 81.4% for Q2 FY2026 while Financials/Company metrics had no gross margin.
Overview calculated revenue less cost; the shared metric resolver previously required a GrossProfit subtotal.
The exact 10-Q supports revenue USD60,801,000,000 and cost USD11,330,000,000 for 1 April–30 June 2026.
Their difference is USD49,471,000,000 and the ratio is 0.8136543806845282.
The statement does not print that difference as a GrossProfit subtotal, so it remains explicitly calculated.

The shared resolver now follows these rules:

1. Prefer a valid GrossProfit cell for the selected quarter, including a supported cumulative-quarter derivation.
2. A present invalid cell, or a null cell with a source-withholding reason, cannot trigger a substitute calculation.
3. Genuine absence permits revenue minus cost only with matching issuer, currency, exact quarter dates and complete source graphs.
4. Each TTM quarter resolves separately; four contiguous compatible quarters are summed before dividing by total revenue.
5. A valid filed subtotal retains priority in mixed filed/calculated TTM windows. Missing quarters are never estimated.
6. Margin requires positive revenue. Zero or negative supported gross profit remains a valid amount.
7. Source-present financing activity, including a reported zero or an invalid-present marker, blocks the absent-subtotal fallback.

Cross-concept subtraction is a new derived node; it never becomes a fabricated statement fact or a cumulative-quarter source.
The original statement cells, fiscal labels, calculations and filed-source identities remain intact.

## Current quarterly and TTM outcomes

Values below are percentages, rounded to eight decimal places for this document.
The API retains ratio values and full evidence; TTM ends on the listed quarter-end date.
“Existing” includes valid GrossProfit-concept quarters derived from filed cumulative inputs.

| Company | Issuer fiscal period | Quarter end | TTM start | Quarterly margin | TTM margin | Outcome |
|---|---|---|---|---:|---:|---|
| AAPL | Q3 FY2026 | 2026-06-27 | 2025-06-29 | 50.05620699% | 48.65291556% | Existing result preserved |
| MSFT | Q4 FY2026 | 2026-06-30 | 2025-07-01 | 67.19699579% | 67.94409337% | Existing result preserved |
| NVDA | Q2 FY2027 | 2026-07-26 | 2025-07-28 | 74.97531724% | 74.67463668% | Existing result preserved |
| GOOGL | Q2 FY2026 | 2026-06-30 | 2025-07-01 | 61.64896992% | 60.89654739% | New explicit calculation |
| AMZN | Q2 FY2026 | 2026-06-30 | 2025-07-01 | 52.25566533% | 50.76964728% | New explicit calculation |
| META | Q2 FY2026 | 2026-06-30 | 2025-07-01 | 81.36543807% | 81.74792331% | New explicit calculation |
| TSLA | Q2 FY2026 | 2026-06-30 | 2025-07-01 | 16.82603768% | 18.85175499% | Existing result preserved |
| NFLX | Q2 FY2026 | 2026-06-30 | 2025-07-01 | 51.93475477% | 49.11787211% | New explicit calculation |
| F | Q1 FY2026 | 2026-03-31 | 2025-04-01 | Unavailable | Unavailable | Financing-business cost scope unresolved |
| MU | Q3 FY2026 | 2026-05-28 | 2025-05-30 | 84.56194519% | 72.56906751% | Existing result preserved |
| HOOD | Q2 FY2026 | 2026-06-30 | 2025-07-01 | Unavailable | Unavailable | Financing scope unresolved; matching cost also unavailable |
| LULU | Q2 FY2026 | 2026-08-02 | 2025-08-04 | 60.51743830% | 56.10713222% | Existing result preserved |

Peer inclusion is separate from metric availability: each issuer counts once and fiscal ends must be within 45 days.
The selected issuer is excluded from its own median; unavailable inputs are excluded rather than assigned zero.

## Four accepted current-quarter source pairs

All four pairs are consolidated, nondimensional USD facts for **2026-04-01 through 2026-06-30**.
Printed income-statement headers independently establish the quarter, year and scale; six-month/comparative columns were not substituted.
The normalized inputs use whole USD after applying the printed scale.

| Company / CIK | Exact primary source and accession | Printed scale | Printed revenue | Printed cost | Context; revenue/cost fact IDs |
|---|---|---|---:|---:|---|
| AMZN / 1018724 | [10-Q · 0001018724-26-000026](https://www.sec.gov/Archives/edgar/data/1018724/000101872426000026/amzn-20260630.htm) | USD millions | 200,606 | 95,778 | c-19; f-237 / f-241 |
| GOOGL / 1652044 | [10-Q · 0001652044-26-000071](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000071/goog-20260630.htm) | USD millions | 119,796 | 45,943 | c-41; f-214 / f-218 |
| META / 1326801 | [10-Q · 0001628280-26-050705](https://www.sec.gov/Archives/edgar/data/1326801/000162828026050705/meta-20260630.htm) | USD millions | 60,801 | 11,330 | c-10; f-97 / f-101 |
| NFLX / 1065280 | [10-Q · 0001065280-26-000212](https://www.sec.gov/Archives/edgar/data/1065280/000106528026000212/nflx-20260630.htm) | USD thousands | 12,559,938 | 6,036,965 | c-3; f-30 / f-34 |

AMZN uses RevenueFromContractWithCustomerExcludingAssessedTax and CostOfGoodsAndServicesSold.
GOOGL and NFLX use Revenues and CostOfRevenue; META uses RevenueFromContractWithCustomerExcludingAssessedTax and CostOfRevenue.
The audit checked cached HTML hashes, literal rows, Inline XBRL contexts, USD unit definitions and exact document identities.
This primary-table inspection establishes these current-quarter pairs; the separately retained four-quarter source graphs establish TTM.

## Ford: arithmetic agreement is insufficient

Ford's [10-Q, accession 0000037996-26-000086](https://www.sec.gov/Archives/edgar/data/37996/000003799626000086/f-20260331.htm), CIK37996, covers **2026-01-01 through 2026-03-31**.
Its consolidated income statement prints the following current-quarter amounts in USD millions:

| Printed component | Amount |
|---|---:|
| Company excluding Ford Credit revenue | 39,819 |
| Ford Credit revenue | 3,434 |
| Total revenue | 43,253 |
| Cost of sales | 35,311 |
| Selling, administrative and other expenses | 2,807 |
| Ford Credit interest, operating and other expenses | 2,806 |
| Total costs and expenses | 40,924 |

Total revenue includes Ford Credit, while cost of sales excludes its separately classified expenses.
The revenue and cost-of-sales inputs share nondimensional context c-1; that agreement alone does not establish matching economic scope.
The credit revenue and expense rows share the explicit FordCreditMember dimension in context c-11.
The arithmetic difference of USD7,942 million and ratio 18.36173213% are therefore **not accepted as comparable gross profit/margin**.
The implementation does not substitute automotive revenue or add credit expenses under an unreviewed definition.
Overview now withholds both the margin and its percentage-point change, with the same financing-scope explanation used elsewhere.

## Verification and preserved boundaries

- Offline replay compared **3,648** metric points: 12 companies × 19 metrics × eight periods × two modes.
- Exactly **49** historical gross-margin values became available across AMZN, GOOGL, META and NFLX; other metric values did not change.
- The 12-company independent expectations validated all 48 quarterly/TTM gross-profit and gross-margin outcomes after scope qualification.
- Final live acceptance completed **52 GET checks**: runtime, 12 Financials, 12 Overview, 24 metric reads and three Grid batches of 5/5/2.
- Each metric request included all other 11 companies; actual eligible membership, exclusions, dates and medians matched the independent expectations.
- Live validation checked **232 source graphs and 1,692 filed-leaf occurrences**, and confirmed unchanged core statements/calculations/original sources.
- The strict frontend validator accepted **216 median rows** from the captured live responses.
- The new resolver has 77 focused regressions; the resolver/Financials/metrics/source/snapshot group passed 172 tests.

The finance markers are net_interest_income, noninterest_expense and provision_for_credit_losses, checked for the selected quarter.
Overview matches these markers to its selected revenue dates before limiting observations, so newer finance records cannot conceal an older quarter's activity.
They provide a conservative exclusion, **not universal positive proof that every unmarked issuer classifies costs comparably**.
Issuer classifications can differ; these remain descriptive calculations with visible definitions and sources.
No source corpus rewrite, re-embedding, ingestion, paid provider/model call or deployment was required for this correction.

## Reproduction evidence

The following are local audit artifacts, separate from the durable conclusions and exact SEC identities above; `/tmp` retention is not guaranteed.

| Evidence | Exact local path |
|---|---|
| Initial META diagnosis | `/tmp/meta-gross-margin-audit-20260907/DIAGNOSIS.md` |
| Primary statement review and artifact hashes | `/tmp/gross-margin-primary-sources-20260907/RESULT.md` and `manifest.json` |
| Exact source markup, context and quote records | `/tmp/gross-margin-primary-sources-20260907/{TICKER}-reviewed.json` and `{TICKER}-reviewed-statement-table.html` |
| Ford credit-source detail | `/tmp/gross-margin-primary-sources-20260907/F-credit-scope-rows.json` |
| Frozen 12-company response hashes | `/tmp/gross-margin-live-20260907/before-manifest.json` |
| Independent scope-qualified expectations | `/tmp/gross-margin-live-20260907/independent-scope-qualified-expected.json` |
| Full historical comparison and source hashes | `/tmp/meta-gross-profit-stage21-20260907/RESULT.md`, `results.json`, `source-hashes.json` and `artifact-hashes.json` |
| Final live requests, response hashes and checks | `/tmp/gross-margin-live-20260907/current-api/capture-manifest.json` and `validation-summary.json` |
| Strict frontend median acceptance | `/tmp/gross-margin-live-20260907/current-api/frontend-acceptance.json` |
| Read-only API acceptance script | `/tmp/gross-margin-live-20260907/accept_current_api.py` (`--validate-only` rechecks saved responses) |
| Independent offline host replay | `/tmp/gross-margin-linux-qa-20260907/host-replay-validation.json` |

Production boundaries are `api/services/financial_values.py`, its Financials/metrics/Grid callers, and the aligned Overview logic in `fa/pipeline.py`.
Shared scope constants live in `fa/statements.py`; adversarial source and arithmetic cases live in `tests/api/test_gross_profit_resolution.py`.
Overall release, packaging and deployment status belongs to the separate stage handoff; this document records the verified metric/source result.
