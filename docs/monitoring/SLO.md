# Service-level objectives

Written 2026-10-15 for phase 8 (PHASE-8-SPEC D8.6). `GET /api/status` reports each objective as a component `{state, measured_at, value, target, detail}`. Its source is `api/routes/status.py` and `fa/alerts/slo.py`. A value that cannot be measured is reported as `unmeasured` and is never estimated. A missing or timezone-free time, or a negative duration, counts as unmeasured, under the same rule as DECISIONS-v1.2 §4.

These are **targets**. No production measurement exists yet. Production numbers need gate G9 (deploy, and run discovery and evaluation in production) and, for availability, gate G10 (an external uptime probe).

## Objectives

| Objective | Target | Measurement source | Window | Error budget | Status component |
|---|---|---|---|---|---|
| 8-K corpus freshness | p95 ≤ 60 min from SEC acceptance to completed ingestion | `filings.acceptance_datetime` → `filings.ingested_at`, via `fa.operations.freshness_snapshot` | 30 days, at most 200 most recent ingested filings | 5% of measured 8-Ks may exceed 60 min | `freshness_8k` |
| 10-Q and 10-K corpus freshness | p95 ≤ 24 h, same measure | same | same | 5% of measured periodic reports may exceed 24 h | `freshness_periodic` |
| Alert creation | p95 ≤ 10 min from SEC acceptance to `alert_events.created_at`, with the 60 s current-filings feed | `alert_events.accepted_at` → `created_at` | 24 h rolling (status); any window (`scripts/alert_delivery_report.py`) | 5% of measured events may exceed 10 min | `alert_creation` |
| Alert display | p95 ≤ 2 min from `created_at` to first `shown_at`, while an inbox or the desktop app is open | `alert_events.created_at` → `shown_at`, recorded by `POST /api/alerts/events/{id}/shown` (channel `web` or `os`) | 24 h rolling | 5% of shown events may exceed 2 min. Events never shown are counted in `not_shown`, not as breaches, because nobody had the app open | `alert_display` |
| Alert evaluator liveness | the last finished run is < 5 min old, and the oldest unevaluated discovered filing is < 5 min old | `alert_runs.finished_at`, `alert_cursors` (`discovered_seq`) and `discovered_filings`, all against the work database's clock | instantaneous | breaches are reported, with no budget | `alert_evaluator`, `alert_cursor_lag` |
| Watcher liveness | the last finished watcher run is ≤ 30 min old (two 900 s polls) | `watcher_runs.finished_at` | instantaneous | none | `watcher` |
| Answer capacity | at least 1 free answer slot | `fa.pipeline._answer_slots` against `ANSWER_MAX_CONCURRENCY`, read only once the answer backend is loaded in the process | instantaneous | the `saturated` state is reported | `answer_capacity` |
| API availability | 99.5% per calendar month | **External uptime probe only (G10).** The API cannot measure its own downtime | calendar month | 3 h 39 min per 31-day month | `api_availability` stays `unmeasured` until G10 |

`database` (a ping of the corpus database) and `api` (this response was served) are reported as context. They have no separate objective.

## States

| State | Meaning |
|---|---|
| `ok` | measured and within target |
| `breached` | measured and outside target |
| `saturated` | answer capacity is exhausted at this moment |
| `unavailable` | the source could not be read (database down, tables not migrated) |
| `unmeasured` | nothing measurable exists in the window, or the measure needs an external source |

`overall` is `degraded` when any component is `breached`, `saturated` or `unavailable`. `unmeasured` never counts as a pass or a failure. The page states it as it is.

## Delivery measurement (M4)

The alert delivery path has four timestamps:

1. SEC acceptance: the feed `<updated>` time or submissions `acceptanceDateTime`, which agree to the second (verified 2026-10-15 in S8-SERVER-REPORT).
2. `discovered_filings.discovered_at`: first sight by either discovery source.
3. `alert_events.created_at`: the evaluator's insert.
4. `alert_events.shown_at`: the first render in the web inbox, or the desktop OS notification.

Report them with:

```bash
WORK_DATABASE_URL=… python scripts/alert_delivery_report.py --from 2026-10-15T13:30Z --to 2026-10-15T20:00Z
```

The report gives p50, p95 and max minutes by form group for each stage, with measured and unmeasured counts. Discovery is counted once per filing; the other stages are counted per event.

## Cost per user

`scripts/cost_report.py --from --to [--json]` reports these per research account per day:
- answer questions, tokens and USD (`session_usage` joined through `work_owner_payers`);
- alert SEC requests and evaluation milliseconds, shared by each owner's active rules in each run;
- characters of saved records.

Payers with no linked account are one "no research account" group. This is operator reporting, not an SLO.
