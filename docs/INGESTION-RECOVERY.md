# Ingestion coverage audit and recovery plan

**September 8, 2026 — historical selection prepared locally:** the one-filing
operator now supports explicit `--allow-historical` selection for an exact audited
original 10-K/10-Q. The default remains latest-only. Each new plan binds the
selection policy and current latest-registration status; older preview IDs need
regeneration. Source, snapshot, indexing, retry and spending checks still apply
under pre-claim review. The combined focused suite passes 118 cases, including
39 independent historical-selection cases. No HPE recovery has executed. The
[three-source HPE preparation](research-benchmark/HPE-RECOVERY-PREPARED-2026-09-08.md)
records exact workload, a combined USD 0.008 ceiling and outstanding authority.

**Current pilot status — September 7, 2026, 15:37 UTC:** the newly authorized
single-filing LULU retry succeeded using the local `.env` credential. An inherited
process key had taken precedence during the first attempt. The retry stored
one document and all 178 approved passages, with one embedding dispatch and a
$0.00119434 reservation within its $0.002 limit. The filing is ingested at 5/5
attempts, with automatic retries disabled. Unrelated filings and existing LULU
facts are unchanged. See the [successful retry result](INGESTION-RECOVERY-result-LULU-retry-2026-09-07.json).
The [first authentication failure](INGESTION-RECOVERY-result-LULU-2026-09-07.json)
remains preserved. Earlier audit counts, failure causes and preparation statuses
below describe their stated checkpoints, not the current retry outcome.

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

The quota guard changes no existing failed rows. The follow-up planner and explicit embedding cap described below are also implemented; none of these changes re-arms exhausted filings or restores quota. Tests use fake providers and databases; no recovery run was performed.

### Read-only manifest command

`scripts/plan_ingestion_recovery.py` selects the latest registered original 10-K and 10-Q per CIK whose status is not ingested. It creates one entry per accession, preserving the status, retry counters, dates, error class, corpus version, and facts/prose availability. It verifies existing cache metadata, exact source URL and SHA-256 without invoking the cache adoption/repair path, then uses the existing parser, fiscal labels, splitter, headers and tokenizer to count embedding input tokens. Missing, oversized, corrupt, or unparsed sources have explicit unavailable token counts; a partial count never becomes a complete total.

For a fresh read-only audit artifact:

```sh
.venv/bin/python scripts/plan_ingestion_recovery.py \
  --audit-id YOUR_AUDIT_ID \
  --output /tmp/YOUR_NEW_MANIFEST.json
```

The command opens a read-only database transaction and reads existing cache files. It does not construct an SEC client, call a provider, claim a filing, or change database/cache content. `--tokenize-limit N` bounds local parsing and marks the remaining counts unavailable; the default parses all selected files. `--max-cache-bytes` defaults to 64 MiB per source. Existing output artifacts are never overwritten. Each manifest and entry has a content hash; the manifest binds the source snapshots and parser/splitter configuration. It explicitly records `execution_authorized=false`; this is an audit artifact, not a runnable retry manifest.

The completed [September 7 manifest](INGESTION-RECOVERY-latest-2026-09-07.json), generated at 09:52 UTC, verified and parsed **all 339 cached sources** with no unavailable counts. It contains **34,250,908 exact planned embedding input tokens in 105,405 chunks**: 10,996,885 tokens across 171 quarterly reports and 23,254,023 across 168 annual reports. Its manifest identity is `9e6ac1c896fe6f030ea19dece9c56d9e909245b878358f28bb9ed8f95dba6b3c`. These counts supersede the proxy workload estimate for this specific latest-report scope; the all-history estimate remains approximate.

A concrete small pilot candidate is LULU's September 3, 2026 10-Q, accession `0001397187-26-000127`: **59,717 embedding tokens and 178 chunks**, currently at 3/3 attempts. HPE's September 3 10-Q, accession `0001645590-26-000080`, has **84,095 tokens and 257 chunks**, also at 3/3. Selecting a candidate and counting its inputs does not authorize spending or reset either filing.

### Explicit ingestion spending cap

`IngestionBudget` reserves exact embedding input tokens and their Decimal-priced USD amount before dispatch. Reservations remain consumed after uncertain failures. A token or dollar overflow blocks the call and stops the batch. The direct filing path also checks that the actual provider identifies the priced model and has SDK retries disabled, so hidden retry calls cannot bypass the reservation. Unknown models/tokenizers, missing prices, nonpositive/nonfinite amounts, or a mismatched priced model fail closed. Supported counters currently cover `text-embedding-3-small` and `text-embedding-3-large` only.

