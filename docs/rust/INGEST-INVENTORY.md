# Ingest, diff, search and cache inventory (Rust phase 5 scout)

Written 2026-10-15 by a read-only scout on branch `build/session-2` @ 899e327 (worktree `.claude/worktrees/build-session-2`). Status: **inventory only**. Nothing here is ported, implemented or verified in Rust, and nothing was changed in the repo except this file. All `file:line` references are to this worktree. The local corpus copy was queried with SELECT only (`default_transaction_read_only=on`); no network, no paid calls, no database writes.

**Client outcome.** Phase 5 ("Rust parsing, filing diff and search", `docs/BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md:36`) should give faster ingestion and exact what-changed views. This file says what exists today, what a Rust port must reproduce byte for byte, and which slice proves parity first.

**Evidence labels used below.** *Read* = taken from source. *Measured* = I ran it on the local copy (method in section 9). *Estimate* = arithmetic from a sample; the sample size is stated. *Planned* = a proposal, not built.

## 0. Findings that change the plan

| # | Finding | Evidence | Consequence |
|---|---------|----------|-------------|
| 1 | **Rows in the database cannot serve as goldens for parse and chunk output.** The cached source bytes match `documents.content_sha256` for all 10 sampled filings, but re-running the current Python parser and chunker reproduces the stored chunks exactly for only 4 of 10 (0000815097-25-000052, 0000037996-25-000071, 0001748790-25-000034, 0001193125-25-163805). One more (0000072971-25-000239) has identical text but a longer header (a subsection suffix was added later). Five differ in text and chunk count (for example 0000104169-25-000191: 125 stored chunks against 144 now). | Measured, n = 10, section 5.4. History: `git log fa/parse.py` shows changes on 2026-09-02 and 2026-09-08; `fa/chunking.py` on 2026-09-02; the `Q3 FY2026` header label comes from `fiscal_label_for` (`fa/ingest.py:209`). | Goldens must be captured from the current Python on the cached bytes (the `capture_calc_golden.py` pattern), with a separate drift report against the database. |
| 2 | **Citation and Tier-2 provenance depend on chunk identity.** `pr_facts` carries `source_chunk_id`, `source_start`, `source_end`, `source_text_hash`. `fa/reembed.py:23-94` has to re-link quotes after a re-chunk. `docs/DECISIONS-v1.2.md:548` says indexed passages retain original offsets and hashes. | Read | A Rust ingest must equal current Python exactly, and must not silently rewrite the 11,362 existing documents. Decision needed (section 8, Q1). |
| 3 | **Every body the ingest ever fetched is on disk.** All 11,362 documents rows have a cached body (24.3 GB), plus the primary documents of 3,442 failed 10-K/10-Q filings. Also cached: 501 companyfacts files (1.91 GB), 1,363 submissions files and 10,266 `index.json` files. The cache is 37 GB in one directory. | Measured, joined to `documents` and `filings` (section 4) | Full-corpus parity runs need no network. The offline parse and chunk stages could even run for filings whose embedding failed. |
| 4 | **Companyfacts flattening already agrees with the database on row counts.** For 4 sampled CIKs the cached JSON flattens to exactly the stored row count (27,744; 31,715; 29,755; 25,914). Values are stored as shortest-repr numeric text (no `.0` tails, no exponents in a 37,808-row sample). | Measured, n = 4 companies. This is a probe, not full verification. | Smallest and safest first slice (section 6). |
| 5 | **The only filing diff is a 10-K Item 1A heading comparison.** It uses Jaccard overlap of content words on single-sentence paragraphs. There is no 10-Q diff, no sentence-level or table-level diff, and no `difflib` over filings. The endpoint is typed `form: Literal["10-K"]`, `item: Literal["1A"]` (`api/routes/changes.py:12`). | Read, section 2 | "10-Q/10-K diff" in the phase table is partly new design. Needs a product decision (Q2). The existing algorithm is small, pure and easy to port exactly. |
| 6 | **Lexical search is Postgres full text, not BM25 in Python.** It is the `english` configuration with `ts_rank_cd(..., 1)` over `header || ' ' || content`. Tantivy would change tokenization, stemming and scores. | Read, section 3 | "Match" cannot mean score parity. Acceptance must be recall@k and filter semantics against captured Postgres results. Dense search stays in pgvector. |
| 7 | **The HTML parser is the largest parity risk.** `html_to_text` uses BeautifulSoup with `lxml` (libxml2 2.14.6 in the 3.14 venv) at `fa/parse.py:122`; the inline-XBRL label parser uses BeautifulSoup `html.parser` at `fa/ingest.py:226`. Rust HTML5 parsers recover from malformed markup differently. `fa-core` also targets wasm32, which rules out libxml2 there. | Read, versions Measured | Decide early by measuring mismatch on real filings (slice 5.5 is a go/no-go gate). |
| 8 | **Chunk sizes come from tiktoken `cl100k_base`.** Overlap seeds are built by encoding, slicing token ids and decoding (`fa/chunking.py:166-170`). A cut inside a multi-byte character decodes with replacement characters in Python (`errors="replace"` default). `encode` also raises on text containing special-token strings. | Read | The Rust BPE and decode must reproduce both behaviours. Add an edge-case golden group. |
| 9 | **Row-count estimates in the briefs are stale.** `pg_class.reltuples` gives chunks 1,729,628 and facts 11,996,850; `pg_stat_user_tables.n_live_tup` is 0 for every table (statistics were reset by the restore). Exact `count()` gives chunks 1,827,516 and facts 12,725,113. | Measured | Use the exact counts below. |
| 10 | **Offline crates.** `~/.cargo/registry/src` has `html5ever-0.39.0`, `markup5ever-0.39.0`, `quick-xml-0.42.0`, `regex-1.13.1`, `rusqlite-0.40.2`, `sha2-0.10.9`. It does not have `tantivy`, `tiktoken-rs`, `duckdb` or `libxml`. `rust/Cargo.lock` lists none of these. | Measured (`ls`) | The first tantivy or BPE build needs network access to the crate registry. Disk is also tight (5.3 GB free at the end of this scout; the brief says stop below 3 GB). |

## 1. The Python ingest pipeline end to end

