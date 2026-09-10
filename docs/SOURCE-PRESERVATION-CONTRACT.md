# Original economic source preservation

September 8, 2026. This defines the personal preservation scope for checklist item 2.
The reader/archive/API foundation is implemented and verified at checkpoint 32;
browser file saving and reopening are implemented and verified at checkpoint 33.
Portable backup, restore and persistent restore receipts are verified at checkpoint
34, including fresh-browser recovery after an owned API process was stopped.
Checkpoint 35 implements and verifies durable initial attachment/publication saves,
fresh interrupted-save review and expanded original-source inspection. The full
local workflow is assessed against this contract in the
[independent completion audit](/tmp/source-save-stage35-acceptance/ITEM-2-COMPLETION-AUDIT.md),
with 2,043 interface tests, 169 browser cases and the separate retained-source/API
shutdown evidence. This does not establish deployment, shared-service durability
or the broader client benchmark. Existing returned readings and financial interpretation remain under
[DECISIONS-v1.2.md](DECISIONS-v1.2.md).

## Client outcome

An analyst or advisor revisiting a saved investigation can inspect the complete
original publication behind its economic reading, including its tables, footnotes
and qualifications, after the publisher changes the same URL, the application
restarts, and a portable investigation backup is restored. Original source files
and saved research remain distinguishable from a current publisher link.

Existing browser snapshots retain returned readings, excerpts and provenance.
They cannot reconstruct a missing original PDF or HTML page from a fingerprint.
At the start of this slice, the PDF worker discarded its input bytes and source
response caches expired. The readers now retain those exact inputs (`88614d9`);
that foundation alone does not complete this item.

## Source identity and boundaries

1. Preserve the exact document body supplied by the existing bounded HTTP reader
   after HTTP transport decoding. Do not fetch again to manufacture a historical
   original. Keep byte-order marks and original encodings. Existing decoded text
   and parser fingerprints retain their meanings; a hash of decoded text may
   differ from the original-body hash and must not be relabelled.
2. Internal documents gain optional `source_bytes` and `source_content_type`.
   Older text-only fixtures or records keep `source_bytes=None`. Encoding their
   text does not establish captured original bytes. PDF workers return bounded,
   canonical base64; parents verify identity, length, type, fingerprint, original
   offline input when supplied, and timezone-aware retrieval clocks before use.
3. A retained capture binds its schema, release family and release ID, role
   (`primary` or `comparison`), exact source URL, original-body SHA-256, byte size,
   content type, retrieval metadata, parser identity and extracted-view identity.
   Capture identity derives from the complete immutable manifest. Original body
   identity and capture identity are separate: the same bytes can be observed at
   different times or support more than one explicitly identified release.
4. Preserve every original dependency of a displayed comparison. For FOMC, the
   earlier policy statement is separate from the current statement. A current
   document's reported revised/unrevised priors remain readings from that document;
   they do not imply separately captured historical releases.
5. Retaining a BLS feed archives that complete feed response, not its linked full
   release. A schedule or index remains a selection source, not a substitute for
   the publication behind a reading. Keep original source families, source clocks,
   reference periods, unknown values and synthetic labels unchanged.
6. Capture references are optional additions to newly returned economic releases.
   They must identify the exact retained inputs and cannot change a reading, source
   URL, parser hash or earlier saved snapshot. Old snapshots remain explicitly
   without complete originals; do not migrate or silently supplement their source
   meaning using a newly fetched document from the same URL.

## Retention and reopening

Use a separate bounded local SQLite archive for public economic source bodies,
capture manifests and safe extracted views. This reuses the Python standard
library and avoids placing full original files in browser localStorage or the
existing financial database. Use transactions for complete capture commits and
cross-process write coordination, content-hash deduplication for bodies, and full
integrity checks when reading. A default 250,000,000-byte retained payload budget
and 5,000-capture ceiling define the initial local storage boundary. Preserve the
existing per-source download, page, extraction, worker and request limits; do not
increase them to make archival succeed.

