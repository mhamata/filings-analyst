# HPE annual Item 16 source-location defect

**Repaired and verified locally on September 8; corpus recovery remains unexecuted.** The original finding below is retained as dated pre-repair evidence. This concerns `fa.parse.split_items`, not missing or changed original bytes. The [initial source pack](HPE-SOURCE-PACK-2026-09-08.json) remains frozen with its original parser hashes and preview; it must not be used as a current execution plan.

Source: HPE CIK 1645590, 10-K `0001645590-25-000130`, period ended October 31, 2025, filed December 18, 2025. Original HTML SHA-256 is `8188b88b16d1e2194f5b7ab174ae193d878847f776c23517947850eef7a3a04e`; normalized-text SHA-256 is `2bea530b1357aeec2943231fd3867614505b2e8d20ee6aacddae459244d60bb9`. See the [complete pack](HPE-SOURCE-PACK-2026-09-08.json) for exact cache and source identities.

All offsets below are zero-based Unicode code points in `fa.parse.html_to_text` output, with exclusive ends. They are not HTML byte offsets or indexed passage IDs.

| Location | Actual source and parser result |
| --- | --- |
| `[6039,14352)`, 8,313 characters | Selected as `label:16`, `title:\| Form 10-K Summary \| 163`. Starts with the table-of-contents Item 16/signature entries and continues through Forward-Looking Statements. |
| `[679348,679384)` | True body summary after Item 15, before signatures: `ITEM 16. Form 10-K Summary.` followed by `None.` |

The wrong selection begins:

```text
Item 16. | Form 10-K Summary | 163
Signatures | 164

Table of Content

Forward-Looking Statements
```

The true body is:

```text
ITEM 16. Form 10-K Summary.

None.
```

**Pre-repair cause:** duplicate Item labels used the longest following span to avoid table-of-contents fragments. Here the TOC's last item is followed by a long preamble, so it won over the true short body. A general minimum-length policy cannot justify assigning the preamble to the wrong section. This is not proof that all 18 detected sections were wrong: the exact annual MD&A `[244154,354711)` and risks `[89086,228891)` remain available locally, with their own hashes.

Original minimal local reproduction, using the then-current parser and cached original only:

```bash
.venv/bin/python /tmp/goal-stage35-hpe-source-pack/reproduce_item16.py
```

The [original script](/tmp/goal-stage35-hpe-source-pack/reproduce_item16.py) verifies the original checksum, runs `html_to_text` and `split_items`, asserts the wrong selection and distinct true body, and wrote [exact pre-repair evidence](/tmp/goal-stage35-hpe-source-pack/item16-reproduction.json). It performs no database access, network, ingestion, or source mutation. Its recorded exit 0 meant **defect reproduced**, not parser acceptance. Its old assertion should fail against repaired code; use the verification command below for the current behavior.

## Verified repair

The parser now recognizes explicit contents-page navigation structure: a page-number table column or dot leader. Those entries cannot compete with body headings merely because a long preamble follows. A bare trailing number or ordinary word such as “Civil” is not enough to classify a body heading as a page reference. Existing running body headers remain merged. The final annual Item 16 stops before standalone Signatures, and explicit short `None`, `Not applicable` and `Reserved` bodies are preserved instead of discarded solely for length. The longest-run fallback remains for ambiguous duplicates without recognized contents structure; this bounded repair is not a universal section-detection guarantee.

The real HPE summary is now **`[679348,679382)`**, 34 characters after trimming its trailing blank lines. It contains the actual heading and `None.` only. Full normalized source hashes are unchanged for all three core filings, so the preamble and signatures remain available in the complete document. All **33 pre-existing nondefective sections** are byte-for-byte and offset-identical: seventeen annual sections, eight Q3 sections and eight Q2 sections. The annual now has twenty sections, adding the real short Item 1B and Item 9 disclosures while replacing the false Item 16. All twelve original filing bodies and metadata sidecars are unchanged.

```bash
.venv/bin/python /tmp/goal-stage35-hpe-parser-repair/verify_repair.py
```

[Actual-source verification](/tmp/goal-stage35-hpe-parser-repair/verification.json) and [all-section preservation checks](/tmp/goal-stage35-hpe-parser-repair/all-existing-sections.json) passed. The [focused regression](/tmp/goal-stage35-hpe-parser-repair/parser-regression-corrected.log) passed **174 tests**, including seventeen new body-section cases plus existing parsing, chunking, ingestion fidelity, table and document/search/disclosure service behavior. An initial broader test invocation named nonexistent `test_documents.py`; it ran no tests, and its log is retained separately. The corrected run used `test_documents_api.py` and passed. No product build or deployment was required or performed for this backend parser slice.

The [post-repair three-source preview](/tmp/goal-stage35-hpe-parser-repair/three-source-read-only-preview.json) uses fresh SELECT-only rows and the corrected parser: Q3 **257 passages / 84,095 tokens**, Q2 **262 / 85,655**, annual **623 / 192,989**, totaling **1,142 / 362,739**. The frozen pre-repair preview remains **1,146 / 364,494**. The change removes false Item 16 indexing of the preamble and adds the true short disclosures; the full normalized source is preserved.

HPE still has **23,212 facts, zero stored documents and zero chunks**. All three selected filings retain their failed status and retry counters. Both previews explicitly deny execution authorization. Root must review the repaired source evidence and current bounded plan before any separately authorized indexing; source access, quota and spending were not checked or changed. Full history, the source-linked client task, independent grades, both calendar journeys and desktop/phone research acceptance remain open.
