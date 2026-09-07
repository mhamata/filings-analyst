# Ingestion coverage audit and recovery plan

Audit date: **2026-09-07**, finalized at **09:23 UTC**. Scope: the existing local Postgres corpus and local SEC cache. All database queries ran in read-only transactions. No retries, ingestion, model calls, cache repair, database changes, or credential/billing checks were performed.

**The corpus contains financial facts for 501 companies, but searchable filing text for only 331.** The principal recovery blocker is exhausted embedding-provider quota, not missing SEC facts. Existing facts and successful filing text should be preserved. A paid recovery run requires a separately approved, bounded manifest after the controls below exist.

## Observed coverage

Counts refer to companies by CIK and registered filings by accession; they are not a claim of complete S&P 500 or SEC coverage.

| Filing status | Filings | Companies with this status | Filing-date range |
| --- | ---: | ---: | --- |
| Ingested | 11,361 | 331 | 2021-08-30–2026-09-04 |
| Failed | 6,099 | 180 | 2021-08-30–2026-09-03 |
| Skipped | 2,715 | 227 | 2021-09-01–2026-09-02 |
| Total | 20,175 | 501 distinct overall | 2021-08-30–2026-09-04 |

There were no pending or processing filings. Company counts overlap between status rows.

| Company coverage | Companies |
| --- | ---: |
| Facts and indexed prose; no recorded failed filings | 321 |
| Facts and indexed prose; also failed filings | 10 |
| Facts present; no indexed prose or ingested filings | 170 |
| No facts | 0 |

The ten companies with both successful and failed filings are DHI, DOW, DTE, F, GS, META, MSFT, MU, TRV, and TSLA. Some failures are historical gaps even where the latest report is indexed. “No recorded failures” still does not prove complete history: discovery windows and skipped filings also limit coverage.

All 6,099 failed accessions have zero stored documents and chunks. **3,412 of these accessions already have associated structured fact rows.** Ingestion loads company facts independently; the filing-text path embeds before storing documents/chunks. A failed prose index does not establish that a company's financial facts are absent.

### Missing latest annual and quarterly reports

“Latest” here means the newest **registered** filing date per company and exact form, with accession as a stable tie-breaker. Amendments are not substituted for original 10-K/10-Q forms, and the audit did not fetch SEC submissions to test whether discovery is current.

| Latest registered form | Ingested | Failed | Companies with this form registered |
| --- | ---: | ---: | ---: |
| 10-K | 331 | 168 | 499 |
| 10-Q | 329 | 171 | 500 |

These **339 missing latest reports affect 172 companies**. Of the 339 reports, 337 belong to companies with no indexed prose. This is a useful first recovery scope; it is materially smaller than all 6,099 failures.

Recent affected examples include HPE and LULU 10-Q filings dated September 3, KEYS 10-Q dated September 2, JKHY 10-K and MRVL 10-Q dated August 28, and HPQ, HRL, and LOW 10-Q filings dated August 27, 2026.

## Failure categories and retry state

| Cause | Filings | Affected companies | Interpretation |
| --- | ---: | ---: | --- |
| `RateLimitError` with quota-exhaustion details | 5,951 | 179 | All matched `insufficient_quota` or the provider's current-quota exhaustion message; ordinary short backoff does not resolve this |
| `APIConnectionError` | 148 | 97 | Transport failures; the stored class alone cannot identify the failed network hop |

Quota exhaustion accounts for **97.6%** of failed filings. Raw provider error details and credentials are deliberately excluded from this document. The recorded quota attempts occurred September 4, 2026, UTC; connection-failure attempts span September 4–5. Historical failures do not prove the provider account is still out of quota today.

| Failed form | Filings | Affected companies |
| --- | ---: | ---: |
| 10-K | 849 | 177 |
| 10-Q | 2,562 | 179 |
| 10-K/A | 21 | 14 |
| 10-Q/A | 9 | 8 |
| 8-K | 2,658 | 156 |

| Cause | At 3/3 attempts, no next retry | At 1/3 attempts, retry time elapsed |
| --- | ---: | ---: |
| Quota exhaustion | 5,815 | 136 |
| Connection failure | 144 | 4 |
| Total | **5,959** | **140** |

