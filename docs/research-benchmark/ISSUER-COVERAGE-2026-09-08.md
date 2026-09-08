# Twenty-issuer source and historical-slot inventory

Observed **2026-09-08 07:51:55 UTC**, in one loopback PostgreSQL repeatable-read, read-only transaction; collection finished at 07:52:20 UTC. This is a dated inventory of retained evidence, not a publisher refresh, completed benchmark, ingestion authorization, or deployment claim.

The [machine-readable inventory](ISSUER-COVERAGE-2026-09-08.json) preserves all 20 nominated identities, eight quarterly and three annual slots per issuer, four financial metrics with complete derivation inputs, latest registered filings, selected original URLs/hashes, local paths, and exact document/chunk availability. It follows the unchanged [baseline population and 100 proposed tasks](BASELINE-INVENTORY-2026-09-08.json). No tasks were run or graded.

## What the inventory establishes

| Observation | Result | Boundary |
|---|---:|---|
| Nominated labels resolved to distinct current CIKs | 20 / 20 | Each agrees with local companies and cached submissions; historical continuity still requires source review. |
| Issuers with any indexed prose | 14 / 20 | Does not mean all periods or research questions are covered. |
| Issuers with both latest registered 10-Q and 10-K indexed | 12 / 20 | MU still lacks an older annual source. |
| Quarterly revenue slots | 116 filed, 38 annual-derived, 6 missing | 160 slots; an annual-derived fourth quarter is not a directly filed quarterly observation. |
| Annual revenue slots | 57 filed, 3 missing | 60 slots; XOM accounts for all missing slots. |
| Selected registered periodic source originals | 174 | Cached bytes, expected URL and metadata hash agree; 173 have one matching inline CIK, one contains both XOM registrants. |
| Additional selected fact-source accessions | 9 | Proxy filings visible in cached submissions, absent from registered/indexed corpus and exact local original cache. |

“Filed” describes the existing structured cell; it does not assert that its literal disclosure, definition or arithmetic has been independently graded. The source selection retains all leaf accessions used by revenue, operating income, net income and operating cash flow, plus own-period and latest filings. Cash flow can be derived from year-to-date inputs even where revenue is filed. Other metrics, literal source locations, business-scope comparability and historical as-of knowledge remain unassessed.

The other three metric series have separate availability counts in the JSON. Operating income is unavailable in 50 dated quarterly and 18 dated annual slots: all selected periods for GOLD, GS, HOOD, JNJ, JPM and DHI, plus XOM's two dated quarters. Operating cash flow has 46 filed, 68 year-to-date-derived and 38 annual-derived quarterly cells; XOM's two dated quarters are unavailable. Two AMZN annual cash-flow cells are unavailable in this selected normalized output. These are measured builder limits; this audit does not conclude that the issuers never disclosed corresponding information.

## Legal identities and available source corpus

Names below retain the local legal-issuer label. `Indexed / selected` counts registered periodic source dependencies in this inventory; the nine additional proxy dependencies are shown separately. All selected registered originals are cached. `Latest Q/K` indicates whether the latest exact forms both have documents and chunks.

| Ticker | Resolved legal issuer | CIK | Indexed / selected | Latest Q/K | Additional missing proxy |
|---|---|---:|---:|---|---|
| AAPL | Apple Inc. | 320193 | 9 / 9 | Both | — |
| AMZN | AMAZON COM INC | 1018724 | 9 / 9 | Both | Yes |
| F | FORD MOTOR CO | 37996 | 10 / 10 | Both | — |
| GOLD | Gold.com, Inc. | 1591588 | 9 / 9 | Both | — |
| GOOGL | Alphabet Inc. | 1652044 | 9 / 9 | Both | Yes |
| GS | GOLDMAN SACHS GROUP INC | 886982 | 9 / 9 | Both | — |
| HOOD | Robinhood Markets, Inc. | 1783879 | 10 / 10 | Both | Yes |
| META | Meta Platforms, Inc. | 1326801 | 9 / 9 | Both | Yes |
| MSFT | MICROSOFT CORP | 789019 | 9 / 9 | Both | — |
| MU | MICRON TECHNOLOGY INC | 723125 | 8 / 9 | Both | — |
| NVDA | NVIDIA CORP | 1045810 | 9 / 9 | Both | Yes |
| TSLA | Tesla, Inc. | 1318605 | 9 / 9 | Both | — |
| LULU | lululemon athletica inc. | 1397187 | 1 / 9 | Quarter only | Yes |
| HPE | Hewlett Packard Enterprise Co | 1645590 | 0 / 9 | Neither | — |
| LOW | LOWES COMPANIES INC | 60667 | 0 / 9 | Neither | Yes |
| HD | HOME DEPOT, INC. | 354950 | 0 / 9 | Neither | Yes |
| JNJ | JOHNSON & JOHNSON | 200406 | 0 / 9 | Neither | — |
| JPM | JPMORGAN CHASE & CO | 19617 | 0 / 9 | Neither | Yes |
| XOM | ExxonMobil Holdings Corp | 2115436 | 0 / 1 | Quarter unindexed; annual absent | — |
| DHI | HORTON D R INC /DE/ | 882184 | 2 / 9 | Annual only | — |

