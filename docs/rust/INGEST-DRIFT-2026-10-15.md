# Ingest drift: current Python against stored rows (2026-10-15)

Written 2026-10-15 by worker S5.0 (phase 5, slice 5.0, acceptance R1). Everything here is **measured** on the local corpus copy (read-only) and the local EDGAR cache (read-only). Nothing was fixed, re-ingested or written to the database.

**Client outcome.** A Rust ingest will equal the *current* Python (the `fa-ingest-golden-v1` goldens), not the stored rows. This report says how far the stored corpus is from current Python. So the re-ingest decision (inventory section 8, Q1) can rest on evidence: which stored passages, headers and citations would change if a filing were re-ingested today.

## Answer first

| Stage | Population (20 benchmark issuers) | Result |
|---|---|---|
| Companyfacts flatten vs `facts` | 20 issuers, 490,112 rows | **Equal**: same row count and the same full unique key set for 20 of 20 issuers, with every `val` numerically equal. One `frame` differs (a GS filing-fee fact). |
| Submissions → filing records vs `filings` | 797 stored filings | All 797 are in `iter_filings` output, and `form`, `filing_date`, `report_date`, `items` and `primary_doc` are equal. `acceptance_datetime` differs for 23 (F 22, GOLD 1) by exactly the US Eastern UTC offset. |
| Press-release exhibit pick vs `documents` | 417 8-K index files (all cached) | 193 picks equal the stored ex99 filename. All 21 skipped filings pick nothing. 203 failed filings (embedding quota) pick a file. **0 mismatches.** |
| Chunks vs `chunks` | 381 ingested documents, 59,118 stored chunks | **193 exact**, 5 with identical text but a different header, and **183 different** (current Python makes 58,725 chunks). |

Corpus snapshot: 501 companies, 11,362 documents, 20,178 filings, max filing date 2026-09-08. Python 3.14.6 (bs4 4.15.0, lxml 6.1.2 with libxml2 2.14.6, tiktoken 0.14.0). The cached body matches `documents.content_sha256` for all 381 documents, so the bytes are the ones that were ingested.

## 1. Chunks

A document is **exact** when every stored chunk equals the current Python chunk at the same ordinal on all of `ordinal, section_label, section_title, parent_start, parent_end, header, content, token_count`, and the counts agree. It is **text equal, header differs** when counts agree and only `header` differs. Everything else is **different**.

| Form / document | Documents | Exact | Text equal, header differs | Different |
|---|---:|---:|---:|---:|
| 8-K ex99 | 193 | 173 | 1 | 19 |
| 10-Q primary | 137 | 18 | 1 | 118 |
| 10-K primary | 47 | 0 | 3 | 44 |
| 10-K/A primary | 4 | 2 | 0 | 2 |
| **Total** | **381** | **193** | **5** | **183** |

| Issuer | Documents | Exact | Header only | Different | Stored chunks | Python chunks |
|---|---:|---:|---:|---:|---:|---:|
| AAPL | 40 | 20 | 0 | 20 | 2,290 | 2,312 |
| AMZN | 40 | 20 | 0 | 20 | 5,018 | 5,074 |
| DHI | 15 | 8 | 0 | 7 | 2,063 | 2,075 |
| F | 22 | 19 | 0 | 3 | 3,981 | 3,264 |
| GOLD | 25 | 12 | 0 | 13 | 5,872 | 5,906 |
| GOOGL | 41 | 23 | 0 | 18 | 4,621 | 4,570 |
| GS | 20 | 16 | 3 | 1 | 9,587 | 9,587 |
| HOOD | 42 | 11 | 1 | 30 | 9,381 | 9,574 |
| LULU | 1 | 0 | 1 | 0 | 178 | 178 |
| META | 22 | 11 | 0 | 11 | 4,155 | 4,090 |
| MSFT | 22 | 11 | 0 | 11 | 2,760 | 2,762 |
| MU | 20 | 10 | 0 | 10 | 2,349 | 2,289 |
| NVDA | 39 | 11 | 0 | 28 | 4,045 | 4,214 |
| TSLA | 32 | 21 | 0 | 11 | 2,818 | 2,830 |

HD, HPE, JNJ, JPM, LOW and XOM have no ingested documents in the local copy, so they appear only in the facts and submissions comparisons.

### 1.1 Where the difference comes from

`documents.char_len` is `len(text)` at ingest time. Comparing it with the length of today's `html_to_text` output separates parser drift from split, chunk and header drift:

| Class | Text length equal to `char_len` | Text length differs |
|---|---:|---:|
| exact | 193 | 0 |
| text equal, header differs | 5 | 0 |
| different | 146 | 37 |

So **146 of the 183 different documents have the same text length as at ingest**. Their drift comes from section splitting, chunking or the header, not from HTML parsing. Only 37 documents (about 10 percent of 381) point to an `html_to_text` change. Fields that differ in at least one aligned chunk of a different document:

| Field | Different documents |
|---|---:|
| `header` | 183 |
| `content` | 180 |
| `token_count` | 180 |
| `section_label` | 179 |
| `section_title` | 175 |
| `parent_end` | 164 |
| `parent_start` | 163 |

Chunk counts move both ways: current Python has more chunks for 120 documents and fewer for 57, with a median change of +2. The extremes are Ford's three 10-Ks: −246, −237 and −234 chunks.

### 1.2 Examples

| Kind | Document | Stored → now | First difference |
|---|---|---|---|
| Fiscal label dropped from a 10-K header | 0000886982-24-000006 GS 10-K (also 2025, 2026) | 1,072 → 1,072, text equal | `… 10-K (period ended 2023-12-31, FY2023) \| 1: Business …` → `… 10-K (period ended 2023-12-31) \| 1: Business …` |
| Fiscal year changed in a 10-Q header | 0001397187-26-000127 LULU 10-Q | 178 → 178, text equal | `(period ended 2026-08-02, Q2 FY2027)` → `(period ended 2026-08-02, Q2 FY2026)` |
| Subsection suffix added (ex99) | 0001783879-22-000219 HOOD ex99 | 22 → 22, text equal | `… \| PR-0: Press release` → `… \| PR-0: Press release \| EX-99.1` |
| Section relabelled | 0001018724-21-000028 AMZN 10-Q | 159 → 163 | ordinal 155: `PII-6` → `PII-2` |
| Section title changed | 0000882184-22-000024 DHI 10-Q | 174 → 175 | ordinal 0: `FINANCIAL STATEMENTS` → `Financial Statements (unaudited)` |
| Parent windows regrouped | 0001783879-21-000054 HOOD 10-Q | 445 → 476 | ordinal 0: `parent_end` 0 → 3 |
| Large coverage drop | 0000037996-24-000009 F 10-K (also 2025, 2026) | 594 → 348 | Headers lose `FY2023`; stored chunks hold 165,596 tokens and current chunks 94,407, with identical text length (634,585 chars) |

### 1.3 Observations for the candidate-fix list (not fixed)

These are recorded exactly as current Python behaves. The goldens pin them; changing them is a separate, deliberate Python change with a regenerated golden.

1. **Ford 10-K coverage.** In the tier S copy (0000037996-26-000015), `split_items` sections cover 413,846 of 658,730 text characters (63 percent). Item 8 is 436 characters, because Ford prints its financial statements after the signatures. The Item 16 signature boundary (`fa/parse.py split_items`) then leaves them outside every section. For comparison, the other tier S filings' sections cover 94 to 100 percent of their text, except the GS 10-K/A (73 percent: preamble before its only Item). For the same text, the stored chunks hold about 75 percent more tokens (165,596 against 94,407 for the 2023 10-K). That is consistent with an older split that kept this text, but it was not verified chunk by chunk.
2. **10-K fiscal labels.** Current `fiscal_label_for` labels 123 of 137 10-Qs but only 2 of 47 10-Ks (both MU) and 2 of 4 10-K/As (both TSLA). The stored 10-K headers carry `FYyyyy` labels from the earlier code. Every 10-K header in the corpus would change on re-ingest.
3. **LULU fiscal year.** The stored header says `Q2 FY2027` for the quarter ended 2026-08-02; current Python says `Q2 FY2026` (lululemon's fiscal 2026 ends in early 2027, so the current label matches the filer's DEI focus).
4. **Token-cut replacement characters are real.** Current chunking introduces U+FFFD in 18 chunks of 16 documents (mostly Ford 10-Qs and 10-Ks, plus DHI) whose section text has none: hard splits and overlap seeds cut inside a multi-byte character. The tier S `chunking_edge` group pins the same behaviour on synthetic inputs, and the Rust BPE decode must reproduce it.
5. **No special-token text** occurs in the 381 documents (no chunking error). `<|endoftext|>`-style text would make `count_tokens` raise `ValueError` and fail the filing; `chunking_edge` pins that.

## 2. Companyfacts flatten against `facts`

Python side: `facts.load_companyfacts` on the cached companyfacts JSON, with its `executemany` rows captured. "Written" applies the table's `on conflict do nothing` (unique `(cik, taxonomy, concept, unit, start_date, end_date, accession)` nulls not distinct, first occurrence wins). Values are compared as decimals (`Decimal(repr(float))` or the int) against `facts.val`.