All failed rows still have `retryable=true`, but that flag alone does not make them claimable. The attempt limit prevents the 5,959 exhausted rows from retrying. Restarting the worker does not recover them. The other 140 are currently eligible; restarting ingestion could spend money immediately after account recovery.

The 2,715 skipped filings are all 8-Ks marked `PressReleaseExhibitNotFound`, and none was currently retry-eligible. Treat these as a separate source-discovery issue; do not relabel them as indexed or reset them alongside embedding failures.

The job queue contains 533 succeeded jobs and six dead jobs, with no queued or running jobs. Dead-job categories were `AttributeError` (1), `OpenAIInvalidRequestError` (1), `OpenAIRateLimitError` (1), `TickerIngestionIncomplete` (1), and `ValidationError` (2). Job completion and filing completion are different ledgers; 533 successful jobs do not establish complete filing coverage.

## Available source files and estimated workload

The configured embedding provider is OpenAI, using `text-embedding-3-small` with 1,536 dimensions. No provider call was made to verify account access or remaining quota. Browsing existing financial statements does not require these embedding calls; recovering searchable filing prose does.

All **3,441 failed annual/quarterly primary documents, including amendments**, have a local cache file and metadata sidecar. Together these files occupy **10,937,363,643 bytes**, about 10.94 GB. This is a file-presence inventory, not a checksum or parsing validation. The 8-K path indexes a selected earnings exhibit rather than the primary filing; its exhibit-cache coverage was not inventoried. Do not use primary 8-K presence as evidence that its selected exhibit is cached.

The existing 11,361 ingested filings contain **1,827,338 chunks and 498,662,657 stored body tokens**. The table below uses all successful filings, grouped by form, as a proxy for failed filings.

| Form | Indexed sample filings | Median body tokens per filing | Mean body tokens per filing | 10th–90th percentile per filing |
| --- | ---: | ---: | ---: | ---: |
| 10-K | 1,602 | 107,763 | 119,815 | 70,735–184,463 |
| 10-Q | 4,808 | 44,194 | 51,833 | 24,162–88,359 |
| 10-K/A | 48 | 34,982 | 36,456 | 623–87,545 |
| 10-Q/A | 11 | 35,173 | 33,411 | 679–64,567 |
| 8-K earnings exhibit | 4,892 | 9,726 | 11,323 | 4,348–17,343 |

Stored `chunks.token_count` excludes the contextual header. A reproducible local sample of 4,620 existing chunks (`TABLESAMPLE SYSTEM (0.25) REPEATABLE (20260907)`, capped at 5,000) was tokenized with the existing `cl100k_base` tokenizer, including header and separators. Header overhead was approximately 14.2% for 10-K, 15.2% for 10-Q, 14.3% for 8-K, and 16.5% for 10-K/A. No 10-Q/A chunks occurred in this bounded sample. A **15% planning allowance** is useful, but is not an exact count.

| Proposed scope | Body tokens using form medians | Body tokens using form means | Mean scenario including 15% header allowance |
| --- | ---: | ---: | ---: |
| 339 failed latest 10-K/10-Q reports | 25.7M | 29.0M | **33.3M embedding input tokens** |
| All 6,099 failed filings | 231.6M | 265.7M | **305.5M embedding input tokens** |

Applying each form's 10th and 90th percentiles to the failed counts gives broad size scenarios of roughly **18.4M–53.0M** embedding input tokens for the 339-report scope, and **153.6M–496.2M** for all failures, including the same header allowance. These are workload scenarios, **not confidence intervals or guaranteed bounds**. Failed companies may have different filing lengths, amendment samples are small, cache contents were not re-parsed, and a future splitter version may change chunk counts. The estimates exclude retries, query embeddings, generated answers, and Tier 2 extraction.

Before approving spending, an operator must verify the account/project credentials, model access, available quota, applicable current embedding price, rate limits, and an explicit spend cap. Cost should be calculated from approved token counts and the verified price; this audit makes no exact dollar-cost claim. The configured daily spend guard is disabled. Moreover, direct ingestion does not establish the answer-budget context: merely enabling the answer guard would not establish a reliable ingestion cap.