Entry points: `fa/ingest.py:417 ingest_ticker` (lazy, one company; called by `api/services/ingest.py:135 run_ingest`, `scripts/ingest_ticker.py`, `scripts/ingest_sp500.py` and `fa/watcher.py:24,563`), and `fa/ingest.py:320 ingest_filing` (one filing). Configuration comes from `fa/config.py:153-166` (`CACHE_DIR` default `.cache/edgar`, `EMBED_MODEL` `text-embedding-3-small`, `EMBED_DIM` 1536, `CHILD_CHUNK_TOKENS` 350, `CHILD_OVERLAP_TOKENS` 50, `PARENT_WINDOW_TOKENS` 1500, `SEC_RATE_PER_SECOND` 8).

Flow of `ingest_ticker`: ticker map, submissions, upsert company, register filings, load companyfacts, claim each pending filing, then per filing: fetch document, html to text, split into Items, chunk, fetch fiscal label, embed, write.

### 1.1 Stage table

Determinism column: **pure** = same bytes in, same value out, no I/O; **net** = SEC HTTP; **disk** = cache files; **db** = Postgres; **paid** = provider call.

| # | Stage | Module:lines | Public functions | Inputs | Outputs (tables/columns) | Determinism | Existing tests |
|---|-------|--------------|------------------|--------|--------------------------|-------------|----------------|
| S0 | Shared SEC limiter and cached GET | `fa/sec_rate_limit.py:16,66,72`; `fa/edgar_client.py:103-340` | `TokenBucket`, `get_global_sec_limiter`, `EdgarClient.get`, `get_json` | URL, TTL | Cache pair `<sha256(url)>` plus `.meta.json` and `.lock`; bytes | net + disk. Retry set {403,429,5xx}, backoff capped 30 s, `Retry-After` capped 120 s | `test_edgar_client.py` 15, `test_sec_rate_reliability.py` 8 |
| S1 | Ticker map, submissions, filing discovery | `edgar_client.py:342,355,368,54` | `ticker_map` (TTL 1 day), `submissions` (TTL 1 h, older pages TTL 1 day merged by list extend), `iter_filings`, `parse_acceptance_datetime` | `company_tickers.json`, `submissions/CIK##########.json` | dict per filing: accession, form, filing_date, report_date, primary_doc, items, is_xbrl, acceptance_datetime | The JSON-to-dict step is **pure**; the fetch is net | `test_edgar_client.py` (partial) |
| S2 | Register company and filings | `ingest.py:101,115,268,290`; `fa/operations.py:310` | `website_domain`, `upsert_company`, `register_filing`, `register_filings`, `advance_corpus_version` | Submissions dict, `since` | `companies` (cik, ticker, name, fiscal_year_end, website_domain), `company_tickers`, `filings` (accession, cik, form, filing_date, report_date, items, primary_doc, acceptance_datetime, corpus_version_id), `corpus_versions` | db. Filter rule is pure: only `INGEST_FORMS` (`ingest.py:49`); an 8-K only if `items` contains `2.02` | `test_ingestion_integrity.py` 10, `test_ingestion_reliability.py` 18 |
| S3 | Press-release exhibit pick (8-K only) | `edgar_client.py:395,411` | `filing_index`, `find_press_release` | `…/<accession>/index.json` | Chosen exhibit filename (rank 0..5 on metadata then name; ties broken by name) | Selection is **pure** given index.json; fetch is net | `test_edgar_client.py` (partial). Missing exhibit gives skipped status `PressReleaseExhibitNotFound` (`ingest.py:50,339`) |
| S4 | XBRL companyfacts to `facts` | `fa/facts.py:102 load_companyfacts`; `edgar_client.py:453` | `load_companyfacts` | `api/xbrl/companyfacts/CIK##########.json` (TTL 1 h) | `facts` (cik, taxonomy, concept, unit, val numeric, start_date, end_date, fy, fp, frame, form, filed, accession). Skips rows with null `val` or empty `end`. `on conflict do nothing` on the unique key (nulls not distinct) so the first occurrence wins | Flatten is **pure** but fused with the insert in one function; insert is db | `test_ingestion_integrity.py:54` (3-row stub only) |
| S5 | Fetch document body | `edgar_client.py:403,407`; `ingest.py:351` | `document_url`, `document` (decode UTF-8 with `errors="replace"`) | Filing folder URL; cached forever | HTML string | net + disk | covered by S0 tests |
| S6 | HTML to text | `fa/parse.py:87 _table_to_text`, `:120 html_to_text` | `html_to_text` | HTML string | Normalized text; tables become `a | b | c` pipe rows; colspan of period headers repeated up to 6; trailing `)` `%` cells reattached; scripts, styles, `ix:header`, `head`, `display:none` removed; block tags become line breaks; page numbers and "table of contents" lines dropped | **pure** (bs4 4.15.0 + lxml 6.1.2 / libxml2 2.14.6, Python 3.14 venv) | `test_parse.py` 8, `test_parse_body_sections.py` 11, `test_ingest_fidelity.py` (several). All use small hand-written HTML |
| S7 | Section split | `parse.py:147 split_items`, `:205 split_press_release` | both | Text, form | `Section(label, title, text, ordinal)`: "1A" (10-K), "PI-2" / "PII-1A" (10-Q), "PR-n" (press release), fallback "ALL". Drops sections under 200 chars unless explicit "None / Not applicable / Reserved" | **pure** (regex plus `str.isupper/istitle`) | `test_parse.py`, `test_parse_body_sections.py` |
| S8 | Inline-XBRL fiscal label | `ingest.py:142-265` | `fiscal_label_for` (and `_namespace`, `_source_period_end`, `_fiscal_context_matches`) | Raw HTML, form, report_date, CIK | `"FY2026"` or `"Q3 FY2026"` or None. Requires one unambiguous, undimensioned DEI context bound to this CIK and report end; DocumentType must equal the form | **pure** (BeautifulSoup `html.parser`, lowercased attributes such as `contextref`) | `test_ingest_fidelity.py` 17 (many on this) |
| S9 | Chunking | `fa/chunking.py:99 SectionAwareSplitter` (`:122,151,220,252`), `:36 make_header`, `:94 embedding_input` | `split_filing`, `split_text_with_headings`, `make_header`, `embedding_input`, `count_tokens` | Sections, company, form, dates, fiscal label | Per chunk: header, content, section_label, section_title, ordinal, parent_start, parent_end, token_count. Child 350 tokens, overlap 50, parent windows 1,500 tokens, never crossing a section; oversized tables split by tokens with header rows repeated | **pure** (tiktoken 0.14.0 `cl100k_base`) | `test_chunking.py` 8, `test_ingest_fidelity.py` |
| S10 | Embedding | `fa/embeddings.py:25,40,97`; `ingest.py:66,363-367` | `get_embeddings`, `_validate_embedding_batch` | `header + "\n\n" + content` per chunk | 1,536-float vector per chunk, checked for count, dimension and finiteness | **paid** (OpenAI). **Out of scope for Rust** | `test_embedding_integrity.py` 5 |
| S11 | Write | `ingest.py:369-411` | inside `ingest_filing` | Chunks and vectors | `documents` (accession, filename, doc_type, url, char_len, content_sha256, corpus_version_id; upsert), `chunks` (delete then insert all columns plus `embedding`), `filings` (status, ingested_at, content_sha256). `tsv` is a generated column | db, one transaction per filing | `test_ingestion_integrity.py`, `tests/integration/test_database_migrations.py` 6 |
| S12 | Orchestration and state | `ingest.py:417-549`; `fa/ingestion_jobs.py:145-330`; `fa/job_queue.py`; `fa/watcher.py:369,558,715,972`; `fa/public_ingestion.py`; `fa/ingestion_budget.py` | `try_claim_filing`, `mark_filing_failed`, `discover_filings`, `process_jobs`, `run_once` | DB state, budgets, advisory locks | `filings.status/attempt_count/next_retry_at/error_code`, `ingestion_jobs`, `watcher_runs`, `operation_events` | db + net + paid. Stays Python | `test_job_queue.py` 14, `test_watcher.py` 24, `test_public_ingestion_policy.py` 19, `tests/api/test_ingest_route.py` 16 |
| S13 | Tier 2 press-release facts | `fa/tier2.py:635 extract_press_release_facts`, `:757 reconcile…`; `fa/reembed.py:23-166` | LLM extraction over ex99 chunks | Chunks | `pr_facts` (399 rows via estimate, 410 exact) | **paid** model call. Out of scope | `test_tier2.py` 40 |

