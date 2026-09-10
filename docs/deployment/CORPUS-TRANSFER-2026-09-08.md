# Existing corpus transfer for the published demo

Status: **in progress**, September 9, 2026 UTC / September 8 Toronto. The user
asked to include the earlier S&P ingestion in the hosted app and explicitly
approved about US$13–15/month of additional storage. The wider product build
remains paused. This work copies retained public data; it does not authorize new
embeddings, extraction, recovery jobs, or expanded automatic ingestion.

## Frozen populations and integrity

| Dataset | Local source | Hosted starting point |
| --- | ---: | ---: |
| Companies with structured facts | 501 | 12 |
| Companies with indexed filing text | 332 | 12 |
| Indexed filings / original documents | 11,362 | 276 |
| Indexed chunks | 1,827,516 | 46,724 |
| Structured facts | 12,725,113 | 298,197 |

All 276 hosted documents occur in the local corpus. Three overlapping documents
have different parsed character lengths; whole ordered chunks and vectors must
be compared before transfer. Existing hosted IDs and source contents must remain
unchanged. An incoming conflict is held as a whole document rather than mixing
parser generations. Local browser research/pins are outside this public-corpus
transfer and are not claimed to acquire portable source IDs.

The verified public-file allowlist contains **36,234 files / 26,551,298,598 bytes**:
11,362 exact original bodies and receipts; companyfacts/base submissions for all
501 companies; 860 older submissions pages; 4,892 available filing directories;
and the public ticker directory. Every indexed original matches the recorded URL,
raw metadata hash and decoded database hash, and fits the current reader limit.
The 6,470 absent optional filing directories are discovery support, not missing
indexed originals. Submissions changed during initial inventory and were reread;
actual upload must verify each selected pair and bind any later support snapshot.

## Approved infrastructure changes

- Supabase `helgborgiwnoouzxisel`: spend cap disabled with explicit user approval;
  disk expanded from 8 GB to **60 GB**, maximum disk size set to **60 GB**. The
  provider's review showed **US$6.50/month additional disk cost**, before tax.
  Existing Micro compute is unchanged. Disabling this cap affects the whole
  organization, as disclosed in the approval question.
- Fly app `filings-analyst`: encrypted **40 GB** `edgar_sources` volume,
  `vol_v8ek8dd9n68zg6kv`, region `iad`; **US$6/month** at published pricing,
  plus incremental snapshot storage. Daily snapshots retain one day.
- Existing web machine `8dd714ce152628` is retained during preparation. Clone
  `8ee33da7309308` has the exact release-67 image and volume mounted at `/data`;
  its source cache has not yet been switched to `/data/edgar`.
- Both watcher machines `8e7eedf772de08` and `8d96937f339698` are stopped,
  `WATCHER_ENABLED=0`, restart policy `no`. The transfer must not import a work
  queue or turn watchers back on.

