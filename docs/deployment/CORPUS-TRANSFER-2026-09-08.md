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