| Issuer | Python rows written | `facts` rows | Unique keys equal | Only Python | Only stored | `val` differs | Other fields differ |
|---|---:|---:|---|---:|---:|---:|---|
| AAPL | 25,135 | 25,135 | yes | 0 | 0 | 0 | none |
| AMZN | 29,755 | 29,755 | yes | 0 | 0 | 0 | none |
| DHI | 20,644 | 20,644 | yes | 0 | 0 | 0 | none |
| F | 24,139 | 24,139 | yes | 0 | 0 | 0 | none |
| GOLD | 19,107 | 19,107 | yes | 0 | 0 | 0 | none |
| GOOGL | 20,907 | 20,907 | yes | 0 | 0 | 0 | none |
| GS | 41,121 | 41,121 | yes | 0 | 0 | 0 | frame 1 |
| HD | 21,443 | 21,443 | yes | 0 | 0 | 0 | none |
| HOOD | 8,867 | 8,867 | yes | 0 | 0 | 0 | none |
| HPE | 23,212 | 23,212 | yes | 0 | 0 | 0 | none |
| JNJ | 27,494 | 27,494 | yes | 0 | 0 | 0 | none |
| JPM | 53,595 | 53,595 | yes | 0 | 0 | 0 | none |
| LOW | 25,187 | 25,187 | yes | 0 | 0 | 0 | none |
| LULU | 20,022 | 20,022 | yes | 0 | 0 | 0 | none |
| META | 18,053 | 18,053 | yes | 0 | 0 | 0 | none |
| MSFT | 32,671 | 32,671 | yes | 0 | 0 | 0 | none |
| MU | 27,074 | 27,074 | yes | 0 | 0 | 0 | none |
| NVDA | 27,281 | 27,281 | yes | 0 | 0 | 0 | none |
| TSLA | 24,131 | 24,131 | yes | 0 | 0 | 0 | none |
| XOM | 274 | 274 | yes | 0 | 0 | 0 | none |
| **Total** | **490,112** | **490,112** | **20 of 20** | 0 | 0 | 0 | frame 1 |

- No issuer's cached companyfacts has a duplicate unique key or a skipped fact (null `val` or empty `end`), so emitted equals written for all 20. The tier S `facts_flatten/synthetic-edges` case pins first-wins and the skip rule.
- `fy`, `fp`, `form` and `filed` are equal everywhere. The one `frame` difference is GS `ffd:NrrtvMaxAggtOfferingPric` (USD, end 2026-08-31, accession 0001193125-26-376922). The stored row has `CY2026Q3I`; the current companyfacts carries no frame for it. `on conflict do nothing` never updates a stored row, so a later SEC frame reassignment is not reflected. This is expected behaviour of the idempotent load, not a flatten defect.
- XOM in the local copy is CIK 2115436 with 274 facts; this is the corpus as it stands (the calc golden notes the same thin XOM coverage).

## 3. Submissions → filing records against `filings`

`iter_filings(cik, INGEST_FORMS, since=None)` on the cached submissions base and page files, against every stored `filings` row of the 20 issuers (797 rows).

- **Missing from Python:** 0 of 797.
- **Equal:** `form`, `filing_date`, `report_date`, `items`, `primary_doc` for all 797.
- **`acceptance_datetime`:** 23 differ, F 22 of 40 and GOLD 1 of 25. In every case the stored instant is earlier than today's parse by exactly the US Eastern offset on that date. Examples: 0000037996-24-000008 parses to 2024-02-06 21:08:43 UTC but is stored as 16:08:43 UTC (5 hours, EST); 0001193125-26-380542 parses to 2026-09-02 21:55:23 UTC but is stored as 17:55:23 UTC (4 hours, EDT). The stored rows came from an earlier submissions fetch or an earlier parse. The cache holds only today's bytes, so the cause was not established. `register_filing` never overwrites an existing timestamp, which is why the rows keep the old value.

## 4. Press-release exhibit pick against `documents`

`EdgarClient.find_press_release` on each cached `index.json` of the issuers' registered 8-Ks (417 filings; all index files are cached).

| Outcome | Filings |
|---|---:|
| Stored ex99 filename equals the pick | 193 |
| Filing skipped (`PressReleaseExhibitNotFound`) and the pick is None | 21 |
| No stored document (status failed, embedding quota) and a pick exists | 203 |
| Mismatch of any kind | **0** |

## 5. Risk-heading comparison (recorded, not drift)

`changes_view` reads stored chunks, so the stored rows are its valid input (inventory 5.2). Tier M records 67 comparisons: each issuer's latest pair plus every ingested 10-K selected by accession. Results: 44 `ready`, 20 `insufficient_filings`, 3 `no_headings`. These are goldens for slice 5.3; there is nothing to drift against.

## 6. Reproduction

```sh
# from the worktree root; DATABASE_URL from the main checkout .env, never printed; read-only
python scripts/capture_ingest_golden.py --tier M --corpus --check --drift /path/drift.json
```

- The run takes about 60 s (4 worker processes). It rebuilds the tier M source list from the corpus and re-records the 67 heading-diff query sets, then checks them against `tests/golden/ingest/manifest-tier-m.json` (0 of 2,048 cases differed) and writes the drift JSON this report is built from.
- Logs: `/tmp/s50-tier-m-capture.log` (first capture with drift), `/tmp/s50-tier-m-corpus-check.log` (this report's run).
- Comparison rules are in `scripts/capture_ingest_golden.py` (`chunk_drift`, `facts_drift`, `submissions_drift`, `pick_drift`).