Normal source reads open the existing archive read-only. If SQLite identifies an
interrupted writer's hot rollback journal, one bounded retry opens the existing
file for local recovery before reading the same capture. It cannot create a
missing archive, initialize an incompatible schema or insert a logical capture.
The rollback restores previously committed originals without a publisher fetch.

No automatic eviction may remove sources referenced by research. A full or
unavailable archive leaves usable verified readings available and reports original
preservation as unavailable separately from publisher availability. Do not fall
back to another publication after a capture or integrity failure. Do not claim
that local archival proves server disaster recovery, replication or institutional
retention guarantees.

Original-source endpoints resolve an immutable capture identity from the local
archive. They accept neither arbitrary remote URLs nor filesystem paths and never
fetch missing assets. Return retained metadata and an inert extracted page/text
view; offer the exact original file as an attachment download with a fixed safe
filename, `nosniff` and a non-executable response policy. Do not render original
HTML in the application origin. An extracted PDF text view is not a claim that
all original visual layout or images were reproduced; the original file remains
separately available. Show source locations only when established by retained
source structure, not guessed from a similar phrase.

## Personal research and portable recovery

Keep immutable capture references inside the economic snapshot. Retain original
files and extracted views separately in IndexedDB for browser-local reopening.
An explicit save, original-source read or backup preparation may copy the exact
referenced retained assets from the API; it cannot fetch a current publisher URL
or send private research text. Recheck the complete selected investigation after
any asynchronous copy before creating or resuming its draft.

Continue to distinguish saved record metadata, locally available original files,
server-retained originals and missing or unverified assets. A source reference
alone is not proof that its complete file is locally available. Keep an exact
failed copy retryable; do not replace an immutable source snapshot to repair local
asset availability.

Extend portable backups with a separately versioned, deduplicated original-asset
manifest and bounded base64 bodies/extracted views. Retain the current 25,000,000
UTF-8 byte transfer ceiling and existing per-record limits. Reject oversize complete
backups explicitly; any metadata-only export must be deliberately selected and
labelled as missing originals. Verify every required asset, digest, identity and
relationship during preview before restoration. A valid older backup remains
recoverable without inventing original assets.

The current metadata restore batch embeds its backup in localStorage. Asset
payloads must not enter that batch. Verify and commit assets in IndexedDB first,
then commit the original record metadata and a bound attempt/asset receipt through
the existing reviewed restoration flow. This is a recoverable sequence across
two stores, not an atomic cross-store transaction. Read back both parts before
reporting complete recovery. Interrupted operations keep retryable receipts and
existing research; do not delete deduplicated assets that another investigation
may use. Concurrent changes still require the existing explicit version review.

## Acceptance and progress boundaries

- Demonstrate exact-byte continuity through all supported readers: six shared
  official PDFs plus DOL claims, BEA pages, Michigan HTML, FOMC statements and the
  supported CPI/employment feed fallback. Reuse real retained bytes where available
  and clearly labelled generated PDF fixtures where not; extracted page-text
  fixtures alone cannot prove original-PDF preservation.
- Save two vintages from the same URL, replace or remove the live response, stop
  the source API, and reopen the complete earlier source after application restart
  and portable recovery. Independently compare original and restored hashes and
  release/source ownership, including a prior FOMC statement.
- Exercise missing and altered bodies/manifests, unsupported content, unsafe HTML,
  decoding/compression limits, storage exhaustion, interrupted commits, duplicate
  imports, cross-store retries and stale investigation selections. Preserve
  existing research and disclose incomplete source preservation.
- Verify that complete-source preservation does not change financial fields,
  fiscal/reference periods, precision, revision meanings, old snapshot bytes or
  existing source-outage fallback rules. Inspect desktop/mobile original-source
  views and portable recovery through the interface.
- Mark reader-byte continuity, local archive/API, browser retention, portable
  recovery and complete client acceptance separately on the progress board. Keep
  item 2 open until the assembled workflow passes. Continue the independent
  company/source and benchmark work while individual dependencies are resolved.

This contract covers personal preservation of the existing supported source
inputs. It adds no paid provider, licensed content catalogue, external sharing,
automatic client communication or unrestricted redistribution claim. Source access
and any future sharing/integration behavior retain their own explicit contracts.
