# Original economic source workflow — September 8, 2026

**Status: complete personal original-source workflow verified locally at checkpoint 35.**
The archive/API foundation is verified at checkpoint 32. Browser reference
validation, local file retention, explicit saving and original-source viewing are
verified at checkpoint 33. Portable files, recovery receipts and the connected
restore flow are verified at checkpoint 34, including an actual API-process
shutdown followed by fresh-browser recovery. Checkpoint 35 verifies durable initial
attachment/publication saves, fresh interrupted-save review and expanded source
reading. The requirement-by-requirement evidence is in the
[independent completion audit](/tmp/source-save-stage35-acceptance/ITEM-2-COMPLETION-AUDIT.md).
Deployment and the wider client benchmark remain unestablished. The client is
an analyst or advisor reopening the table, footnote or surrounding text behind an
earlier conclusion after its publisher changes the page. Completion means that
exact retained source remains inspectable after API shutdown and portable recovery,
without replacing the earlier investigation or its financial meaning.

## Current implementation

`EconomicSnapshot` copies one exact release and response provenance. `EconomicAttachAction` and `CalendarResearchAction` require an explicit investigation/draft/preparation; both actions preflight the whole record and revalidate its destination after source retention. `EconomicAttachment` renders retained readings without fetching newer releases. These explicit save actions retain exact original files separately in IndexedDB; old records without references keep their useful readings and excerpts.

Transfer preserves strict version-1 JSON and legacy Markdown recovery and adds version-2 JSON with original files, within 25,000,000 UTF-8 bytes including base64 expansion. Review precedes an immutable localStorage metadata batch and readback. **Only the explicit version-1 metadata projection enters that batch. Original files and extracted-view tables never enter localStorage.** Existing records retain their separate 4 MB bound. Recovery is a verified sequence across stores, not an atomic transaction across localStorage and IndexedDB.

## Source graph and state

The immutable capture manifest retains primary/comparison role, release ID/family, original URL, raw SHA-256, content type, byte length, retrieval clock, safe extracted-view hash and parser identity. References belong inside the captured `EconomicRelease`, never mutable library lookups. Existing release fields and old snapshots remain unchanged. Dedicated optional-reference validation checks the complete manifest and ownership contract.

Bind each comparison reference to its particular reading/comparison dependency, not just an undifferentiated “comparison” label. FOMC's current and prior statements must both be available before declaring its source set complete. One identical body may satisfy multiple bindings, but deduplication must not erase distinct URLs, roles, retrieval clocks or release ownership.

The browser graph is investigation record → economic snapshot → capture manifests → original bytes and extracted views. Immutable bytes are stored by digest in IndexedDB; extracted views retain parser identity and view digest. Portable recovery receipts are separate from immutable research. Initial-save receipts remain planned. Current local availability is derived from verified stored objects; saved snapshot fields are not rewritten when files disappear or return.

Expose two statuses: **Research saved / Research save unconfirmed**, and **Originals saved in this browser / Originals incomplete / Originals not available in this older record / File integrity could not be confirmed**. File integrity does not authenticate an imported publisher or author. Original-source completeness is separate from source freshness, answer verification and client event associations.

## Save and reopen

1. Keep the existing exact destination picker. Show the original-source set and primary/comparison roles. Use **Attach research and save originals** or **Associate publication and save originals** when references exist. Older records retain their existing useful save path, explicitly labelled excerpt-only.
2. Freeze the displayed snapshot and destination before requesting exact capture IDs from the archive. Validate all manifest bindings, byte sizes, original digests and extracted-view hashes. No source URL is an original-file fallback. Commit verified files together in IndexedDB, then revalidate the whole destination record, ancestry and save state before resuming/creating its draft. A changed destination requires another explicit action; retained newer clones still need review.
3. Commit the complete research record using the existing store guarantees. An asset-copy failure offers **Retry saving originals** and explicit **Keep readings without originals**; do not lose the question or silently call the result complete. Persisted files without a confirmed record are harmless retained assets, not grounds for deleting shared data. A durable receipt must still be added to record the initial attempted binding and outcome after interruption; the current retry context lasts only while mounted.
4. In both attachment and calendar-publication views, provide **Read retained original**, **Download retained original**, and separately **Publisher's current source**. Reading first uses IndexedDB; an explicit **Retrieve exact archived file** may contact only the retained-file API if missing. After API shutdown, saved files still open. Render literal extracted pages/text; never execute retained HTML or load its scripts, links, fonts or embedded resources. Download original bytes separately with bounded supported MIME handling.