| Operator configuration | Default | Meaning |
| --- | --- | --- |
| `INGEST_MAX_INPUT_TOKENS` | 0, disabled | Maximum cumulative embedding input tokens |
| `INGEST_MAX_USD` | 0, disabled | Maximum cumulative USD reservation |
| `INGEST_EMBEDDING_USD_PER_MILLION` | 0, unconfigured | Explicit operator-verified input price |
| `INGEST_EMBEDDING_MODEL` | Empty | Exact model priced; must equal `EMBED_MODEL` |

The ticker, S&P batch and watcher CLIs alternatively accept a complete set of `--max-embedding-tokens`, `--max-embedding-usd`, `--embedding-usd-per-million`, and `--embedding-model`. They do not mix partial CLI overrides with a prior configured price. One S&P process shares one budget across all selected companies; one polling watcher process shares one budget across jobs and passes. One app ingestion click receives one configured budget. These are explicit run/click caps, not an account-wide or daily ledger, and restarting a process creates a new allowance that needs its own authorization.

Without a complete valid configuration, the runtime reports `can_ingest=false` plus `ingest_unavailable_reason`; the ingestion route returns the prerequisite before starting work. A configured cap is not permission to retry the historical backlog. Direct `ingest_ticker` and `ingest_filing` calls require an explicit budget object. A budget rejection after a filing has been claimed records a non-retryable budget failure and releases that claim; it does not automatically re-arm that filing.

**This cap covers embedding input only.** The watcher refuses pending or newly discovered Tier 2 generation unless its separate generation allowance is configured. The cap does not authorize answer generation, extraction, re-embedding a successful corpus, or unreviewed recovery accessions. Operator verification of current pricing/quota and an audited selected-accession re-arm action are still required before paid recovery.

### Optional, separate Tier 2 generation allowance

Tier 2 extraction now accepts its own `Tier2GenerationBudget`; its prices and limits are independent of the embedding allowance. All new generation settings default to empty or zero, which leaves extraction disabled. Partially configured allowances fail before watcher database work. Direct extraction requires an explicit allowance when source chunks exist; an empty source corpus returns without constructing a model.

| Setting | Required value when enabling extraction |
| --- | --- |
| `TIER2_BUDGET_MODEL` | Exact priced model, matching `FAST_MODEL`; currently `gpt-5.4-mini` or `gpt-5.4` |
| `TIER2_BUDGET_MAX_INPUT_TOKENS` | Positive cumulative conservative input allowance for the run |
| `TIER2_BUDGET_MAX_CALLS` | Positive maximum number of extraction calls for the run |
| `TIER2_BUDGET_MAX_USD` | Positive cumulative generation spending ceiling for the run |
| `TIER2_BUDGET_INPUT_USD_PER_MILLION` | Positive, operator-verified input price for that exact model |
| `TIER2_BUDGET_OUTPUT_USD_PER_MILLION` | Positive, operator-verified output price for that exact model |
| `TIER2_MAX_OUTPUT_TOKENS` | Positive per-call output cap, including reasoning; the existing default is 8,000 |

Before each extraction call, the allowance reserves the UTF-8 byte length of the serialized text messages, full extraction function schema, model and request controls, plus 4,096 tokens of framing headroom. This is a deliberately conservative **input allowance**, not an exact tokenizer count or a report of provider-billed usage. It supports only the stated text-only OpenAI model class, with one extraction tool and system/user text messages. It does not price images, audio, arbitrary tools, vendors, or unspecified future models. Operator pricing must cover the applicable endpoint and service tier; discounts are not assumed.

The USD reservation is `(input allowance × input price + full per-call output cap × output price) / 1,000,000`, using decimal arithmetic. The input, call and USD ceilings are checked before dispatch. SDK retries are disabled. Timeouts, parser failures and unused output do not refund reservations, because prior dispatched work may have been charged. The watcher shares one generation allowance across jobs and polling passes and stops on exhaustion before claiming another job. Existing source validation, transactions and extraction checkpoints still apply; a stopped owned job remains visible for operator review, and other jobs retain their attempts. Restarting the watcher creates a new allowance and therefore requires its own approved scope. This is not a durable account-wide ledger.

