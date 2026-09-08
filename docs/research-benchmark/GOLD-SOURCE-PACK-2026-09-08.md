# Gold.com source pack — September 8, 2026

**Source-prepared; no product task run or independent grade.** Gold.com's current quarter supplies a concrete institutional research question: revenue and parent-attributable earnings increased sharply while operating cash flow fell to USD 0.235 million. The [complete evidence JSON](GOLD-SOURCE-PACK-2026-09-08.json) freezes source identities, literal locations, indexed excerpts, inline contexts and calculation trees. The [client task and proposed rubric](GOLD-CLIENT-TASK-2026-09-08.md) retain the wider eight-quarter/three-annual requirement of `PROPOSED-GOLD-02` in the [100-task matrix](BASELINE-INVENTORY-2026-09-08.json).

## Local source verification

The **08:10:37 UTC** September 8 snapshot used a direct loopback database connection with read-only, repeatable-read settings. No application bootstrap, publisher request, ingestion, model, embedding, source-data write or deployment was invoked.

- Current GOLD resolves to **CIK 1591588, Gold.com, Inc.** The Q3 MD&A expressly dates the name and exchange/ticker change to December 2, 2025. The FY2025 original retains **A-Mark Precious Metals, Inc.** This is the Gold.com candidate named by golden `ana-012`; another historical use of GOLD is not substituted.
- There are 25 registered filings, 19,107 structured facts, 25 documents and 5,872 chunks. All nine periodic dependencies selected by the four-metric historical inventory are cached and indexed. Their source/metadata hashes and inline issuer identities were rechecked; the three-statement output is unchanged from the earlier dated inventory.
- Fourteen literal anchors bind original source SHA-256, normalized-text SHA-256, exact Unicode offsets and matching fragments in retained indexed passages. These are source checks, not assembled Reader or answer acceptance. Chunk counters are never described as original-file byte offsets.
- Twenty distinct concept/period/source observations are represented by 36 nondimensional inline occurrences. They agree with cached companyfacts; all except the four gross-profit observations also match the narrow existing-DB probe. Duplicate appearances remain explicit. USD units, thousands scale, negative signs, context IDs, element IDs and DB fact IDs are retained.

Local hash agreement is not a current publisher-authentication or freshness check. Latest registered filings and cached retrieval dates are distinct from period ends, filing dates and source signature dates.

Final verification observed the submissions sidecar's retrieval clock advance from 07:03:43 to 08:18:43 UTC. Its body and every other metadata field were unchanged; all nine filing originals and companyfacts also retained their bytes. The initial metadata stays frozen, with the later observation recorded separately. This task did not refresh or rewrite that cache; the actor behind the clock update is unassessed.

## Complete bounded dependency

