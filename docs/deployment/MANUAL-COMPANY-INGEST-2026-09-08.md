# Manual company ingestion for the live demo

## Requested outcome

On September 8, the user asked for the earlier company-lookup workflow: choose
a company, click **Ingest company**, and import its filings from the preceding
five years. The live control must be discoverable without opening the evidence
pane and must distinguish a completed import from failed or unsupported filings.

## Implemented and locally verified

The existing company importer remains the foundation. Its supported source
scope is annual and quarterly reports, their supported amendments, and earnings
releases attached to Item 2.02 current reports. This is not an arbitrary SEC-form
or PDF importer. The selected period is five calendar years; existing indexed
passages and citation identities must remain intact.

The public action requires the visitor's OpenAI key and a review of the
current server-owned ingestion policy. The policy binds the selected period,
supported source scope, embedding model, token ceiling and USD ceiling. A stale
policy cannot start work. The interface will display a **US$1 maximum per run**
before the visitor explicitly starts it. No operator-key fallback is permitted.
Ingestion does not persist keys in its review or progress history. The existing
explicit Settings preference to remember a key for the tab remains available;
its default stays memory-only.

The explicit deployment settings are 50,000,000 input tokens, US$1.00, and
US$0.02 per million input tokens for `text-embedding-3-small`. The model price
was checked against the [official model page](https://developers.openai.com/api/docs/models/text-embedding-3-small)
on September 9 UTC. Reservations cover embedding input only and are not settled
provider charges; this ingestion flow does not run narrative generation or
provisional-fact extraction. Existing budget reservation and provider-retry
guards remain in use.

Manual attempts at previously failed filings are limited to the selected
company and period, preserve attempt history and existing valid indexed evidence,
and keep automatic retries disabled. Results expose incomplete filings,
budget stops and source failures rather than reporting an empty success.

## Transfer and deployment sequencing

The existing-corpus transfer remains active. `CORPUS_TRANSFER_ACTIVE=1` will
keep manual ingestion unavailable throughout that operation, including gaps
between company transactions. The worker will also use the corpus advisory lock.
The dialog may be inspected while unavailable; paid work cannot begin. The flag
will be cleared only after the copy and reconciliation complete. Both automatic
ingestion workers and the old local watcher remain paused.

Do not apply the new budget settings to an older runtime that lacks the transfer
gate. Deploy the code and its environment together to the verified volume-backed
app. Do not replace or restart that app while the original-file destination proof
is still running. The persistent source cache and public corpus must survive the
feature deployment.

## Acceptance evidence and deployment boundary

The final backend passed 327 focused tests, 24 real PostgreSQL checks using
temporary tables, and the full 5,483-test Python suite (11 optional integration
cases skipped). The interface passed 71 focused checks, all 2,266 interface
tests, the production build and all 171 browser journeys. The new browser
journeys verify company lookup, maintenance, Settings, explicit reviewed Start,
one request, progress remaining with the started company, and partial results
at 1440px and 320px. Their provider and ingestion responses are synthetic.
Both captured layouts were visually inspected without clipping or overflow.

The database rehearsal preserved durable data and existing citation identities.
Provider-key rejection stops after the first typed OpenAI access error; SEC
access errors remain source-specific. Completed filing results survive later
failures. A disconnected browser cannot confirm completion and never initiates
an automatic paid retry. Existing saved answers and research do not regenerate
when ordinary company/source data refreshes.

Evidence is retained in `/tmp/company-ingest-backend-20260909/`,
`/tmp/company-ingestion-ui-20260909/`, and the root full-suite logs
`/tmp/company-ingestion-full-web-tests.log` and
`/tmp/company-ingestion-full-browser-tests.log`.
### Live publication, September 9

Commit `002f268` was built and published to the volume-backed app as
`registry.fly.io/filings-analyst:company-ingest-20260909-002f268`, digest
`sha256:bc82bd395bb0156b2341fc397c8e9334b78ebeb0a237e41086b64716bbbe28ea`.
The current page and all four referenced assets match the reviewed local build
by SHA-256 on ordinary public requests. A fresh live browser displayed the
company review, exact period, supported forms, US$1 limit and maintenance notice.
Both policy/absent-key gate probes were rejected during maintenance without a
provider key or worker start. The persistent volume and disabled watchers remain.

The old server unexpectedly restarted after being retained stopped and briefly
served an older interface alongside the new one. Its public services were then
removed, and it is again stopped. The corrected ordinary page/asset requests
passed; the old server cannot receive public HTTP traffic if separately started.
The original server configuration remains available for explicit rollback.

The button is **deployed, with starts temporarily disabled** by
`CORPUS_TRANSFER_ACTIVE=1`. Clear that flag only after the existing financial and
full-text corpus transfer and reconciliation finish. Enabled-state gate checks
remain outstanding. No new paid filing ingestion was initiated for acceptance.
Live receipts are beneath `/tmp/filings-corpus-transfer-20260908/manual-ingest-live/`.

### Direct SEC connectivity

The deployed app server returned HTTP 200 from the SEC ticker directory, Abbott
submissions JSON and an Abbott filing original on September 9. These direct
network samples bypassed and did not modify the copied cache, used the configured
application contact identity, and supplied no model key. Each sample was bounded
to 65,536 bytes. This verifies current server access to both SEC hosts, not the
availability of every historical filing or a completed paid ingestion. The
receipt is `manual-ingest-live/sec-connectivity.json` beneath the transfer proof
directory.

### Retained feature evidence and first new live company

After Boeing's company transaction committed, its latest annual report,
keyword search, exact search-result document/passage and financial statements
all passed live read-only checks. The readers returned verified full originals
and the expected company identities. This is a bounded company check while
the remaining text transfer continues; it does not close final corpus acceptance.

The feature reports, passing test logs, desktop/phone screenshots, deployed
policy and asset checks, SEC connectivity, SoFi lookup, and Boeing responses
are retained privately at
`/Users/zazu/.codex/backups/filings-analyst/20260909-corpus-transfer/manual-company-ingest-proof/`.
All 26 copied files (3,973,812 bytes) passed a separate SHA-256 reread. The receipt
hash is `f5d4ae761061735f1d4e6ce10ab77e62cc0402d846a8d8b755b7e77cefc87f56`.
All 13 backend and 16 interface source fingerprints match their reviewed
manifests. The earlier interface agent manifest records browser preparation;
the retained root log supplies the later passing 171-journey browser result.
No provider key, private research body or database dump is included in this
feature bundle. Final enabled-state evidence remains outstanding.