Latest registered and latest cached-submissions accessions agree for every available Q/K pair. This checks local consistency, not current SEC freshness. The JSON records all current aliases; it does not infer absent aliases or collapse historical ticker reuse.

## Latest registered periods and historical slots

Each Q/K cell is **period ended / filed**, never a release date. The JSON supplies exact accessions, individual slot start/end dates, fiscal identities, source filing dates and source availability. Nineteen issuers have eight observed revenue quarters (six filed and two annual-derived) and three filed annual observations. XOM has two nonconsecutive quarters and no annual revenue observations; its remaining slots explicitly have no invented dates.

| Ticker | Latest 10-Q: ended / filed | Latest 10-K: ended / filed | Observed revenue quarter endpoints, oldest to newest | Three annual ends |
|---|---|---|---|---|
| AAPL | 2026-06-27 / 2026-07-31 | 2025-09-27 / 2025-10-31 | 2024-09-28 to 2026-06-27 | 2023-09-30; 2024-09-28; 2025-09-27 |
| AMZN | 2026-06-30 / 2026-07-31 | 2025-12-31 / 2026-02-06 | 2024-09-30 to 2026-06-30 | 2023-12-31; 2024-12-31; 2025-12-31 |
| F | 2026-06-30 / 2026-07-29 | 2025-12-31 / 2026-02-11 | 2024-06-30 to 2026-03-31 | 2023-12-31; 2024-12-31; 2025-12-31 |
| GOLD | 2026-03-31 / 2026-05-11 | 2025-06-30 / 2025-09-11 | 2024-06-30 to 2026-03-31 | 2023-06-30; 2024-06-30; 2025-06-30 |
| GOOGL | 2026-06-30 / 2026-07-23 | 2025-12-31 / 2026-02-05 | 2024-09-30 to 2026-06-30 | 2023-12-31; 2024-12-31; 2025-12-31 |
| GS | 2026-06-30 / 2026-08-03 | 2025-12-31 / 2026-02-25 | 2024-09-30 to 2026-06-30 | 2023-12-31; 2024-12-31; 2025-12-31 |
| HOOD | 2026-06-30 / 2026-07-30 | 2025-12-31 / 2026-02-18 | 2024-09-30 to 2026-06-30 | 2023-12-31; 2024-12-31; 2025-12-31 |
| META | 2026-06-30 / 2026-07-30 | 2025-12-31 / 2026-01-29 | 2024-09-30 to 2026-06-30 | 2023-12-31; 2024-12-31; 2025-12-31 |
| MSFT | 2026-03-31 / 2026-04-29 | 2026-06-30 / 2026-07-29 | 2024-09-30 to 2026-06-30 | 2024-06-30; 2025-06-30; 2026-06-30 |
| MU | 2026-05-28 / 2026-06-25 | 2025-08-28 / 2025-10-03 | 2024-08-29 to 2026-05-28 | 2023-08-31; 2024-08-29; 2025-08-28 |
| NVDA | 2026-07-26 / 2026-08-26 | 2026-01-25 / 2026-02-25 | 2024-10-27 to 2026-07-26 | 2024-01-28; 2025-01-26; 2026-01-25 |
| TSLA | 2026-06-30 / 2026-07-23 | 2025-12-31 / 2026-01-29 | 2024-09-30 to 2026-06-30 | 2023-12-31; 2024-12-31; 2025-12-31 |
| LULU | 2026-08-02 / 2026-09-03 | 2026-02-01 / 2026-03-17 | 2024-10-27 to 2026-08-02 | 2024-01-28; 2025-02-02; 2026-02-01 |
| HPE | 2026-07-31 / 2026-09-03 | 2025-10-31 / 2025-12-18 | 2024-10-31 to 2026-07-31 | 2023-10-31; 2024-10-31; 2025-10-31 |
| LOW | 2026-07-31 / 2026-08-27 | 2026-01-30 / 2026-03-23 | 2024-11-01 to 2026-07-31 | 2024-02-02; 2025-01-31; 2026-01-30 |
| HD | 2026-08-02 / 2026-08-25 | 2026-02-01 / 2026-03-18 | 2024-10-27 to 2026-08-02 | 2024-01-28; 2025-02-02; 2026-02-01 |
| JNJ | 2026-06-28 / 2026-07-23 | 2025-12-28 / 2026-02-11 | 2024-09-29 to 2026-06-28 | 2023-12-31; 2024-12-29; 2025-12-28 |
| JPM | 2026-06-30 / 2026-08-06 | 2025-12-31 / 2026-02-13 | 2024-09-30 to 2026-06-30 | 2023-12-31; 2024-12-31; 2025-12-31 |
| XOM | 2026-06-30 / 2026-08-03 | Absent | 2025-06-30 and 2026-06-30 only | All three missing |
| DHI | 2026-06-30 / 2026-07-23 | 2025-09-30 / 2025-11-19 | 2024-09-30 to 2026-06-30 | 2023-09-30; 2024-09-30; 2025-09-30 |