The app's direct ingestion action remains embedding-only; its `can_ingest` prerequisite does not authorize Tier 2 extraction. No generation allowance was enabled and no model calls were made while implementing or testing these controls. Tests use simulated extractors and cover configured execution, schema-inclusive reservations, failures without refunds, and reuse across jobs and passes.

### Exact-accession pilot executor — implemented, not executed

The code-only follow-up adds `scripts/recover_ingestion.py`, `fa/ingestion_recovery.py`, and the **unapplied, staged optional** migration `sql/optional/016_ingestion_recovery_runs.sql`. The optional directory is excluded from the existing core migration loader and readiness checks, so ordinary live read features remain available. During a separately approved recovery setup, promote this file into `sql/` and apply it through the existing checksum-tracked migration procedure; neither the preview nor executor performs that step. No recovery attempt, migration, provider request, or retry-state change was performed while building it. The existing audit manifest remains read-only evidence, not authorization to spend.

The command defaults to a read-only preview. It selects exactly one original failed 10-K/10-Q by its audited entry hash and checks the supplied manifest hash, current filing and company-coverage snapshot, latest registered exact form, absence of existing documents/chunks, embedding model/dimensions, parser/splitter configuration, source metadata/checksum, and exact header-inclusive token count. It reuses the existing parser and chunker. Missing or changed sources fail closed. It does not construct a provider, refresh SEC submissions/facts, download source text, or schedule Tier 2 work.

All four embedding-budget arguments must be explicitly supplied; the pilot never falls back to environment limits. Use reviewed values in place of these placeholders:

```sh
.venv/bin/python scripts/recover_ingestion.py \
  --manifest /path/to/reviewed-manifest.json \
  --manifest-id APPROVED_MANIFEST_HASH \
  --entry-id APPROVED_ENTRY_HASH \
  --embedding-model APPROVED_EXISTING_CORPUS_MODEL \
  --embedding-usd-per-million VERIFIED_INPUT_PRICE \
  --max-embedding-tokens APPROVED_TOKEN_LIMIT \
  --max-embedding-usd APPROVED_USD_LIMIT
```

The preview prints a `plan_id` binding that one filing snapshot, source bytes, actual embedding payload hash, chunk/token counts, model, price and caps. Quota availability and current prices still require operator verification; the tool does not invent either. Its cost is a reservation calculated using the explicitly supplied rate, not a settled provider bill.

Only after separate approval and separate application of the reviewed ledger migration may an operator repeat the same preview arguments with `--execute`, its exact `--plan-id`, a unique `--approval-id`, and a descriptive `--reason`. The executor acquires the existing accession advisory lock and revalidates the preview under a row lock. It then records the complete original filing row, including prior failure/attempt history, and uses the existing claim function. It preserves `attempt_count` and raises only the selected ceiling to `max(old maximum, attempt_count + 1)`. The claim atomically sets `retryable=false`, preventing a normal worker from resuming a crashed pilot outside its allowance.

The exact verified cached text is held in memory for the existing `ingest_filing` transaction. Immediately before embeddings, the executor checks the complete payload hash/count again and durably records the full reservation. SDK retries are disabled; a second embedding dispatch is refused. Successful document/chunk storage uses the existing integrity checks and corpus transaction. A failed attempt remains stopped; quota exhaustion exits with `insufficient_quota`. Neither the approval ID nor the same audited entry can dispatch twice, including after a timeout or uncertain commit. Reservations are not refunded.

The ledger distinguishes `claimed`, `reserved`, `succeeded` and `failed`. A crash after a reservation leaves an intentionally non-replayable record. A connection error may arrive after corpus storage commits. Before recording any ingestion failure, the executor checks durable filing/document/chunk state; only a confirmed still-processing row with no stored material is marked failed. Already indexed, partially stored, or unreadable state returns an `uncertain` outcome with an unsuccessful exit, preserving its existing claim/reservation for review. If the final ledger update fails after a successful corpus transaction, the filing likewise stays ingested and the ledger remains uncertain. An operator must reconcile that record with actual filing/documents/chunks and provider usage; the executor does not relabel successful text or infer that an uncertain call was free. A later attempt requires a fresh audit of the changed retry state and a new explicit approval. This pilot command has no batch or automatic re-arm mode.

### Prepared LULU pilot — September 7, 2026; no execution authorization

