# Retained peer-research TTM period defect — September 8, 2026

**Status: independently reproduced; not repaired by the peer earnings-attribution slice.** This is an open financial-period correctness gate. It does not invalidate the separate result that incompatible earnings bases are excluded from Company Metrics medians. No product, source-selection, database or cache changes were made for this audit.

An analyst preparing a company comparison or investment-committee explanation needs the duration behind a trailing-year amount and ROE to remain explicit in evidence, saved research and exports. The retained research calculations currently label a trailing-year amount with the final quarter’s start date. Their original amounts, source dates and attribution remain useful; the conflicting analytical metadata can prevent a legitimate ratio qualification from being verified.

## Exact retained evidence

The audit reads `/tmp/goal-stage39-peer-product/research-replay-payload.json`, SHA256 `dcc64886bd0186d3236e8ce172c08285a91c7f978b3a399bbfaf6f94827614ab`. This is the real `_peer_analysis` composition over explicitly bound, previously retained Ford and Gold.com statement books: eight quarters and three annual periods. It is not a fresh publisher observation or the live peer route’s five-annual-period population.

All **1,133 source/normalized observations** match the corresponding capture-03 cell fields and embedded source payloads. All **946 analytics calculations** recompute from their immediate original inputs. This arithmetic check does not claim every normalized statement derivation has been independently re-audited. Input files remain unchanged:

| Original retained book | SHA256 |
|---|---|
| `/tmp/goal-stage38-product/capture-03/F/financials.json` | `a562ca4b3f4830a8861cbfda81de03ec5d78286cb7c56566e2d478477907d7c6` |
| `/tmp/goal-stage38-product/capture-03/GOLD/financials.json` | `658fa20bc05b8d352ec5a84ac248ff8d084ac2c93f2a7722d675e6aea331c2ba` |

**Gold.com witness:** D825 `net_income_ttm` is USD **80,508,000**, with unchanged parent-attributable inputs:

| Input | Actual duration | USD | Accession |
|---|---|---:|---|
| F698, Q4 FY2025 | 2025-04-01–2025-06-30 | 10,324,000 | 0001193125-25-200462 |
| F699, Q1 FY2026 | 2025-07-01–2025-09-30 | -939,000 | 0001193125-25-272399 |
| F700, Q2 FY2026 | 2025-10-01–2025-12-31 | 11,636,000 | 0001193125-26-041321 |
| F701, Q3 FY2026 | 2026-01-01–2026-03-31 | 59,487,000 | 0001193125-26-215252 |

F698 retains the annual-minus-three-quarters original graph: 17,320,000 − 8,984,000 − 6,558,000 − (−8,546,000) = 10,324,000. Its fiscal-quarter duration must not be replaced by the annual source’s earlier start.

D825 records `start='2026-01-01'`; its complete trailing duration begins **2025-04-01**. Its formula names F698→F701 chronologically, but `inputs` stores F701→F698. D883 ROE retains the same incorrect quarter start while correctly computing **0.10800151321243733** from D825 and parent equity of USD 847,316,000 at March 31, 2026 (F857), and USD 643,552,000 at March 31, 2025 (F853, accession 0000950170-25-069268). Its earnings duration also begins April 1, 2025.

## Bounded extent and cause

| Retained analytical class | Checked | Confirmed metadata mismatch |
|---|---:|---:|
| TTM roots | 107: Ford 57, Gold.com 50 | All 107 start at the final quarter |
| Direct four-quarter TTM sums | 92 | All 92 input orders disagree with chronological formulas |
| Combined TTM roots | 15 | All 15 inherit the shortened duration |
| ROE roots | 10 | Five quarterly roots: Ford 1, Gold.com 4 |
| Annual ROE controls | 5 | None |

[The generic `_fact` constructor](../../fa/analytics.py) copies the selected column’s `start`. `ttm_facts` passes its final-quarter label and obtains newest-first `trailing_labels`, without overriding the duration. `returns_and_credit_facts` repeats that column-based start for TTM-dependent ROE. [The citation serializer](../../fa/graph.py) faithfully exports the incorrect analytical start. [FinancialValueBuilder](../../api/services/financial_values.py) separately constructs chronological flows with `trailing_year_start` and passes that start into its ROE; its correct Company Metrics point does not repair the research payload.

A further **66 non-TTM roots depend on these TTM nodes**, including the five diagnosed ROE roots. The remaining 61 are a review inventory, not 61 additional proven defects: some stock/flow measures legitimately use an as-of presentation and require formula-specific decisions.

The current pure frontend `earningsMeaning` check rejects the retained D883 graph for both omitted USD in legacy embedded originals and the inconsistent period bracket. A diagnostic copy applying only documented missing-field inheritance leaves the period warning; correcting only D825/D883 starts in that copy removes it. These copies were never persisted. This is function-level evidence, not browser acceptance, and the source-shape warning is a separate consumer boundary.

## Next bounded repair and acceptance

1. Add a validated trailing-window representation in `fa/analytics.py`: use the four already-selected normalized flow quarters, actual consecutive dates, compatible units/scope and chronological inputs/formula. Preserve source IDs, observations, fiscal labels and computed amounts. Never derive the start from fiscal-year labels, subtract a fixed year, or take the earliest cumulative original leaf.
2. Allow duration-aware callers to supply `_fact`’s start. Propagate the verified window through the fifteen combined TTM roots and quarterly ROE, retaining the two equity instant dates. Keep annual controls and unrelated as-of calculations unchanged. Review the 61 other dependencies explicitly before claiming the wider financial gate passed.
3. Add behavioral checks for the exact D825/D883 equivalents, all 107 TTM/five quarterly ROE cases, noncalendar and 52/53-week years, missing/overlapping/gapped quarters, mixed units/attribution, unknown starts, and altered equity brackets. Unsupported windows must remain unavailable with useful originals retained. Protect all 1,133 original fields and 946 amounts; test graph closure/order and citation serialization.
4. Verify the report, source inspection, saved answer/investigation and readable/portable exports retain the correct duration and exact versions. Keep legacy saved records immutable and truthfully qualified. Add a real desktop/phone consumer journey after the repair; do not weaken source admission to hide conflicting dates.

Evidence and reproducible read-only scripts: `/tmp/goal-stage39-peer-ttm-period-audit/` contains `summary.json`, every TTM/ROE observation, the dependency inventory, original witnesses, `audit.py`, `frontend-check.json` and its isolated harness. Code/input hashes bind the observation. No database, network, provider, embedding or model calls; no inference about other issuers, new coverage, deployment or comparative product superiority. Standing local repair authority needs no source spend; any new ingestion remains separately gated.