### 1.2 What readers do with ingest output at query time

These consumers must keep working when the producer changes.

| Consumer | Location | Dependency |
|----------|----------|------------|
| Reader source text | `api/services/documents.py:124-170,247` | Re-reads the cached body, verifies its SHA-256 against `documents.content_sha256` (recorded digest of `html.encode("utf-8")`), then **runs `parse.html_to_text` and `split_items` again**. So the reader also needs the S6 and S7 port, or must call it. Size cap 32 MB (`:28`), LRU of 48 parsed texts (`:106`) |
| Table reader | `fa/tables.py:302 parse_flat_tables`, `:360 parse_tables`, `:974 extract` | Parses the pipe-row text back into tables at query time. Pure, 1,041 lines, tests `test_tables.py` 17, `test_table_extraction.py` 7, `test_table_cells.py` 12, `test_tables_fiscal_identity.py` 28. Candidate for a later slice, not part of the phase-5 text. |
| Metric lookups | `fa/facts.py:322 get_metric`, `:357`, `:387`, `:432`; `_fetch` at `:292` | SQL over `facts`; `pick_canonical` (`:137`) and `derive_q4` (`:250`) are already dispatched to Rust by phase 1 (`@dispatch`, `fa/core_backend.py:358`) |
| Retrieval and parent expansion | `fa/retrievers.py:318-410` | `chunks.ordinal` ranges and `documents.url` |

### 1.3 Measured Python cost of the pure stages (estimate)

Sample: 10 random 2025 filings (5 8-K exhibits, 4 10-Q, 1 10-K), 12.4 MB of HTML, one core, Python 3.14.6, `html_to_text` 1.41 s in total, `split_items` plus `split_filing` 1.38 s in total (`split_items` itself is under 2 ms). That is about 0.23 s per MB of HTML for S6 to S9 combined. Extrapolated to the 24.3 GB of ingested bodies this is about 5,500 s (roughly 1.5 hours single core). Embedding and database time were not measured, so this does **not** say what share of wall-clock per filing Rust can remove.

## 2. Filing diff and "what changed"

### 2.1 Every implementation found

`grep` for difflib, SequenceMatcher, redline, unified_diff, sentence diff and narrative history over `fa/`, `api/`, `eval/`, `scripts/`, `web/src` found exactly one filing-comparison engine. Other hits are unrelated:

| Hit | What it is | Filing diff? |
|-----|-----------|--------------|
| `fa/deltas.py` (211 lines) | Heading-level comparison of two 10-K Items | **Yes, the only one** |
| `api/services/changes.py` (167 lines) | Wraps `deltas.compare` for `GET /api/companies/{ticker}/changes`; adds an "unchanged" list and stable row ids | Yes (same algorithm) |
| `fa/demo_data.py:570-610` | Synthetic demo comparison; reuses `deltas.headings_of` and `compare` | Same algorithm on fake text |
| `fa/graph.py:2722-2735`, `:8289` | Chat route `filing_changes`: `deltas.detect` picks the latest pair, the generator narrates the `CHANGES DETECTED` block | Same algorithm, LLM narration is paid |
| `fa/graph.py:3637` `difflib.SequenceMatcher` | Quote-to-sentence matching for answer verification | No |
| `fa/bridge.py` | Numeric change bridge (why a line moved between periods); already ported to `rust/fa-core/src/bridge.rs` in phase 1 | No (numbers, not text) |
| `api/services/company_disclosures.py` (529 lines) and `web/src/features/company-disclosures/*` | As-reported table history per filing version; `comparison.ts` lines up observed period columns in the browser. Never stitches versions | No text diff |

### 2.2 `deltas` algorithm (read)