A captured feed remains a feed; its linked full release is not archived. Missing clocks remain unknown. Old records lacking references cannot acquire an “original” merely by fetching their mutable URL. A newly observed source belongs to a new explicit snapshot.

## Portable backup and restore

A strict version-2 transfer envelope carries immutable record metadata, capture manifests, digest-deduplicated base64 bodies and extracted views. Version-1 and legacy Markdown import remain supported without inventing files. Markdown exports state whether originals are present and direct users to a portable backup; they do not silently embed binary data or promise complete recovery.

**Prepare backup with originals** freezes exact selected investigations and computes their full required asset closure, including comparison statements. Retrieve only exact archived IDs missing locally. Preview required/present/missing files, unique bytes, final encoded JSON size and old excerpt-only records. Keep the 25 MB complete-file ceiling, accounting for base64 expansion. If incomplete or oversized, offer explicit smaller investigation selection or **Prepare research-only backup** with preserved references and missing-file warnings; never drop assets silently.

Import performs bounded parsing, canonical base64/length/digest checks, source-binding validation and duplicate/conflict review before writes. A frozen restore plan binds record selection and asset closure. Store verified assets first in an IndexedDB transaction; then revalidate and execute the existing atomic metadata batch **without its binary payload**, retaining the bound manifest/receipt. Confirm success only after both stores read back completely. Destination changes require new preview and explicit restore. Retry the same receipt after acknowledgement loss; duplicate imports add nothing. Failed metadata writes leave reusable assets; failed file writes leave research unchanged. Never roll back by deleting potentially shared assets. Missing assets may allow explicitly incomplete research recovery, never complete-original confirmation.

## Implemented portable recovery contract

The version-2 envelope retains the original record identities, ancestry, dates,
readings and source relationships. Three separate tables identify capture
manifests, original bodies and extracted views. Bodies use canonical padded
base64 and their own SHA-256; views use canonical JSON and their own SHA-256.
Distinct observations remain distinct captures even when they share one body.
The selected records, including every calendar publication and comparison,
determine the exact asset set. Extra, missing, duplicated or altered tables are
rejected before an actionable preview. Declared partial original sets require
an explicitly research-only backup or a smaller complete selection. Older
snapshots with no references remain recoverable with a derived disclosure.

Offline file import accepts at most 10,000 supplied entries and 5,000 distinct
captures, within 25 MB of unique body/view/manifest payload. It commits the whole
verified set once and reads it back; archive API copies retain their separate
128-capture operation ceiling. Portable preparation checks the actual complete
encoded file against 25 MB and never truncates it to fit. Shared bodies are
copied and encoded once so repeated observations do not multiply retained byte
buffers.

Recovery receipts use a separate IndexedDB database with a 256-receipt ceiling,
no automatic eviction, and a bounded 25 MB metadata Blob per receipt. Listing
checks bounded receipt headers without decoding every private research Blob;
listing is discovery, not proof of completeness. A full read verifies normalized
metadata, its hash, all source manifests and the exact sorted capture set.
Original files are never embedded in the receipt's metadata Blob.

Each explicit recovery plan freezes a receipt identity, exact selected research
and source set. Restoring saves that intent, commits all selected originals,
then revalidates and executes the existing reviewed research batch. A version-2
metadata batch binds the receipt identity, complete-selection metadata hash and
source-set hash; its embedded records contain only those newly added by this
attempt. The complete selection remains in the receipt and is checked on
readback, including records that were already exact duplicates.

Success requires original files and research records to read back before the
receipt is acknowledged. A failure preserves verified files and any already
committed research. Reload discards the old in-memory preview authority: the
user explicitly reviews a fully validated saved receipt against the current
destination before retrying. Missing files require the matching original backup;
recovery never substitutes the current publisher page or contacts the archive.
An already-completed receipt may be rechecked, but its original completion clock
remains historical. It never proves present file availability by itself.

Before restoration, original-source views use only verified supplied file data
or explicitly loaded data for a saved recovery review. They cannot silently
borrow a browser or archive original. Research-only previews offer no original
file actions. After confirmed recovery the ordinary viewer checks stored files
again. All original text is inert and exact original downloads remain separate.

