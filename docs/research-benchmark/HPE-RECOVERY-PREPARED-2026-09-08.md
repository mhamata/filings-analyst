# Prepared HPE filing recovery

**September 8, 2026, 07:58 UTC — prepared, not authorized or executed.**
An institutional analyst's HPE investigation needs the latest quarter, its
incorporated earlier-quarter risk disclosure and the annual report. These three
originals are already cached and verified, but none is searchable in the local
product. Recovery would connect the [frozen client task](HPE-CLIENT-TASK-2026-09-08.md)
to its evidence. It would not itself complete or grade that task.

The [complete preparation record](HPE-RECOVERY-PREPARED-2026-09-08.json) preserves
the fresh audit, exact source and payload hashes, three previews, code/settings
identity, source checks and request-size evidence. All previews have `execute:false`;
the manifest has `execution_authorized:false`.

| Selected original | Exact accession | Passages | Input tokens | Calculated reservation, USD | Separate ceiling, USD |
| --- | --- | ---: | ---: | ---: | ---: |
| Q3 FY2026, July 31 | `0001645590-26-000080` | 257 | 84,095 | 0.00168190 | 0.002 |
| Q2 FY2026, April 30 | `0001645590-26-000055` | 262 | 85,655 | 0.00171310 | 0.002 |
| FY2025 annual, October 31 | `0001645590-25-000130` | 623 | 192,989 | 0.00385978 | 0.004 |
| **Total** | **Three originals** | **1,142** | **362,739** | **0.00725478** | **0.008** |

The calculation uses `text-embedding-3-small`, 1,536 dimensions, and USD 0.02 per
million input tokens from the [official OpenAI model documentation](https://developers.openai.com/api/docs/models/text-embedding-3-small),
checked September 8. This is an input-cost reservation, not a settled bill or a
ChatGPT subscription estimate. The sum of the three separate ceilings is less
than one US cent. No allowance can transfer to another filing, retry or generation.

## What was verified

The actual loopback database was read with transactions forced read-only. HPE
still has 23,212 financial fact rows, zero documents/passages and no recovery
ledger entries for these accessions. The recovery ledger already exists; this
preparation needs no migration. All twelve frozen filing originals and their
sidecars retain their hashes. The three selected sources match the frozen HPE
pack, current parser and exact header-inclusive embedding payloads.

Q3 and the annual remain latest registered originals of their exact forms. Q2
requires the newly implemented `--allow-historical` option. It selects one audited
original and binds that policy plus its observed latest status into the plan ID.
The default remains latest-only. Current source, owner, period, corpus, retry,
parser, token and USD checks still run before claim.

An offline run through the installed SDK, with explicitly fake responses and
network connections denied, produces one request per filing. The largest input
is 419 tokens; the largest request is 623 inputs / 192,989 tokens. Those measured
requests fit the published [embedding endpoint limits](https://developers.openai.com/api/reference/python/resources/embeddings/methods/create).
This verifies batching, not provider acceptance, live usage or billing.

A single non-generating `GET https://api.openai.com/v1/models` using the project's
local `.env` credential returned HTTP200 and listed the selected model at
07:56:47 UTC. Credentials and account identifiers were not recorded. **Available
credit and the account's actual rate limits remain unverified.** No provider
dashboard is available in the currently enabled browser session. Model visibility
does not prove available funds or request capacity.

The focused integrated operator/planner/executor/budget suite passed **118 cases**.
That population includes **39 independent historical-selection acceptance cases**
using synthetic sources, fake SQL and fake embeddings. It covers exact selection,
changed plans, source substitution, budget refusal, quota failure, durable
reservation, one attempt and no automatic replay. Real HPE source verification is
the separate SELECT-only preparation above. Evidence is retained in
`/tmp/goal-stage36-root-recovery-tests.log`,
`/tmp/goal-stage36-recovery-acceptance/REVIEW.md` and
`/tmp/goal-stage36-hpe-preparation/verification.json`.

## Exact execution scope awaiting approval

If approved, use the same verified local credential for at most one embedding
attempt for each listed original, under its exact token ceiling and separate USD
ceiling. Stop the sequence on failure, uncertain outcome, changed source/settings
or insufficient allowance; retain any dispatched reservation and successful
earlier work. Do not reset the wider backlog or automatically retry. No source
download, facts refresh, answer generation, background worker, deployment or
other company is included.

Execute and verify Q3 first. A successful first index changes HPE's company-level
coverage flag, so the saved Q2/annual previews then become stale by design. Build
and review a fresh manifest/preview for each subsequent selected source. Keep its
exact accession, source/payload hashes, parser/model identity and ceilings; permit
only the expected coverage change resulting from the earlier approved success.
Any other change requires renewed review. The stale-plan rejection is preserved;
the sequence is not a bypass or a reusable batch authorization.

After each successful attempt, reconcile its durable ledger, source and passage
provenance, dimensions and counts; verify unchanged existing facts and unrelated
filings. Then test Documents and deterministic source search before proceeding
to the connected HPE investigation. Any paid query embedding or answer generation
would need its own measured scope; this recovery allowance covers only indexing.

The project's [recovery rules](../INGESTION-RECOVERY.md) require separate approval
for a reviewed paid scope. The prior LULU approval covers LULU only. HPE remains
unexecuted pending that approval and resolution or explicit operator acceptance
of the unverified account-credit/rate-limit boundary. Other source and product
work continues independently.