1. `latest_filings` (`deltas.py:73`): two newest `ingested` filings of one form with a `report_date`. The API uses its own query (`changes.py:26-41`) that takes one filing per `report_date`, and for a selected accession the one preceding it (`changes.py:52-76`).
2. `section_chunks` (`:81`): all chunks whose `section_label` is in the list (`1A`, or `7` for MD&A via `sections_for` at `:207`). The API reads Item 1A chunks only, capped at 2,500 chunks (`changes.py:17,44-49`).
3. `headings_of` (`:90`): per chunk, split on blank lines, keep paragraphs that are 30 to 320 characters, start uppercase, end with `.` or `?`, hold one sentence (abbreviation-aware regex), contain no `|`, no page header, no `Item N` line. A chunk that begins mid-sentence drops its first paragraph. Duplicates are removed by a casefolded, apostrophe-normalized key.
4. `compare` (`:121`): greedy. For each latest heading, find the best unmatched prior heading by `session_memory.similarity` (token Jaccard, `fa/session_memory.py:20-65`: regex `[a-z0-9][a-z0-9.%$'-]*`, stopword list, set intersection over union). Score at least 0.85 is "kept", 0.5 to 0.85 is "reworded", otherwise "new". Unmatched prior headings are "removed". Ties go to the first candidate (`score > best_score`).
5. `changes.py:111-133` recovers the "unchanged" pairs afterwards with `max(...)` over the remaining headings, which is a second greedy pass that must keep tie order (test `test_changes_api.py:165`).
6. Bounds: 800 headings per side (`changes.py:18`); chat path caps 12 new, 8 removed, 6 reworded (`deltas.py:24-26`).

### 2.3 Endpoints, web features, tests

| Surface | Location |
|---------|----------|
| API | `GET /api/companies/{ticker}/changes?accession=` (`api/routes/changes.py:12`), schema `api/change_schemas.py` (`ChangeRow.status` in added, removed, reworded, unchanged; `similarity`) |
| Web | `web/src/features/changes/ChangesTab.tsx` (106 lines), `useChanges.ts`, `questions.ts` (builds the "explain this row" question); `web/src/features/documents/ReaderComparison.tsx` (selected filing against the prior indexed 10-K) |
| Chat | `fa/graph.py:8289` routes to `filing_changes`; prose answer cites the diff blocks |
| Tests | `tests/test_deltas.py` 5, `tests/api/test_changes_api.py` 19, `tests/api/test_demo_blueprints_api.py` and `tests/test_demo_blueprints.py` (what-changed demo answer) |

Not covered today: 10-Q (labels `PII-1A`, `PI-2` are never requested), sentence or table diffs, character-level redlines. The UI says so explicitly ("not a complete redline", `changes.py:22`).

## 3. Search

### 3.1 How it works today (read)

| Path | Location | Mechanism |
|------|----------|-----------|
| Lexical retriever | `fa/retrievers.py:133-176 LexicalFilingRetriever` | `tsv @@ websearch_to_tsquery('english', q)` ranked by `ts_rank_cd(tsv, …, 1)`, limit `k` (30). If fewer than `min(k, 5)` rows (`LEXICAL_MIN_AND_HITS`, `:125`), tops up with an OR query built by rewriting `plainto_tsquery` text `&` to `\|` (`:130`) |
| Dense retriever | `retrievers.py:93-122 DenseFilingRetriever` | Query embedded with OpenAI (paid), then `order by embedding <=> %s limit k` on the HNSW index with `hnsw.ef_search = 100` and `hnsw.iterative_scan = relaxed_order` inside a savepoint (`:68-90`) |
| Filters | `retrievers.py:46-66 _filter_clause` | `cik`, `form`, `accession`, `section_label` pushed into SQL for both legs |
| Fusion | `retrievers.py:178-222 RrfFusionRetriever` | Reciprocal rank fusion, `rrf_k = 60`, both legs run in threads, results consumed in declared order (dense first) so ties are deterministic; scores replaced by the RRF score; `top_n` 30 |
| Rerank | `retrievers.py:254-305` | Optional `BAAI/bge-reranker-v2-m3` cross-encoder (`USE_RERANK`, default off in `.env.example:31`, dependency in `requirements-rerank.txt`) |
| Parent expansion | `retrievers.py:370-410 expand_parents` | SQL by `(document_id, ordinal between parent_start and parent_end)`; token budget 6,000 |
| Whole-Item read | `retrievers.py:318-367 fetch_section_blocks` | Enumeration questions skip ranking, read an Item in order |
| User keyword search | `api/services/documents.py:507-551 _live_search`, `GET /api/search` (`api/routes/documents.py:50`) | Same FTS, its own SQL: `ts_rank_cd … order by score desc, filing_date desc, ch.id asc limit/offset`, filters ticker (alias-resolved CIKs), form, item (`label` or `like '%-item'`), page size 1 to 50, offset to 1,000. Snippet built in Python (`:474`). No model call |
| In-document find | `documents.py:438 document_find`, `GET /api/documents/{ticker}/{accession}/find` | Literal case-insensitive substring over parsed blocks. No index |
| Entity checks | `fa/graph.py:2506` | `count(*)` of chunks matching a term with `plainto_tsquery`, thresholded by `_ENTITY_MAX_CHUNKS`; then `LexicalFilingRetriever` for rare terms (`:2528`, `:2604`) |
| Economic mentions | `api/services/economic_mentions.py:41-45` | FTS plus a regex post-filter |
| Callers of the hybrid stack | `fa/graph.py:2675,2756,2800`, `fa/agent_graph.py:194` | via `build_hybrid_retriever` (`retrievers.py:225`) |
| Web | `web/src/features/documents/SearchTab.tsx`, `queries.ts:52`, `alerts/sources.ts:46` | calls `/api/search` |

Index facts (Measured): `chunks_tsv_gin` is 473 MB; `chunks_embedding_hnsw` is 14 GB (`m=16, ef_construction=64`); `facts_lookup` is 968 MB. Chunk text averages about 1.19 KB content plus 0.12 KB header in a 0.05 percent block sample (n = 873 chunks, 277 tokens on average).

### 3.2 What tantivy would replace, and what stays

