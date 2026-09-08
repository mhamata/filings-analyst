# Original economic source workflow — proposal, September 8, 2026

**Status: browser saving and reopening verified; complete workflow not accepted.**
The archive/API foundation is verified at checkpoint 32. Browser reference
validation, local file retention, explicit saving and original-source viewing are
verified at checkpoint 33. Durable interrupted-operation receipts and the
portable asset/recovery flow below remain proposed and unfinished. The client is
an analyst or advisor reopening the table, footnote or surrounding text behind an
earlier conclusion after its publisher changes the page. Completion means that
exact retained source remains inspectable after API shutdown and portable recovery,
without replacing the earlier investigation or its financial meaning.

## Current foundation and gap

`EconomicSnapshot` copies one exact release and response provenance. `EconomicAttachAction` and `CalendarResearchAction` require an explicit investigation/draft/preparation; the calendar action preflights the whole record and revalidates its destination. `EconomicAttachment` renders retained readings without fetching newer releases. Original files are not retained by these client flows.

Transfer currently accepts a strict version-1 JSON envelope or one legacy Markdown record, within 25,000,000 UTF-8 bytes. Review precedes a synchronous, immutable localStorage restore batch and readback. **That batch embeds the entire backup. Expanded binary assets must not pass unchanged into it.** Existing records have a separate 4 MB bound. Neither current guarantee establishes a transaction across localStorage and IndexedDB.

## Source graph and state

Keep the proposed backend immutable capture manifest: primary/comparison role, release ID/family, original URL, raw SHA-256, content type, byte length, retrieval clock, safe extracted-view hash and parser identity. References belong inside the captured `EconomicRelease`, never mutable library lookups. Preserve existing release fields and old snapshots byte-for-byte. Validate optional references explicitly; the current generic JSON-preservation checks do not validate a new reference contract.

Bind each comparison reference to its particular reading/comparison dependency, not just an undifferentiated “comparison” label. FOMC's current and prior statements must both be available before declaring its source set complete. One identical body may satisfy multiple bindings, but deduplication must not erase distinct URLs, roles, retrieval clocks or release ownership.

Proposed browser graph: investigation record → economic snapshot → capture manifests → original bytes and extracted views. Store immutable bytes by digest in IndexedDB; distinguish extracted views by parser identity and view digest. Maintain operation receipts separately from immutable research. Derive current local availability from verified stored objects; do not rewrite saved snapshot fields when files disappear or return.

Expose two statuses: **Research saved / Research save unconfirmed**, and **Originals saved in this browser / Originals incomplete / Originals not available in this older record / File integrity could not be confirmed**. File integrity does not authenticate an imported publisher or author. Original-source completeness is separate from source freshness, answer verification and client event associations.

## Save and reopen

1. Keep the existing exact destination picker. Show the original-source set and primary/comparison roles. Use **Attach research and save originals** or **Associate publication and save originals** when references exist. Older records retain their existing useful save path, explicitly labelled excerpt-only.
2. Freeze the displayed snapshot and destination before requesting exact capture IDs from the archive. Validate all manifest bindings, byte sizes, original digests and extracted-view hashes. No source URL is an original-file fallback. Commit verified files together in IndexedDB, then revalidate the whole destination record, ancestry and save state before resuming/creating its draft. A changed destination requires another explicit action; retained newer clones still need review.
3. Commit the complete research record using the existing store guarantees. An asset-copy failure offers **Retry saving originals** and explicit **Keep readings without originals**; do not lose the question or silently call the result complete. Persisted files without a confirmed record are harmless retained assets, not grounds for deleting shared data. A receipt records the attempted binding and outcome for interrupted-work recovery.
4. In both attachment and calendar-publication views, provide **Read retained original**, **Download retained original**, and separately **Publisher's current source**. Reading first uses IndexedDB; an explicit **Retrieve exact archived file** may contact only the retained-file API if missing. After API shutdown, saved files still open. Render literal extracted pages/text; never execute retained HTML or load its scripts, links, fonts or embedded resources. Download original bytes separately with bounded supported MIME handling.

A captured feed remains a feed; its linked full release is not archived. Missing clocks remain unknown. Old records lacking references cannot acquire an “original” merely by fetching their mutable URL. A newly observed source belongs to a new explicit snapshot.

## Portable backup and restore

Introduce a strict version-2 transfer envelope carrying immutable record metadata, capture manifests and digest-deduplicated base64 assets/views. Retain version-1 and legacy Markdown import without inventing files. Markdown exports state whether originals are present and direct users to a portable backup; they do not silently embed binary data or promise complete recovery.

**Prepare backup with originals** freezes exact selected investigations and computes their full required asset closure, including comparison statements. Retrieve only exact archived IDs missing locally. Preview required/present/missing files, unique bytes, final encoded JSON size and old excerpt-only records. Keep the 25 MB complete-file ceiling, accounting for base64 expansion. If incomplete or oversized, offer explicit smaller investigation selection or **Prepare research-only backup** with preserved references and missing-file warnings; never drop assets silently.

Import performs bounded parsing, canonical base64/length/digest checks, source-binding validation and duplicate/conflict review before writes. A frozen restore plan binds record selection and asset closure. Store verified assets first in an IndexedDB transaction; then revalidate and execute the existing atomic metadata batch **without its binary payload**, retaining the bound manifest/receipt. Confirm success only after both stores read back completely. Destination changes require new preview and explicit restore. Retry the same receipt after acknowledgement loss; duplicate imports add nothing. Failed metadata writes leave reusable assets; failed file writes leave research unchanged. Never roll back by deleting potentially shared assets. Missing assets may allow explicitly incomplete research recovery, never complete-original confirmation.

## Acceptance and touchpoints

Exercise two vintages of one URL, original tables/footnotes after API shutdown, FOMC dependency closure, feed-only and old-record paths, wrong ownership/hash/parser, unsafe content, size/quota errors, interruption between stores, stale selection, concurrent imports and exact duplicate recovery. Restore offline into another browser and inspect the same original version; assert no hidden generation, mutable-source fetch or unselected-research export.

Touchpoints: economic release models and `economicSnapshot.ts`; new asset validator/IndexedDB service and retained-source viewer; both attach actions; `EconomicAttachment.tsx` and `CalendarPreparationSection.tsx`; `investigationTransfer.ts`, `InvestigationTransferPanel.tsx`, `investigationStore.ts`, and export descriptions. Preserve parser/number semantics, existing source-use boundaries and the backend allowlist. No new provider, redistribution permission or shared-service durability is implied.