## Existing operator paths and constraints

| Existing path | What it does | Recovery limitation |
| --- | --- | --- |
| `scripts/ingest_ticker.py --ticker TICKER --since YYYY-MM-DD --limit N` | Discovers filings, refreshes facts, then attempts at most N claimable filings, newest first | No manifest, dry-run token estimate, form filter, or exhausted-attempt recovery option; `--since` controls discovery and does not restrict every already-registered claimable filing |
| `scripts/ingest_sp500.py` | Iterates current membership; optional company/filing limits | Broad scope; `--dry-run` resolves membership, not failed accessions or embedding workload, and may access external directory sources |
| Filing claims in `fa/ingestion_jobs.py` | Advisory lock plus conditional status transition, bounded attempts and backoff | At audit start, quota failures were classified as transient because all rate-limit classes/429s were treated alike; the guard below corrects future classification |
| Queue in `fa/job_queue.py` | Durable idempotency keys, lease ownership and bounded job attempts | Job retry and filing retry budgets are separate; lease recovery does not authorize resetting exhausted filings |
| Watcher in `fa/watcher.py` | Schedules eligible work, recovers selected skipped 8-K jobs, and checkpoints progress | Worker also processes pending Tier 2 extraction, which can incur generation costs beyond embeddings |

The storage path in `fa/ingest.py` validates all embedding vectors before creating/updating a document, then replaces only that document's chunks and marks the filing ingested in one transaction. Preserve this scoped transaction and the existing advisory claims. Do not re-embed successful filings or switch embedding models to avoid quota: a different embedding space would require a coordinated corpus migration.

At audit start, the ticker loop caught a quota error and continued through the remaining claimable filings, consuming their retry opportunities. This explains why a shared outage can leave thousands of unrelated accessions at their attempt limit.

### Guard implemented after the audit, without running ingestion

The bounded follow-up fix introduces `ProviderQuotaExhausted` with provider code `insufficient_quota`. Structured provider error codes and narrow legacy quota messages produce a sanitized, non-transient failure. A claimed filing's failure is recorded and its advisory lock released; subsequent accessions are not claimed. The S&P company batch stops with `stopped_reason=insufficient_quota`, reports attempted versus selected companies, and exits unsuccessfully. The watcher stops before another job, preserves its completed/failed job counts, and exits its polling loop. Ordinary temporary 429 and connection errors keep their bounded retry behavior.

The fix changes no existing failed rows. It does not re-arm exhausted filings, restore quota, create an approved manifest, or impose the still-needed ingestion spending cap. Tests use fake providers and databases; no recovery run was performed.

## Reviewable recovery sequence — proposed, not executed

1. **Prepare controls without spending.** Add an operator-only accession manifest and dry-run output using the existing parser/splitter locally. Validate source URL, cache checksum and parse result without adopting, rewriting or quarantining cache files during the dry run. Report exact chunks/tokens, source gaps, form, failure category, current attempt count, and proposed retry allowance. Add an explicit ingestion token/spend cap and stop-on-quota behavior; test with fake providers.
2. **Choose a small explicit scope.** Start with one cached latest 10-K or 10-Q for a company with facts but no prose. Then consider the 339 latest failed reports across 172 companies. Review the manifest before any provider dispatch. Separate historical filings, amendments, skipped exhibits, and Tier 2 extraction into later scopes.
3. **Resolve provider access and obtain approval for the concrete pilot.** Record the verified model, price, token allowance, request-rate limit, maximum attempts, and total spend ceiling. An account check is still needed; the September 4 failure ledger cannot establish today's quota. Do not include chat-based extraction in an embedding-only approval.
4. **Re-arm selected accessions with an audit trail.** Build a narrowly scoped operator recovery action that records the original failure/attempt values and the recovery reason under a unique manifest/recovery id. Grant only the selected filing a bounded new allowance, consistently honored by both selection and claiming. Preserve lifetime attempt history; never reset all attempt counts to zero or raise the global three-attempt limit to revive the entire backlog. The current CLI does not provide this action.
5. **Execute one approved pilot through existing claim and transaction boundaries.** Use unique idempotency keys and owned leases where a job is used. Verify the manifest identity immediately before claiming. Stop on quota exhaustion, unexpected token usage, invalid vectors, or lost ownership. Use an embedding-only runner so the watcher does not add unapproved Tier 2 work.
6. **Verify before expansion.** Confirm exact accession/company/form/period identity, cache hash, valid chunk count and dimensions, successful final status, unchanged unrelated filings, and matching document/chunk provenance. Read the recovered source in Documents and find a known phrase in Search. Test a numerical fact against its existing structured source without generating an answer. Record actual provider usage/cost and remaining approved budget.
7. **Run only approved capped batches.** Process the reviewed latest-report manifest first, reconcile both filing and job outcomes, and recompute facts/prose/latest-form coverage after each batch. Leave failed/skipped records visible. Expand to historical gaps only after reviewing the next manifest and remaining budget.