Pricing references: [Supabase disk pricing](https://supabase.com/docs/guides/platform/manage-your-usage/disk-size),
[Fly volume and snapshot pricing](https://fly.io/docs/about/pricing/#persistent-storage-volumes).
The local source database occupies about 40.6 GB including indexes and private
history; only allowlisted public corpus tables and necessary provenance transfer.

## Completion gates

- Protected hosted backup and before/after row fingerprints.
- Tested, resumable additive merge with exact source identity and FK mapping.
- Exact source-file upload, full destination integrity check, persistent cache
  activation, and one verified serving configuration.
- Population union reconciliation, existing IDs and private history preserved,
  no new ingestion/provider calls, and valid lexical/vector retrieval.
- Live Boeing plus diverse company Financials, search and original-reader checks;
  remaining fact-only companies and any overlapping parsing differences disclosed.

Evidence is under `/tmp/filings-corpus-transfer-20260908/`; private backup content
must remain outside the repository and must never enter a public source archive.
No completion claim is made by this preparation record.

### Verified source-cache cutover, September 9

This dated update supersedes the preparation state above. All 67 upload batches
and the independent destination-wide read passed: **36,234 files and
26,551,298,598 bytes**, with zero missing, extra or mismatched files. The exact
manifest SHA-256 is `1d7c5a5f7de771d55a684cb77bc2e7e5e11a28ac9f8f41178d886641e8499020`.
All 70 complete remote proof files are also retained locally. The destination
volume had 13,079,101,440 available bytes at the final observation.

Machine `8ee33da7309308` now serves with `CACHE_DIR=/data/edgar` and
`WATCHER_ENABLED=0`, preserving the existing release-67 image. Seven directed
live checks passed, including ABT/AMD original documents and exact reader
responses for all three retained hosted layout conflicts. The old web machine
`8dd714ce152628` is retained stopped for rollback, with automatic startup off
and restart policy `no`. Both ingestion workers remain stopped. Neither old
web cache contained the economic SQLite archive or its sidecars when checked.

The first explicit image update was rejected by the CLI because it duplicated
the image digest; no machine configuration changed. An environment-only update
then succeeded, and the exact image and absence of pending ingestion-budget
settings were verified. Database credentials for subsequent transfer checks are
retrieved in memory from the active volume-backed machine. No credentials or
private research were included in source uploads or public receipts.

Evidence: `source-upload/REPORT.md`, `source-upload/completion-summary.json`,
`cache-cutover/proof.json` and `fly-cache-cutover-complete.json` beneath the
task evidence directory. This completes the file-copy/cache milestone only;
financial and full-text database reconciliation remain separate gates.

During the later manual-button release, the retained old web server restarted
despite its disabled automatic-start setting. This produced mixed old/new page
assets and was caught by ordinary HTTP and browser acceptance. Its public
services were removed and it was stopped again. The old configuration is kept
for explicit rollback; public traffic now reaches only the volume-backed app.
`fly-routing-corrected.json` and `manual-ingest-live/published-assets.json`
record the correction and exact reviewed asset hashes.

The complete public upload evidence is also preserved durably outside temporary
storage at `/Users/zazu/.codex/backups/filings-analyst/20260909-corpus-transfer/public-source-upload-proof/`.
Its index and preservation receipt cover 46,723,023 bytes of manifests, receipts,
reports and verification scripts. No original bodies, credentials or protected
hosted backup contents are copied into that proof set.

## Backup rehearsal

The full hosted public schema was backed up before transfer (417,942,643 bytes,
SHA-256 `8c85d2e1e23d04ead072c737c0946bf1593edf3439a356aaf092b5de3917bc11`).
Its archive list is readable, and all schema/data/indexes restored successfully
into the new isolated local database `filings_analyst_transfer_test_20260909`
in 57.8 seconds. Restored counts equal the hosted baseline. The backup includes
protected user state and is stored with restrictive local permissions outside
the repository; it is excluded from source-file uploads.

## Verified transfer rehearsals

The first frozen importer (`846f32f284e11f3d50b6f1b5d148c767d9ac100e505935af05af365bf5b1f21f`)
passed 34 offline tests and two real PostgreSQL rehearsals on the restored local
database. Dry runs created no durable rows. Apply and repeat runs retained every
preexisting row by primary-key/row SHA256, including private application state;
repeats created no additional rows or corpus versions.

| Trial | New documents | New chunks | New facts | New press-release figures | Preserved preexisting rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| BA, JPM, GOLD, HOOD | 58 | 8,467 | 88,042 | 0 | 351,696 |
| NVR, NVDA | 57 | 4,624 | 14,142 | 61 | 448,374 |

Local apply durations were 30.8 and 19.0 seconds; these do not establish hosted
throughput. Ownership violations and automatically retryable new-company filing
rows were zero. The final refinement explicitly restricts destination fact
joins to the current CIK while retaining null-safe missing-key behavior.
The revised importer
(`e61da6ac6013860c5605c3b99c2781799a107c9e342041dff6010ac7b60a3ac8`)
passed 36 focused tests, independent review, and a third real PostgreSQL trial
covering SWKS and all six earlier issuers: 467,322 preexisting rows remained
unchanged, dry run and repeat added no unintended rows, and all ownership and
ingestion-pause checks passed. The third apply took 28.2 seconds locally.

The guarded hosted transfer started at 02:10 UTC September 9 using this exact
rehearsed source and the frozen 501-company selection. Each issuer commits
atomically and produces a source digest receipt; retries preserve existing rows.
A separate read-only size check runs every ten issuers, stopping above 52 GB
against the provisioned 60 GB limit. This is a transfer-in-progress statement,
not a final coverage or deployment acceptance result.

## Progress and early public checks

The first ten issuer transactions committed successfully; the independent size
check measured 2,523,384,979 bytes. The running importer remains the rehearsed
version. An eight-trial, temporary-table-only byte-buffering experiment preserved
all rows and exact bytes but found no consistent speed improvement, so no
performance patch was applied. Source upload runs independently and has passed
the halfway point with no hash or ownership mismatches.

Root checked the newly copied Abbott company through the public HTTP API and
browser: its three financial statements and 1,421 citations loaded, as did
company-scoped keyword search with the correct source filings. The financials
response took 1.81 seconds in this bounded check; this is not a scale benchmark.
The UI preserves its warning that newer indexed periods have not all been
normalized into financial figures. The old local preview process exposes an
older response contract and is not used as a release-equivalence oracle.

The three conflicting hosted document layouts also have fresh pre-cutover
reader checks: document IDs 317, 318 and 595 all returned integrity-checked
full-source content and the requested existing citation anchor. Final acceptance
will compare those exact responses after source-cache activation. Full database
reconciliation, destination-wide file verification and final live checks remain
outstanding.

A temporary processing upgrade capped at US$5 was proposed separately to reduce
transfer time. It is awaiting user approval; no compute upgrade has been applied.
The original Micro tier is still running. Storage approval does not silently
authorize a permanent compute-tier increase.

The overlap audit derives the target union as **501 companies, 11,362 documents,
1,827,542 chunks and 12,725,113 facts**. The extra 26 chunks relative to local
are preexisting hosted passages in the three conflicting source layouts.
There are 262 documents with only tiny vector-byte differences, 11 exact full
matches and three source/layout differences. Hosted vectors remain unchanged;
source-equal overlaps may map verified press-release spans. Both current runtime
configurations use OpenAI `text-embedding-3-small`, 1536 dimensions. Historical
per-row model provenance is not stored; 64 sampled equal-text vector comparisons
had cosine similarity at least 0.9999786664. This does not prove all historical
model settings, and no embeddings were regenerated.

## Connection recovery and source freeze, September 9

At 03:06 UTC, 18 new company transactions were committed: 647 documents,
109,452 chunks and 539,837 facts. The client had stopped reporting progress
after Boeing document 3057. A passive process sample showed a psycopg socket
wait, while the hosted server no longer had the importer backend or any
transfer transaction. The server had not restarted. The task-owned orphan
client was terminated; committed receipts are retained and Boeing will resume
atomically. A client watchdog and TCP keepalive settings are being prepared
without changing the rehearsed merge utility.

An older local watcher was also discovered refreshing cache support metadata.
It was stopped; its launchd service was unloaded and disabled, and the ignored
local environment now sets WATCHER_ENABLED=0. The primary corpus still has
501 companies, 11,362 documents, 1,827,516 chunks and 12,725,113 facts, with no
running ingestion jobs. The source uploader reconstructed only frozen support
metadata bytes from audit evidence; all corresponding original body hashes
remained unchanged. These reconstructions must pass the original manifest,
and the full destination proof is still outstanding.

## Financial data first

To make all covered companies useful earlier, the next transfer phase copies
only companies, ticker aliases and financial facts. It reuses the reviewed
company/fact merge functions under separate scope-bound financial receipts.
It does not register an untransferred filing as ingested and does not write
documents, chunks or provisional figures. A later full transfer reuses these
facts and fills in prose. Until that happens, some source links may lead to
the SEC accession index and indexed-reader coverage remains incomplete.

The frozen phase passed 48 focused checks, including the shared core suite.
A disposable PostgreSQL rehearsal preserved all 492,604 earlier rows, added
22,611 Abbott facts and reused 27,281 NVIDIA facts. Filing, document, chunk
and provisional-fact rows remained exactly unchanged. A repeated run changed
no rows, IDs or receipts. A subsequent full Abbott transfer added 40 filing
registrations, 24 documents and 3,110 chunks while reusing all 22,611 facts
and preserving 515,220 previous rows. Ownership violations: zero. These are
local rehearsal results; hosted completion is still outstanding.

The full transfer was intentionally paused after its guarded resume reverified
nine previously committed companies. The hosted baseline before financials
contains 30 companies, 1,030 filing registrations, 923 documents, 156,176
chunks, 838,034 facts and 62 provisional facts. The old writer transaction
ended before the new phase. The financials phase has its own 12-minute
no-progress watchdog, approved-code hashes, stopped-worker check and 52 GB
operating stop threshold. No processing-tier increase was applied.

## Financial copy complete; independent verification in progress

The financials-first phase completed all 501 companies and 12,725,113 facts:
11,887,079 new and 838,034 reused. Its scope-bound completion receipt is
`/tmp/filings-corpus-transfer-20260908/financials-first/result.json`. The hosted
database measured 8,597,053,967 bytes after the phase. Live financial endpoints
for BA, JPM and IBKR returned cited, nonsynthetic statement responses.

The first read-only reconciliation passed all 22 original hosted public and
protected-table preservation checks, then stopped before its next SQL query:
the verifier admitted a literal space after SELECT but rejected a newline.
Both shared query helpers now accept SQL whitespace after the same initial
SELECT/WITH keywords; PostgreSQL read-only repeatable-read enforcement is
unchanged. All 26 focused admission cases passed, and the frozen baseline
manifests remain unchanged. The original failed run and verifier are retained
alongside the correction receipt in `postflight/verifier-select-whitespace-correction/`.
A fresh complete financial verification is running before full prose transfer
resumes. Counts alone are not being treated as source-value verification.

At 04:34 UTC, the corrected financial verification passed all 29 gates. Both
read-only snapshots contain exactly 501 financial issuers and 12,725,113 native
facts; all per-company value/source digests match. There are zero fact-owner
or alias-owner violations, 501 scoped completion receipts and one final receipt.
Every original public baseline row and all 15 protected application-table
baselines are preserved. Intermediate prose counts and maximum IDs also match
the phase boundary. The additional 18-company prephase snapshot has counts,
not full row hashes; that limitation remains explicit. The complete proof is
`postflight/financial-run-20260909T042533Z/report.json`.

All 12 original live financial payloads independently matched their saved
pre-transfer content after removing only `checked_at` timestamps. BA, JPM and
IBKR also returned cited nonsynthetic financial statements. The full prose
transfer is resuming with the same frozen 501-company transfer identity and
12-minute no-progress watchdog. Manual company starts remain gated until its
complete source/vector reconciliation passes.

## Direct-connection recovery, September 9

The 04:35 resumed copy lost its client connection after rechecking eleven
completed companies. The process exited promptly at 04:49, and no new issuer
batch had been committed. The database did not restart. Its earlier transfer
session briefly remained idle in a transaction before disappearing; the precise
socket-disconnection cause remains unproven.

A separate diagnostic found a concrete configuration mismatch: Supavisor session
pooling ignored the requested startup `options`. The observed pooled timeout was
120 seconds instead of the requested value, `work_mem` remained 3500 kB, and the
requested default read-only setting was off. The direct IPv6 endpoint honored
the identical startup settings and matched the same role, database start time,
501 companies and 923 current documents. Supabase recommends the direct endpoint
for long-lived jobs in its [connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres).
The live app's connection and compute tier are unchanged.

The task-local transfer wrapper now uses that direct endpoint and checks the
actual monitor/writer settings before any public-data write. It retains the
12-minute no-progress supervisor and adds a two-minute idle-transaction timeout
to release abandoned locks. Safe exception-chain diagnostics record only known
error signals, SQLSTATE, and code locations. The reviewed corpus-copy utility
is unchanged. No automatic retry was introduced.

Eight direct-option cases and five exception-redaction checks passed. A real
read-only transaction was deliberately idled with a one-second test timeout;
it expired with SQLSTATE 25P03, its backend disappeared and its lock was released.
The first test harness caught too narrow an exception subclass; its failed run
is preserved, and the corrected harness checks the same exact SQLSTATE. A real
ADM dry-run then reused 46 documents and 6,162 passages, matched the previous
full-transfer source fingerprint and made no durable writes. The direct full
transfer resumed at 05:00 UTC under the same frozen identity.

Both prepared final verifiers now select the direct endpoint. Their SQL checks
and frozen baseline fingerprints are unchanged; an actual direct read-only,
repeatable-read snapshot check passed. The original passed financial proof and
previous verifier files remain preserved. The durable diagnostic bundle is
`/Users/zazu/.codex/backups/filings-analyst/20260909-corpus-transfer/connection-recovery-proof/`.
Full-copy completion and final reconciliation remain outstanding.