The ranges are an overview; exact eight-slot sequences in the JSON are authoritative. Current canonical facts often cite later comparative filings. Their source filing dates are retained: this is not a reconstruction of information available at each historical date. The initial baseline's `period_end` metadata alone remains insufficient proof of period coverage.

## Concrete gaps and identity decisions

**Ford:** latest 10-Q `0000037996-26-000156` has one document and 213 chunks, but the existing statement builder's revenue spine ends March 31, 2026. Retained companyfacts has zero rows for this exact latest accession. Its cached body hash is `db9621054cffb365bcb65cde1f53e4161fb26ac56ebf8a95b9066b3d2375203e`, retrieved September 4. An indexed June filing must not imply that the older financial history is current. A separate read-only readiness audit is checking the client-visible behavior; no facts were filled here.

**GOLD:** existing golden `ana-012` explicitly asks about Gold.com. Current submissions resolve to CIK 1591588 and record the former A-Mark Precious Metals name. The latest annual names A-Mark; the latest quarter names Gold.com; both have that same inline CIK. Preserve those original names. This does not authorize substituting a gold miner or declare every historical use of GOLD equivalent. The baseline XOM/GOLD peer task still requires a defensible business-comparability review.

**XOM:** current CIK 2115436's retained 10-Q `0000034088-26-000093` contains CIKs 34088 and 2115436. Its explanatory note describes the July 1, 2026 redomiciliation, predecessor and successor registrant, and separate filing by both entities. The JSON preserves the literal note at normalized Unicode offsets 3070–3852 and its source/text hashes. The older accession prefix alone does not prove an owner error. Financial-context ownership and any predecessor-history continuity remain unadjudicated; six quarterly and three annual slots stay missing rather than being silently filled across entities.

**Nine proxy dependencies:** AMZN, GOOGL, HOOD, META, NVDA, LULU, LOW, HD and JPM have selected net-income facts sourced from later DEF 14A filings (LULU: DEFC14A). Those exact accessions are present in cached submissions, but lack a registered/indexed original and a cached body at their exact URL. Complete derivation trees expose where they enter annual and fourth-quarter results. This proves a source-reopening gap, not that their numeric values are wrong. Do not silently replace their citations or execute proxy ingestion under this inventory.

**Incomplete prose histories:** MU's annual `0000723125-23-000054` is failed/unindexed. LULU has only the latest quarter among these nine selected periodic sources. DHI has only annual `0000882184-25-000081` and quarter `0000882184-26-000081`; seven other selected sources are unindexed. HPE, LOW, HD, JNJ, JPM and XOM have no indexed prose at the snapshot time. Cached bytes establish availability, not parser quality or ingestion readiness.

**HPE:** 23,212 facts and zero documents/chunks were rechecked, as were nine selected source-body hashes, matching the prior pack. This narrower four-metric selection does not replace the [twelve-source pack](HPE-SOURCE-PACK-2026-09-08.md), its three-filing risk dependency, or the [parser-defect evidence and local repair](HPE-PARSER-DEFECT-2026-09-08.md). Subsequent recovery preparation is a separate scope; this inventory did not execute it.

## Next useful client task

The next independent case with available inputs is **PROPOSED-GOLD-02**: an institutional analyst's Gold.com profitability and cash-conversion explanation across the frozen annual/quarterly observations. All nine selected periodic sources are indexed and their local hashes/inline owner agree. The case adds a non-technology business and a source-name transition without new ingestion.

First freeze literal revenue, earnings, operating cash-flow, MD&A and contrary-risk anchors, then adjudicate units, period comparability, business scope and calculations. GOLD's normalized operating-income series is unavailable; do not invent operating-margin history. Preserve contemporaneous company names and the reviewed investigation/export version. Only afterward run and independently grade the client task against a matched manual workflow. “Source-ready” means the inputs are available; correct/useful completion remains unproven. Ford's current-period trust gap, XOM's context ownership, the nine missing originals and HPE's explicitly scoped recovery remain open priorities.

The full 100-task/20-issuer program, 30 individual/40 institutional/30 advisor allocation, both calendars, full prototype and broader client studies remain unchanged. This inventory supplies no correctness/usefulness grades, time savings, comparative superiority or deployment evidence.

## Reproduction and retained evidence

The [raw dated inventory](/tmp/goal-stage36-issuer-coverage/raw-inventory.json), [read-only collection script](/tmp/goal-stage36-issuer-coverage/inventory.py), [normalization script](/tmp/goal-stage36-issuer-coverage/finalize.py), twenty statement snapshots and [validation report](/tmp/goal-stage36-issuer-coverage/REPORT.md) are retained together. The durable JSON embeds source identities, byte hashes, offsets, dependencies and local index counts; temporary artifacts are supporting reproduction evidence.

Collection uses `psycopg.connect` directly with `default_transaction_read_only=on` and repeatable-read isolation. It bypasses application database bootstrap and reads cached originals directly. No publisher requests, models, embeddings, ingestion, source-data writes or product changes were performed. A future rerun creates a new dated observation; it must not silently redefine this frozen snapshot.