## UI coverage and source-count findings

These are the behaviors found during the audit. During follow-up, the console was updated by the coordinating build to expose structured facts independently of prose availability and label the indexed-file span explicitly; the chart caption now uses its actual displayed points. The source-count correction below was also implemented and tested. Remaining completeness indicators are recommendations, not claims of implemented coverage.

| Location | Behavior found | Bounded correction |
| --- | --- | --- |
| `web/src/features/console/Console.tsx` | Both financial requests and financial cards require `company.ingested`, which means facts plus some prose. For the 170 facts-only companies, the console says the company is “not in the facts store yet” and hides existing facts | Expose facts availability separately from prose readiness; let the console show structured facts while explaining that filing-text search is pending |
| Console header and `fa/pipeline.py:ingested_coverage` | “Ingested” and “N years of history” summarize any successful filing and the oldest-to-newest span; internal gaps and latest failed forms are invisible | Label the count as indexed filings and the dates as a span; show failed/skipped counts and latest annual/quarterly status separately |
| `web/src/features/console/TrendChart.tsx` | The XBRL chart caption uses years from indexed prose filings | Derive displayed fact-series coverage from actual points/periods; show prose span separately |
| `Navigator.tsx` and `features/symbols/SymbolSearch.tsx` | “Indexed” means at least one ingested filing plus chunks and facts, not complete history | Keep availability and completeness distinct in the tooltip/status detail |
| `scripts/watch_ingestion_progress.py` | “Companies in corpus” counts registered companies; 501 can be misread as all indexed | Report registered, facts available, any indexed prose, facts-only, and missing latest reports separately |
| `fa/present/citations.py:sources_count` | Counts every citation as a passage and every missing accession as a separate filing | Count evidence by actual kind and filings by distinct nonempty accession; do not describe calculations as filed passages |

The original source-count defect was reproduced offline: one structured fact produced “1 passage from 1 filing”; one derived calculation with no accession also produced “1 passage from 1 filing”. The corrected count now distinguishes evidence kinds, for example “1 passage · 2 facts · 1 calculation · 2 known filings”, and omits a filing count when there are no known accession identities. Its shared rendering fixture was refreshed. Citation counts describe evidence shown for an answer and must not imply corpus completeness.

The new Documents/Search surfaces already distinguish cached source text from indexed passages and warn when coverage may be incomplete. Preserve that distinction when adding recovery progress.

## Audit references and reproducibility

The read-only audit grouped `filings` by status/form/error class/attempt state; checked company-level `EXISTS` queries against `facts`, `chunks`, and ingested/failed filings; selected latest exact-form registrations with `DISTINCT ON (cik, form)`; inspected `ingestion_jobs`; and aggregated `chunks.token_count` per ingested accession. Raw errors were classified in SQL without being printed. Cache presence used the existing SHA-256-of-document-URL naming convention and filesystem metadata only. The bounded tokenizer sample used existing chunk text locally.

Relevant implementation: `fa/ingest.py`, `fa/ingestion_jobs.py`, `fa/job_queue.py`, `fa/watcher.py`, `fa/edgar_client.py`, `fa/chunking.py`, `fa/embeddings.py`, `fa/model_budget.py`, `api/services/console.py`, and the operator scripts listed above. No recovery execution or new recovery CLI is implied by this document.