| Replace (planned) | Keep in Postgres/pgvector |
|-------------------|---------------------------|
| `LexicalFilingRetriever` SQL and its OR top-up | `chunks.embedding vector(1536)` and the HNSW index; dense retrieval and its filters |
| `_live_search` ranking and paging for `/api/search` | `chunks` as the system of record (ids are cited everywhere) |
| Entity term-count checks in `graph.py:2506` | Parent expansion SQL (ordinal range reads) |
| Mention pre-filter in `economic_mentions.py` | RRF fusion (a 20-line pure function, can move to Rust unchanged) |
| (Optional) `tsv` generated column and GIN index (473 MB) once the Rust index is trusted | All writes, migrations, corpus versions |

Hard constraints on a tantivy index (read from the code, not tested):
- Tokenization differs. Postgres `english` applies the snowball stemmer, a stop-word list and its own token classes (hyphenated words, numbers, URLs). `websearch_to_tsquery` also supports quoted phrases, `or` and `-`. A tantivy analyzer must be chosen and its differences documented.
- The scores differ by design (cover density with length normalization against BM25). Fusion uses ranks only, so what matters is the top-30 ranking and filters, not score values.
- The filtered fields must be indexed: `cik`, `form`, `accession`, `section_label`, `filing_date`, plus the stored `chunk_id`, `document_id`, `ordinal`.
- The index is derived and rebuildable from `chunks`. Estimate: about 2.4 GB of indexed text (1.83M chunks times 1.3 KB), so an index of the order of 1 to 1.5 GB with positions. This is a guess; it is not measured.

### 3.3 Existing search tests and metrics

`tests/test_retrieval_sql.py` 5 (stubbed SQL), `tests/test_retriever_parallel.py` 1, `tests/test_graph_retrieval_scope.py` 12, `tests/api/test_documents_api.py` 31 (search tests at `:80-106,193-300`), `tests/api/test_document_find_api.py` 13. `eval/retrieval_eval.py` measures recall@5, recall@10 and MRR for dense only, hybrid RRF and hybrid plus rerank; the committed `eval/results/benchmark.json` (generated 2026-08-30) has n = 12 questions (hybrid RRF recall@10 1.0, MRR 0.903). That set is too small to certify a lexical engine swap; a larger query set must be captured (section 5).

## 4. Local cache on disk

| Item | Value |
|------|-------|
| Path (main checkout) | `/Users/zazu/Desktop/Projects/Stock Filing app/.cache/edgar` (from `CACHE_DIR=.cache/edgar`, `fa/config.py:154`). Other worktrees: `build-session-1/.cache` 0 B, `codex-local-changes-review-81fdc3/.cache` 19 MB, `build-session-2/.cache` absent |
| Size (`du -sh`) | **37 GB**, 88,934 files in one flat directory |
| Layout | Per URL: content file named `sha256(url)` (hex), sidecar `<name>.meta.json` and an empty `<name>.lock`. Metadata keys: `url`, `fetched_at`, `sha256`, `status` (200), `validators` (etag, last_modified, content_type, content_length), plus `adopted_legacy_entry` for older files (`edgar_client.py:176-232`). Corrupt pairs are renamed `*.corrupt-<uuid>` (none present). Writes are atomic and fsynced |
| Counts | 29,641 `.meta.json`, 29,641 `.lock`, 29,652 content files (11 content files have no sidecar and are adopted on first read) |
| Freshness window | `fetched_at` 2026-08-30 to 2026-09-26 |
| Production | `fly.toml:21` sets `CACHE_DIR=/data/edgar` on the `edgar_sources` volume (`:100`). `docs/PRODUCTION.md:172-179` describes the image allowlist as 276 indexed documents and 353 body/receipt pairs (607 MB). Not re-verified here |
| Not a cache | The "214 available cache body/metadata pairs" in `docs/goal-progress.json:412` is the research-benchmark's nominated-issuer subset (20 issuers), not the whole directory |

Cache content by kind (Measured by reading every `.meta.json` and `stat` of its body):

| Kind | Files | Total | Median | Largest |
|------|------:|------:|-------:|--------:|
| Filing HTML documents | 17,464 | 36.77 GB | 1.45 MB | 26.2 MB |
| Companyfacts JSON (501 companies) | 501 | 1.91 GB | 3.81 MB | 9.2 MB |
| Submissions JSON (base and `-submissions-NNN` pages) | 1,363 | 0.30 GB | 167 KB | 4.6 MB |
| Filing `index.json` (one per 8-K) | 10,266 | 0.03 GB | 2 KB | under 0.1 MB |
| Ticker map | 1 | 0.8 MB | | |
| EDGAR full-text-search results | 41 | 1 MB | | |
| Form 4 XML | 5 | under 0.1 MB | | |

Coverage joined to the database (Measured, exact join on `(cik, accession folder, filename)`):

| Population | Rows | Body in cache |
|------------|-----:|--------------:|
| `documents` rows (ingested), 8-K ex99 | 4,892 | 4,892 |
| `documents` rows, 10-Q primary | 4,809 | 4,809 |
| `documents` rows, 10-K primary | 1,602 | 1,602 |
| `documents` rows, 10-K/A and 10-Q/A | 48 + 11 | 59 |
| Failed 10-K, 10-K/A, 10-Q, 10-Q/A filings (primary doc) | 849 + 21 + 2,563 + 9 = 3,442 | 3,442 |
| Total bodies behind `documents` | 11,362 | 11,362 (24.3 GB) |

The Reader (`documents.py:124`) is a second consumer of this exact layout, so any Rust cache must either keep the layout or keep a compatibility reader. A local SQLite manifest (planned) would hold about 29.6k rows (url, sha256, size, fetched_at, kind, cik, accession, filename) and replace the need to open 29.6k sidecar files to list or audit the cache.

## 5. Golden corpus proposal (planned)

### 5.1 Principles