At checkpoint 34 these receipts covered portable restore; initial attachment and
calendar-publication attempts remained in memory. The stage 35 implementation
below adds durable recovery of those initial operations.

## Initial source-save recovery — stage 35 implementation contract

Implemented locally in `4629525` and `d6db6bd`, with dated independent and normal
browser acceptance recorded in checkpoint 35. A reference-bearing
economic attachment or calendar-publication association must first preserve a
bounded durable intent containing the exact captured publication, entered title,
question and association explanation, selected starting record, destination
baseline, and complete proposed result draft. Draft, investigation, attachment,
publication and snapshot identities are fixed before file copying. The intent
contains references and private research; original binary bodies stay separate.
No private research is sent to a source endpoint.

The separate journal is bounded to 256 attempts, 12,000,000 UTF-8 encoded bytes
per complete intent and five-second operations, subject to browser quota. There
is no automatic eviction. Header listing does not decode each complete proposal;
explicit selection validates the full immutable payload before review.

The result is one deterministic, complete separate draft using the selected
record's content and ancestry. Its starting draft/update stays intact. The action
must explain that behavior, and surface an existing resumed draft with later edits
for explicit selection before preparing another proposal. No empty draft is
created as an intermediate step. Old no-original workflows retain their existing
useful behavior.

The intent must write and read back before archive/file work begins. A failed
initial journal write does not establish durable recovery. Keep entered work in
the mounted form and offer an explicitly incomplete research-only path when that
can still save useful research. Saving files or metadata without their final
acknowledgement leaves the same exact intent retryable; replay cannot manufacture
new result or source identities.

Opening the investigation library does not resume anything. Explicit discovery
lists bounded attempt summaries; selecting one validates the complete saved
intent and reviews the original proposal against current research. A serialized
intent or a matching digest is not permission to overwrite an editor's draft.
Only a fresh in-memory review may commit, and current destination, ancestry and
storage state must be rechecked after asynchronous work. Missing/conflicting
ancestry blocks the dependent commit; changed starting content or history must
be made visible before an explicit reviewed save. The unchanged proposed draft
remains separate from any newer work.

Recovery distinguishes locally verified originals, explicitly requested exact
archive retrieval, and deliberately retained readings without confirming
originals. No current publisher fetch substitutes for a missing historical file.
An acknowledged partial source set remains partial. Earlier completion clocks
are historical; current original availability is rechecked. Unmounting or changing
the selected review during asynchronous work removes commit authority while
preserving the durable intent and already verified shared files.

An unreadable original is distinct from a missing file. It does not hide an
otherwise valid proposal or prevent an explicit readings-only save, and it never
authorizes overwriting corrupt data. After the authorized metadata write, original
readback and a separate read-only metadata confirmation precede acknowledgement.
Deleting or changing the result during that readback leaves it unconfirmed and
untouched; confirmation cannot recreate it. A retained draft can be inspected even
when its completion acknowledgement remains unconfirmed.

Required evidence includes new/existing/version destinations, stable IDs across
same-form retry and reload, interruption before/after files and metadata, lost
acknowledgement, journal/file/research quota failure, stale destinations and
concurrent edits, partial/legacy sources, unsafe or corrupt intent fields,
explicit source permissions, and normal desktop/phone recovery through the UI.
Unit mocks, browser faults, retained publication replays and actual API shutdown
must each state their coverage separately. Passing a subset does not close item 2.

## Acceptance and touchpoints

Exercise two vintages of one URL, original tables/footnotes after API shutdown, FOMC dependency closure, feed-only and old-record paths, wrong ownership/hash/parser, unsafe content, size/quota errors, interruption between stores, stale selection, concurrent imports and exact duplicate recovery. Restore offline into another browser and inspect the same original version; assert no hidden generation, mutable-source fetch or unselected-research export.

Touchpoints: economic release models and `economicSnapshot.ts`; new asset validator/IndexedDB service and retained-source viewer; both attach actions; `EconomicAttachment.tsx` and `CalendarPreparationSection.tsx`; `investigationTransfer.ts`, `InvestigationTransferPanel.tsx`, `investigationStore.ts`, and export descriptions. Preserve parser/number semantics, existing source-use boundaries and the backend allowlist. No new provider, redistribution permission or shared-service durability is implied.