The [saved read-only preview](INGESTION-RECOVERY-pilot-LULU-2026-09-07.json)
successfully revalidated LULU's cached September 3, 2026 10-Q, accession
`0001397187-26-000127`, against the live read-only filing snapshot and original
manifest. It contains 178 chunks and exactly 59,717 header-inclusive embedding
input tokens. Source bytes, parser/splitter settings and the final payload hash
matched. No provider was constructed, no embeddings dispatched and no database
rows or retry settings changed.

The official [text-embedding-3-small model page](https://developers.openai.com/api/docs/models/text-embedding-3-small),
checked September 7, 2026, lists $0.02 per million input tokens. At that supplied
rate, this preview reserves **$0.00119434 USD** if dispatched. The proposed hard
limits are **59,717 tokens and $0.002 USD**, for this one embedding dispatch,
with automatic retries disabled. The full 339-filing audited payload would
arithmetically cost $0.68501816 at that rate, but it is outside this pilot and
has neither an execution plan nor approval. These figures exclude generation,
other services and tax and are not provider-billed usage.

The preview plan ID is
`b03e799701fff59b57c87b8bc43ae36b5cf9f04d0d734a2730a43d5eda36c04a`.
Its budget fields describe a proposed limit, not permission to spend. Current
account credit and rate-limit eligibility remain unverified; the old quota
failure does not establish current access. The optional recovery-ledger migration
is still unapplied. Separate approval must cover that setup and this one filing
before execution. Revalidate the exact plan immediately before any approved run;
a changed snapshot, source or configuration requires a new reviewable preview.

### Authorized LULU attempt — September 7, 2026; stopped on authentication

The user explicitly approved the reviewed pilot after being shown its one-filing
scope, $0.002 USD ceiling and recovery-ledger setup. A fresh read-only preparation
matched the saved preview exactly, including plan ID, source and payload hashes,
178 chunks and 59,717 input tokens. The optional ledger migration was applied at
14:51:42 UTC and recorded as `optional/016_ingestion_recovery_runs.sql` in the
database migration ledger with its original checksum. No other migration was
applied, and setup did not re-arm any filing.

Recovery ID `lulu-pilot-20260907-145142` durably reserved its one dispatch at
14:52:00 UTC and finished as `failed` at 14:52:01 UTC with `AuthenticationError`.
The reserved amount is **$0.00119434 USD**, within the approved $0.002 cap.
This is a retained reservation, not a claim of actual provider billing; settled
cost is unavailable. No successful embedding response was received and no retry
was made or scheduled. The full [sanitized execution and verification record](INGESTION-RECOVERY-result-LULU-2026-09-07.json)
contains the applied migration checksum, reservation and terminal state.

Read-only post-run verification found zero documents and zero chunks for this
accession. Total filing/document/chunk/fact counts were unchanged, a fingerprint
of every unrelated filing row matched the baseline, and the fingerprint of
LULU's existing fact rows was unchanged. The selected filing alone now records
attempt 4 of 4, `retryable=false`, no next retry, and the authentication failure.
The ledger preserves its original row and records zero chunks written.

Next: correct the configured OpenAI API credential/access without putting a key
in chat or committed files. The current settings load `OPENAI_API_KEY` from the
process environment or local `.env`. Prepare a new read-only manifest for the
changed attempt state and review a fresh plan before a separately approved
attempt. Do not replay the used approval ID or old audited entry, reset the
backlog, or assume that fixing credentials authorizes more filings.

### Authorized LULU retry — September 7, 2026; succeeded

The user explicitly requested a retry using `OPENAI_API_KEY` from the local
`.env`. A private presence/equality check found that the inherited process key
was different and took precedence under the existing dotenv loading rules.
Selecting the local key before importing settings resolved authentication; an
OpenAI model-metadata request confirmed access to `text-embedding-3-small`.
No credential contents or identifying key fragments were printed or retained.

A fresh read-only one-accession manifest and preview bound the current failed
4/4 state. The source fingerprint, exact embedding payload, parser/splitter
settings, 178 passages and 59,717 input tokens matched the originally reviewed
workload. The new plan is
`14fa3e116222c5c22941cd18079e25d21803f0d15fe22526447f5aebdcb7ebe6`.
The previously used manifest entry and recovery ID were not replayed.

Recovery `lulu-retry-20260907-envkey` claimed at 15:36:19 UTC, reserved at
15:36:20 UTC and succeeded at 15:36:37 UTC. It made one embedding dispatch,
reserved $0.00119434 within the $0.002 cap and stored one document with 178
passages. Settled provider billing was not retrieved. No further migration,
backlog reset, fact refresh, Tier 2 extraction or generated answer ran.

Post-run checks confirm attempt 5/5, `status=ingested`, `retryable=false`, no
next retry and a successful durable ledger. Each of the 178 vectors has 1,536
finite values and a nonzero norm; stored headers and passage text reproduce the exact
approved payload hash and token count. The document and every passage share
corpus version 13022, the exact company/form/filing/report dates, and the cached
SEC source fingerprint. Total changes are one document and 178 chunks; total
filing/fact counts, unrelated filing fingerprints and LULU fact fingerprints
are unchanged.

The exact Reader opens an integrity-checked full source; quarterly passage
search returns results from this accession. The current-quarter revenue of
2,415,631,000 USD matches the filing's 2,415,631 thousand-dollar table cell and
its May 4–August 2, 2026 reporting period. UI checking also uncovered an existing
all-form search timeout and a fiscal-year naming error: the company calls the
quarter Q2 FY2026, while Financials labels it Q2 2027. These are separate app
correctness findings, not failed ingestion or altered financial facts. Their
follow-up status is recorded in the full-workspace handoff.

The [fresh manifest](INGESTION-RECOVERY-manifest-LULU-retry-2026-09-07.json),
[reviewed preview](INGESTION-RECOVERY-pilot-LULU-retry-2026-09-07.json) and
[successful result](INGESTION-RECOVERY-result-LULU-retry-2026-09-07.json) preserve
the new execution evidence. The local live preview now explicitly loads the
local file's API credential; no global dotenv precedence or credential file
was changed. Broader recovery and paid generation still need their own concrete
scope and authorization.

## Recovery sequence — single-filing pilot recovered; broader work pending

1. **Prepare controls without spending.** Generate and review the read-only manifest and single-entry preview above, including source gaps and exact token counts. The cap, quota stop, durable pilot executor and atomic retry guard are implemented and tested with fake providers/storage. The approved ledger migration is applied; the single-filing pilot also has real execution evidence.
2. **Choose a small explicit scope.** Start with one cached latest 10-K or 10-Q for a company with facts but no prose. Then consider the 339 latest failed reports across 172 companies. Review the manifest before any provider dispatch. Separate historical filings, amendments, skipped exhibits, and Tier 2 extraction into later scopes.
3. **Resolve provider access and obtain approval for the concrete pilot.** Record the verified model, price, token allowance, request-rate limit, maximum attempts, and total spend ceiling. An account check is still needed; the September 4 failure ledger cannot establish today's quota. Do not include chat-based extraction in an embedding-only approval.
4. **Re-arm only the approved accession with an audit trail.** The single-entry executor records the original failure/attempt values and approval reference, preserving lifetime attempts and using at most one new allowance. Applying its migration and running `--execute` are separate operator actions after approval. Never reset attempt counts or raise the global limit to revive the backlog.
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

After the successful authorized LULU retry, source-backed fiscal identity was
implemented in `9609acf`, `de1430f` and `df0b9f2`. LULU's recovered report is
Q2 FY2026, not the legacy inferred Q2 FY2027. Existing recovery artifacts,
stored headers, chunks and vectors remain immutable. Future source headers
use verified inline DEI and the manifest now records the fiscal-header
implementation hash. Old previews must not be executed against this changed
payload contract; prepare a fresh scope and preview for any subsequent run.
This correction made no additional paid call. See
[the fiscal identity audit](FISCAL-IDENTITY-2026-09-07.md).

The read-only audit grouped `filings` by status/form/error class/attempt state; checked company-level `EXISTS` queries against `facts`, `chunks`, and ingested/failed filings; selected latest exact-form registrations with `DISTINCT ON (cik, form)`; inspected `ingestion_jobs`; and aggregated `chunks.token_count` per ingested accession. Raw errors were classified in SQL without being printed. Cache presence used the existing SHA-256-of-document-URL naming convention and filesystem metadata only. The bounded tokenizer sample used existing chunk text locally.

Relevant implementation: `fa/ingest.py`, `fa/ingestion_jobs.py`, `fa/ingestion_budget.py`, `fa/ingestion_recovery.py`, `fa/job_queue.py`, `fa/watcher.py`, `fa/edgar_client.py`, `fa/chunking.py`, `fa/embeddings.py`, `fa/model_budget.py`, `api/services/console.py`, and the operator scripts listed above. The manifests and pilot previews are read-only; the executor and its now-applied ledger do not authorize additional recovery or spending beyond the recorded user-approved attempts.