- Format: a new `fa-ingest-golden-v1`, modelled on `fa-golden-v1` (`docs/rust/GOLDEN-CAPTURE.md`): one writer script (`scripts/capture_ingest_golden.py`, planned), `--check`, no database unless `--corpus`, provenance lines `python` and `source_commit` excluded from comparison, captured under Python 3.14.6 and 3.12.x (libxml2 may differ between wheels; only the 3.14 venv was inspected).
- Input is bytes from the cache (never refetched). Output is what the current Python produces. The database is used only for a drift report and for stages whose truth is the database (facts, filings, exhibit pick).
- Big inputs are referenced by `sha256(url)` plus the content digest in a committed manifest; small representative inputs are committed gzip-compressed.

### 5.2 Stages with deterministic golden outputs

| Group | Input | Output | Source of truth | Offline? |
|-------|-------|--------|-----------------|----------|
| `facts_flatten` | companyfacts JSON bytes | Ordered, deduplicated rows (taxonomy, concept, unit, val text, start, end, fy, fp, frame, form, filed, accn) | Current Python **and** the `facts` table (counts matched on 4 of 4 CIKs) | Yes |
| `submissions_filings` | submissions base plus page files | `iter_filings` dicts for forms in `INGEST_FORMS`, since a date | Python; `filings` table cross-check (20,178 rows) | Yes |
| `press_release_pick` | `index.json` | Exhibit filename or None | Python; `documents.filename` for 4,892 ex99 rows | Yes |
| `html_to_text` | HTML bytes | Text (length, sha256, full text for the small set) | Current Python only (database drifted) | Yes |
| `split_items` / `split_press_release` | Text | (label, title, ordinal, length, sha256) per section | Current Python | Yes |
| `fiscal_label` | HTML, form, report_date, cik | Label or None | Current Python | Yes |
| `chunking` | Sections plus company, form, dates, label | Chunk rows: ordinal, section_label, section_title, parent_start, parent_end, header, content, token_count (embedding input is derived) | Current Python | Yes |
| `heading_diff` | Chunk rows of two 10-Ks (Item 1A) | `ChangesOut.rows` and counts | Current Python on **stored** chunk text, so database chunks are a valid input here | Yes (rows can be exported once) |
| `search` | Query, filters | Top-30 `chunk_id`s and ranks from `ts_rank_cd`, AND/OR top-up flag, fused order | Postgres (read-only) | **No**: needs the database; capture once into a file |

### 5.3 Sizes

| Tier | Contents | Raw | Compressed | Where |
|------|----------|----:|-----------:|-------|
| S (committed) | 6 to 8 filings (2 small ex99, 1 large ex99, 2 10-Q including an inline-XBRL one, 2 10-K including one over 4 MB) plus 2 companyfacts files; expected outputs as above (full text only for 2 small documents, digests for the rest) | about 10 MB HTML + 8.4 MB JSON + 4 to 8 MB outputs | about 3 to 5 MB (HTML compresses 19:1 in a 3.0 MB 10-Q sample; companyfacts 14:1) | `tests/golden/ingest/` (precedent: `tests/golden/calc` is 20 MB) |
| M (local, manifest committed) | The 20 benchmark issuers (the tickers in `tests/golden/calc/statements_*`: aapl amzn dhi f gold googl gs hd hood hpe jnj jpm low lulu meta msft mu nvda tsla xom): 20 companyfacts, 381 ingested documents (47 10-K, 4 10-K/A, 137 10-Q, 193 ex99) | Companyfacts 73.4 MB (Measured), bodies about 450 MB (estimate from medians 2.6 / 1.8 / 0.36 MB), 490,112 fact rows, 59,118 chunks (Measured) | Companyfacts 5.1 MB (Measured), bodies about 25 MB (estimate); outputs as digests per filing, about 100 KB | Cache directory plus a manifest of sha256 values |
| L (local, run-only) | Entire cache: 11,362 ingested plus 3,442 failed-filing bodies, 501 companyfacts | 24.3 GB + 3.5 GB (estimate for the failed set) bodies, 1.91 GB facts, 12.7M fact rows, 1.83M chunks | n/a | Reports only, never committed |

Python capture time for tier L: about 1.5 hours single core for ingested bodies (estimate in 1.3); companyfacts JSON loads in about 0.02 s per company (Measured, n = 4).

### 5.4 Drift probe (Measured, n = 10)

Ten filings with `filing_date` in 2025 were chosen with `random.seed(7)` from ingested documents. Per filing I re-ran `html_to_text`, `split_items` or `split_press_release`, `fiscal_label_for` and `SectionAwareSplitter.split_filing` on the cached bytes and compared with the stored `chunks`.

| Accession | Form / type | Stored | Now | Result |
|-----------|-------------|-------:|----:|--------|
| 0000815097-25-000052 | 10-Q | 95 | 95 | identical |
| 0000037996-25-000071 | 8-K ex99 | 42 | 42 | identical |
| 0001748790-25-000034 | 8-K ex99 | 41 | 41 | identical |
| 0001193125-25-163805 | 8-K ex99 | 162 | 162 | identical |
| 0000072971-25-000239 | 8-K ex99 | 51 | 51 | text identical, header now has a subsection suffix (`\| EX-99.3`) |
| 0000104169-25-000191 | 10-Q | 125 | 144 | header now carries `Q3 FY2026`; section text and chunk count differ |
| 0001108524-25-000027 | 8-K ex99 | 41 | 46 | text and chunk count differ (`char_len` differs) |
| 0000092122-25-000078 | 8-K ex99 | 34 | 40 | text and chunk count differ |
| 0001283699-25-000012 | 10-K | 442 | 482 | text and chunk count differ |
| 0001628280-25-049927 | 10-Q | 195 | 223 | text and chunk count differ |

## 6. Recommended phase-5 slice order (planned)

Each slice gets a client outcome and acceptance evidence before code, per `AGENTS.md`. Slices 5.1 to 5.4 and 5.7 need no HTML parser decision.