| Source | Source name; period ended / filed | Reader identity | Required role |
|---|---|---|---|
| [Q3 10-Q `0001193125-26-215252`](https://www.sec.gov/Archives/edgar/data/1591588/000119312526215252/gold-20260331.htm) | Gold.com; 2026-03-31 / 2026-05-11 | Document 227; 319 chunks | Current/prior GAAP results, quarterly cash disclosure, management explanation, name/definition boundaries and annual-risk reference |
| [Q2 10-Q `0001193125-26-041321`](https://www.sec.gov/Archives/edgar/data/1591588/000119312526041321/gold-20251231.htm) | Gold.com; 2025-12-31 / 2026-02-06 | Document 230; 363 chunks | Current/prior six-month operating-cash-flow inputs for both quarterly derivations |
| [FY2025 10-K `0001193125-25-200462`](https://www.sec.gov/Archives/edgar/data/1591588/000119312525200462/amrk-20250630.htm) | A-Mark; 2025-06-30 / 2025-09-11 | Document 233; 530 chunks | Annual history and explicitly incorporated risk context |

Source SHA-256 values, respectively:

```text
Q3  6a8f217895c70c2597748152856f50079e37e7b4833b7ace86e8f4f4d2ed84e2
Q2  81296fb72ba61e252949cc80366909c81e2e4146f77ef806478fa44e0c5d03c7
K   d9dc933c04a837b724b01892a9881817643c445556af74c058a0120dc9f8b312
```

The originals were cached September 1 at 13:35:26, 13:35:34 and 13:35:48 UTC; the JSON retains full precision. Q3 says there were no material changes to its risks since the FY2025 annual report. Q2 is required here for cash arithmetic, not an invented additional risk incorporation. The annual hedge summary is labelled as a summary; it does not prove that a hedge failed.

## Source-checkable current observations

All amounts below are **USD millions**, with unrounded native USD inputs in JSON. “Quarter” is January 1–March 31 in the respective year.

| Observation | Q3 FY2026 | Q3 FY2025 | Checkable change and meaning |
|---|---:|---:|---|
| Consolidated revenue | 10,350.729 | 3,009.125 | +7,341.604; +243.978%, approximately the issuer's 244.0% |
| Consolidated gross profit | 176.580 | 41.017 | +135.563; gross margin approximately 1.706% versus 1.363%, +0.343 percentage points / 34.3 basis points |
| Net earnings attributable to the Company | 59.487 | -8.546 | +68.033; loss to profit, not ordinary positive-base growth |
| Consolidated net earnings, including noncontrolling interests | 64.037 | -8.708 | +72.745; a different numerator from parent earnings |
| Consolidated operating cash flow | 0.235 | 102.839 | -102.604; approximately -99.8% |

The cash-flow statement prints nine-month amounts. Quarterly cash is independently reproducible from **both** filings and separately printed in Q3 MD&A:

```text
FY2026 Q3 CFO = 153.030m (nine months) - 152.795m (six months) = 0.235m
FY2025 Q3 CFO =  85.381m (nine months) - (-17.458m) (six months) = 102.839m
```

Q3's quarterly EBITDA reconciliation also prints CFO 0.235m/102.839m and working-capital reconciliation adjustments 70.603m/-99.355m. That table is explicitly non-GAAP reconciliation context. It must not replace GAAP net earnings or become an invented quarterly operating-income line. The nine-month CFO increase of 67.649m is real but answers a different period question from the quarterly decrease.

Management attributes quarterly revenue growth to forward sales, higher average metal selling prices, higher gold/silver ounces and acquisitions. It prints a 4.371 **billion** increase in forward sales; the remaining revenue increase is still affected by prices and acquisitions. Management says forward sales have negligible gross profit and that revenue can change with commodity prices without equivalent volume growth. Its forward-excluded gross margin is a separately described measure; it is not GAAP margin or organic growth.

The acquired SGI, Pinehurst, AMS and Monex businesses were not fully included in the same year-ago period. Retail activity and wider premium spreads supported gross profit, partially offset by lower trading profits. The nine-month cash narrative refers to inventories, derivatives, advances and other working capital. It does not independently prove a complete causal allocation of the quarterly cash change. Annual cyclicality and liquidity risks challenge a simple inference that this quarter's earnings are durable or equivalent to cash generation.

## Full historical scope remains open

The current-vintage statement inventory contains these **eight quarters and three annual periods**. Values are revenue / parent-attributable net earnings / operating cash flow, USD millions. Normalized operating income is unavailable in every row; it is not zero.

| Period; exact duration | Revenue / parent earnings / CFO | Basis |
|---|---:|---|
| Q4 FY2024; 2024-04-01–2024-06-30 | 2,524.955 / 30.940 / 82.850 | Annual-derived quarter |
| Q1 FY2025; 2024-07-01–2024-09-30 | 2,715.096 / 8.984 / -127.529 | Filed quarter |
| Q2 FY2025; 2024-10-01–2024-12-31 | 2,742.345 / 6.558 / 110.071 | Revenue/earnings filed; CFO from YTD inputs |
| Q3 FY2025; 2025-01-01–2025-03-31 | 3,009.125 / -8.546 / 102.839 | Revenue/earnings filed; CFO from YTD inputs |
| Q4 FY2025; 2025-04-01–2025-06-30 | 2,512.048 / 10.324 / 66.966 | Annual-derived quarter |
| Q1 FY2026; 2025-07-01–2025-09-30 | 3,680.766 / -0.939 / 195.417 | Filed quarter |
| Q2 FY2026; 2025-10-01–2025-12-31 | 6,476.900 / 11.636 / -42.622 | Revenue/earnings filed; CFO from YTD inputs |
| Q3 FY2026; 2026-01-01–2026-03-31 | 10,350.729 / 59.487 / 0.235 | Revenue/earnings filed; CFO from YTD inputs and printed in MD&A |
| FY2023; 2022-07-01–2023-06-30 | 9,286.561 / 156.360 / -30.323 | Filed annual comparison |
| FY2024; 2023-07-01–2024-06-30 | 9,699.039 / 68.546 / 60.934 | Filed annual comparison |
| FY2025; 2024-07-01–2025-06-30 | 10,978.614 / 17.320 / 152.347 | Filed annual |

The 33 populated metric/period cells retain complete source trees; 11 operating-income cells stay unavailable. Six directly filed revenue quarters plus two derived Q4s do not establish eight directly printed quarters. Canonical comparative sources can postdate the historical period; no as-of backtest is implied. All-period narrative, acquisition/definition alignment and original earnings exhibits remain unassessed. Source integrity and arithmetic do not settle those comparability questions.

## Critical interpretation limits and next action

`NetIncomeLoss` is parent-attributable in these originals; `ProfitLoss` is consolidated. EPS uses the two-class method and participating securities. A separate common-stockholder earnings numerator has not been source-verified; do not infer one by multiplying rounded EPS by shares. Operating cash flow is consolidated, so any added cash/earnings ratio must name a scope-consistent denominator. A single-quarter cash ratio cannot establish sustained conversion or solvency.

Next, execute the frozen bounded question through company/financials → exact three-source Reader inspection → supporting/opposing/context evidence → a personal investigation → saved V1, explicitly changed V2, export and earlier-version reopening. Run only within separately authorized model/access scope. Test missing-Q2 and missing-annual behavior without discarding useful supported observations. Retain the wider historical task as incomplete until all declared periods and comparability gates are reviewed. No score, time saving, client validation, competitive superiority or deployment claim follows from this pack.

[Read-only preparation evidence and validation](/tmp/goal-stage36-gold-source-pack/REPORT.md) retain original snapshots, literal excerpts, scripts and checks. No old recovery manifest was executed or treated as authorization.
