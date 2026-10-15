# Effort-and-cost measurement sheet v1 (goal item 14)

Written 2026-10-15. **Planned; contains no timings.** Only people following [the manual-baseline protocol v1](../baseline/MANUAL-BASELINE-PROTOCOL-v1.md) may fill it. An agent must never supply, estimate or back-fill a timing. Automated test durations, benchmark-runner `elapsed_seconds` and generation latency alone are never client effort.

This sheet adds two things to the protocol's per-run record (`eval/manual_baseline_template.csv`, unchanged): a **paired** row per task that compares manual and product effort by stage, and a **cost ledger** with the seven cost categories goal item 14 names.

Templates: [`effort-pairs-v1.csv`](effort-pairs-v1.csv) and [`cost-ledger-v1.csv`](cost-ledger-v1.csv) (headers only).

## 1. Stages

Goal item 14 names four stages; the protocol records nine phases. The sheet sums phases into stages so nothing is lost:

| Stage (goal item 14) | Protocol phases summed | Notes |
|---|---|---|
| Evidence collection | setup + collection + reading | Reading to understand drivers counts as collection of evidence |
| Verification | verification | Re-checking values, periods, units, locations, recomputation |
| Correction | correction | From finding an error to entering the fix, including re-collection |
| Deliverable assembly | writing + export + review | Memo, tables, evidence list, versions, export, final read-through |
| Waiting (product only) | generation_wait | Kept inside product completion time and also shown on its own |

Total per run = sum of stages = `end − start − interruptions` (the protocol's reconciliation rule, within one minute).

## 2. Paired comparison

One row per (task, performer pair). The two-performer crossover in protocol §2.1 gives each task a manual run and a product run by different performers with comparable profiles; the row links both run records.

| Column | Meaning |
|---|---|
| `pair_id`, `task_id`, `task_set_version`, `audience` | Identity; task ids from graded-tasks-v1 or the bounded Gold/HPE tasks |
| `manual_run_id`, `product_run_id` | Rows in `manual_baseline_template.csv` |
| `manual_{collection,verification,correction,assembly}_seconds` | Stage sums for the manual run |
| `product_{collection,verification,correction,assembly,wait}_seconds` | Stage sums for the product run |
| `manual_total_seconds`, `product_total_seconds` | Totals per the protocol (product includes waits) |
| `manual_correct`, `product_correct`, `manual_useful`, `product_useful` | From independent grading of each deliverable ([GRADING-PROTOCOL](GRADING-PROTOCOL.md)); the reduction counts only when product correctness is not lower |
| `manual_outcome`, `product_outcome` | completed / abandoned / failed, with phase of abandonment |
| `conditions` | Device, network, cache state, corpus version, model configuration, issuer familiarity |
| `notes` | Deviations, incidents |

## 3. How the 50% target is evaluated

1. Choose tasks and pairs **before** timing (proposed: Gold and HPE first, then 10 tasks per audience).
2. For each audience group and overall, compute the median of `manual_total_seconds` and of `product_total_seconds` over completed pairs, and the median of per-pair ratios `product / manual`.
3. The target is met when the product median is at most 50% of the manual median **and** the product's correct-and-useful rate on those tasks is not lower than the manual rate (goal item 14: "without reduced correctness").
4. Report variability (interquartile range and min/max of ratios), every abandoned or failed run in either condition, and results by audience. Do not drop slow pairs.
5. Report stage medians too, so a saving in collection is not hidden by a cost in verification.

## 4. Cost categories

Goal item 14 requires these to be accounted for separately. Each entry in the ledger has a category, amount, unit, basis (measured / quoted / estimated / unknown), date and source.

| Category | Manual condition | Product condition |
|---|---|---|
| Setup | Tool installs, templates, account creation (time) | Account creation, configuration, first-run setup (time) |
| Learning | Time to learn EDGAR full-text search and spreadsheet conventions, if not already known | Time until the performer can complete a practice task unaided (separate practice task, never a benchmark task) |
| Source access | EDGAR is free; any paid data used | Corpus ingestion and embeddings (see COST-MODEL), market-data feeds if used |
| Subscriptions | Spreadsheet or data subscriptions actually used | Product price per seat (user decision E7) and any third-party subscription it needs |
| Generation | none | Model spend per task, measured from the run (`product_cost_usd` in the protocol template; `queries.cost_usd`) |
| Review | Reviewer time on the deliverable (not grader time) | Same |
| Maintenance | Keeping templates and models current per period | Corpus refresh, ingestion retries, infrastructure share (see COST-MODEL §3) |

Person time converts to money only with a stated hourly rate per audience, chosen and dated by the user; otherwise report time.

## 5. What may be claimed

"Median completion time fell by X% (IQR …) for N paired tasks in audience A, with correctness not lower, under conditions C, on date D." Nothing broader, and nothing from fewer than the predeclared pairs.