| Slice | Content | Acceptance evidence | Why this position |
|-------|---------|---------------------|-------------------|
| 5.0 | `scripts/capture_ingest_golden.py`, tier S goldens, drift report against the database | `--check` is green on 3.14 and 3.12; drift report committed with counts | Without it nothing downstream is checkable; Python-only, no Rust |
| 5.1 | **Companyfacts flatten** in Rust (bytes to typed rows) | Tier S exact; tier M: 490,112 rows equal to `facts` for the 20 issuers on the full unique key and on normalized decimal `val`; then all 501 | Smallest pure function; JSON only; independent truth in the database; numeric text and first-occurrence-wins rules are the only traps |
| 5.2 | **Submissions to filing records** and **press-release exhibit pick** | Equal to `iter_filings` for all 1,363 cached files; exhibit pick equals `documents.filename` for the 4,892 ex99 rows | JSON only; closes the discovery front end |
| 5.3 | **Heading diff** (`headings_of`, `compare`, the unchanged-pair recovery, row ids) | Same `ChangesOut` for every 10-K pair of the 20 issuers; the 19 API tests pass with the Rust path behind a flag | Pure, tiny, uses chunk text that exists today, and is a user-visible win ("exact what-changed") |
| 5.4 | **Section split** (`split_items`, `split_press_release`) | Exact on Python-captured text for tier M | Regex plus Python string predicates; `fa-core` already has CPython character tables (`rust/fa-core/src/pychar.rs`, `unicode_tables.rs`) |
| 5.5 | **Chunking** (BPE cl100k, splitter, headers, parent windows) | Exact on Python-captured sections for tier M, including edge groups: replacement characters at token cuts, special-token text, tables over 350 tokens | Pure and CPU-heavy (the biggest share of Python time besides parsing). BPE crate choice needs network (Q5) |
| 5.6 | **HTML to text** | Gate: report the mismatch rate against Python on tier M. Go only if exact (or differences are listed and accepted) | Highest risk; do it after 5.4 and 5.5 so the cost of failure is bounded and the rest is already shipped |
| 5.7 | **Inline-XBRL fiscal label** | Exact label or None on tier M | Needs the html.parser tree behaviour, not lxml; small |
| 5.8 | **Cache reader and SQLite manifest** | Same accept/quarantine decisions as `_read_cache` (`edgar_client.py:234`) on a seeded set of good, truncated and mismatched pairs; manifest rows equal 29,641 | Local-first foundation for the desktop app and for the Reader |
| 5.9 | **Tantivy index** built from `chunks`, queried in shadow mode beside Postgres | Recall@10 and MRR against the captured Postgres result lists on at least 100 queries (and the 12 in `eval/`), filter equality, p95 latency | Last of the data slices because acceptance is statistical, not exact |
| 5.10 | Retire Python path by path | Per stage: Rust output equals Python for new filings for at least one ingest cycle in shadow mode, then switch | Gate on Q1 |

### 6.1 Pure functions (fa-core-style crate) versus I/O

| Pure (put in a no-I/O crate, native plus wasm) | I/O-bound (separate crate or stays Python) |
|-----------------------------------------------|---------------------------------------------|
| Companyfacts flatten, submissions to records, exhibit pick, filing filter | SEC HTTP, token bucket, retries (Python `requests`; Rust only if the gateway takes it over) |
| `html_to_text`, `split_items`, `split_press_release`, `fiscal_label_for`, chunker, BPE, `make_header`, `embedding_input` | Embedding calls (paid, stays Python) |
| `headings_of`, `compare`, Jaccard, row ids, RRF fusion | Postgres writes, job queue, advisory locks, corpus versions |
| Cache entry verification (given bytes plus metadata) | Cache file reads/writes, SQLite manifest, tantivy index files |

### 6.2 Avoid the phase-1 performance trap

`docs/rust/CALC-BENCHMARK-2026-10-15.md` found Rust `analyze` slower because of the dynamic `PyValue`/`PyDict` model and per-object argument conversion (about 6.3 ms per company). For ingest:
- Use concrete typed structs (`FactRow`, `FilingRecord`, `Section`, `Chunk`), not `PyValue`.
- Make the boundary coarse: one call per filing (bytes in, one serialized buffer out) or one call per companyfacts blob. A filing is about 1.5 MB in and about 250 KB out, so one conversion per filing, not per row.
- Prefer a native CLI (`fa-ingest`) that reads the cache and writes JSONL for goldens and batch runs, and a thin PyO3 wrapper only for the live path. The golden runs then measure Rust itself, not the binding.

## 7. Database sizes and schemas (Measured, local copy)

Exact counts (`select count(...)`) next to the planner's `reltuples`, which is stale. Sizes from `pg_total_relation_size`. `n_live_tup` is 0 for all tables because statistics were reset by the restore, so do not use it.

| Table | Exact rows | `reltuples` | Total | Heap | Indexes |
|-------|-----------:|------------:|------:|-----:|--------:|
| `chunks` | 1,827,516 | 1,729,628 | 31 GB | 2,510 MB | 15 GB (HNSW 14 GB, GIN 473 MB) |
| `facts` | 12,725,113 | 11,996,850 | 6,178 MB | 2,043 MB | 4,135 MB |
| `filings` | 20,178 | 18,402 | 17 MB | 7.9 MB | 10 MB |
| `documents` | 11,362 | 10,972 | 4.2 MB | 2.9 MB | 1.3 MB |
| `companies` / `company_tickers` | 501 / 501 | same | 128 kB / 176 kB | | |
| `pr_facts` | 410 | 399 | 464 kB | | |
| `corpus_versions` | not counted | 12,105 | 2.2 MB | | |

Filings by status (Measured): ingested 11,362, failed 6,100, skipped 2,716. All skipped are 8-Ks with `PressReleaseExhibitNotFound`. The failed set is almost entirely `RateLimitError` (provider quota; 5,950 of 6,100), then `APIConnectionError` (148) and `AuthenticationError` (2). Forms: 8-K 10,266, 10-Q 7,372, 10-K 2,451, 10-K/A 69, 10-Q/A 20. Filing dates run 2021-08-30 to 2026-09-08. Documents: 6,470 primary (264 KB mean `char_len`), 4,892 ex99 (37 KB mean). Chunks per ingested document average about 161. Facts sample (n = 25,472): 36 percent instant (null `start_date`), 40 percent carry a `frame`, taxonomies us-gaap 99.5 percent, dei, ecd, srt, ffd.

### 7.1 Ingest-output table schemas (from `information_schema`, with migrations in `sql/001..015`)

| Table | Columns (type, null) |
|-------|----------------------|
| `facts` | `id` bigserial; `cik` bigint not null; `taxonomy` text not null; `concept` text not null; `unit` text not null; `val` numeric not null; `start_date` date; `end_date` date not null; `fy` int; `fp` text; `frame` text; `form` text; `filed` date; `accession` text. Unique (cik, taxonomy, concept, unit, start_date, end_date, accession) **nulls not distinct**. Indexes `facts_lookup (cik, concept, unit, end_date)`, `facts_frame (concept, frame)` |
| `chunks` | `id` bigserial; `document_id` bigint not null (fk, cascade); `accession` text not null; `cik` bigint not null; `form` text not null; `report_date` date; `filing_date` date not null; `section_label` text; `section_title` text; `ordinal` int not null; `parent_start` int not null; `parent_end` int not null; `header` text not null; `content` text not null; `token_count` int not null; `embedding` vector(1536) not null; `tsv` tsvector generated (`to_tsvector('english', coalesce(header,'') \|\| ' ' \|\| content)`) stored; `corpus_version_id` bigint. Unique (document_id, ordinal). Indexes: pkey, `(accession, ordinal)`, `(cik, form, report_date)`, HNSW cosine, GIN on `tsv` |
| `documents` | `id` bigserial; `accession` text not null; `filename` text not null; `doc_type` text not null (`primary` or `ex99`); `url` text not null; `char_len` int; `content_sha256` text; `corpus_version_id` bigint. Unique (accession, filename) |
| `filings` | `accession` text pk; `cik` bigint not null; `form` text not null; `filing_date` date not null; `report_date` date; `items` text; `primary_doc` text; `status` text not null default `pending`; `ingested_at` timestamptz; `attempt_count` int; `last_attempt_at`; `next_retry_at`; `error_code`; `error_detail`; `content_sha256`; `corpus_version_id`; `retryable` bool; `max_attempts` int; `acceptance_datetime` timestamptz |
| `companies` | `cik` bigint pk; `ticker` text not null; `name` text not null; `fiscal_year_end` text (MMDD); `added_at` timestamptz; `website_domain` text |
| `company_tickers` | `ticker` text pk; `cik` bigint; `is_primary` bool; `added_at` |
| `pr_facts` | `id`; `cik`; `accession`; `metric`; `period_label`; `end_date`; `val` numeric; `unit`; `confidence` real; `source_chunk_id` fk chunks; `source_start`, `source_end` int; `source_text_hash`; `extraction_version`; `model`; `prompt_hash`; `reconciliation_status`; `reconciled_fact_id`; `difference_ratio`; `reconciled_at`; `corpus_version_id`; `metadata` jsonb |

## 8. Decisions needed from the user

1. **Re-ingest policy.** Rust output will equal current Python, not the stored rows (finding 1). Is the plan "new filings only; existing 11,362 documents untouched", or a full re-chunk with Tier-2 relinking and a citation-id migration? Recommendation: new filings only, plus a published drift report.
2. **What is "10-Q/10-K diff"?** Today: 10-K Item 1A heading overlap. Options: (a) port as is, (b) extend to 10-K MD&A (`7`) and 10-Q `PII-1A`/`PI-2` with the same algorithm, (c) add sentence or table diffs (new design; needs its own acceptance standard). Recommendation: (a) in slice 5.3, then decide (b) or (c) on evidence.
3. **Search acceptance.** Agree that tantivy is accepted on recall@10 and MRR against captured Postgres lists (at least 100 queries) plus identical filters, not on score parity, and that dense search and `chunks` stay in Postgres.
4. **HTML parser.** html5ever (pure Rust, wasm-capable, locally vendored, but different error recovery) against a libxml2 binding (closest to lxml, but native-only and a C dependency). Recommendation: measure html5ever first in slice 5.6; accept it only if exact or if differences are enumerated.
5. **Network for crates and disk.** Approve fetching `tantivy`, a cl100k BPE crate (for example `tiktoken-rs`) and optionally `libxml` into a separate `CARGO_TARGET_DIR`. Disk has 5.3 GB free; the brief's floor is 3 GB.
6. **Local cache backend.** SQLite (`rusqlite` is already vendored) for the manifest and a staging table of parsed, not yet embedded chunks (`chunks.embedding` is `not null`, so unembedded chunks cannot live in Postgres). DuckDB only if analytic scans over facts are wanted later. Recommendation: SQLite.

## 9. Method and reproduction

Read: `fa/{edgar_client,facts,ingest,parse,chunking,embeddings,retrievers,deltas,session_memory,tables,reembed,watcher,ingestion_jobs}.py`, `api/services/{changes,documents,company_disclosures,ingest,economic_mentions}.py`, `api/routes/*.py`, `sql/001_schema.sql`, `sql/002_indexes.sql`, `docs/DECISIONS-v1.2.md`, `docs/rust/GOLDEN-CAPTURE.md`, `CALC-BENCHMARK-2026-10-15.md`.

Measured with throwaway scripts in the session scratchpad (not committed; each opened the database read-only and the cache read-only):
1. Table sizes and indexes: `pg_class`, `pg_stat_user_tables`, `pg_total_relation_size`, `information_schema.columns`, `pg_indexes`; exact counts with `count(id)` (facts 1.1 s, chunks 3.2 s).
2. Cache census: scanned all `.meta.json` files, classified by URL pattern, `stat` of each body; joined to `documents` and `filings` by `(cik, 18-digit accession folder, filename)`.
3. Drift probe (section 5.4) and timings (section 1.3): 10 filings, `random.seed(7)`.
4. Companyfacts probe: 4 random CIKs (`random.seed(3)`), flatten with the same skip and key rules as `load_companyfacts`, compare unique-key count with `count(*)`.
5. Sizes for section 5.3: gzip level 6 over the 20-issuer companyfacts files; medians and 90th percentiles of cached body sizes by form.
6. Versions: Python 3.14.6, lxml 6.1.2 with libxml2 2.14.6, bs4 4.15.0, tiktoken 0.14.0 (the `cl100k_base` file was already in the OS temp directory, so no download occurred).

Not done: exact verification of any Rust behaviour (none exists); production database inspection; timing of embedding or database writes; any measurement of tantivy; comparison under Python 3.12.
