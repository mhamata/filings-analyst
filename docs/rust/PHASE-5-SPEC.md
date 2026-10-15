# Phase 5 spec: Rust parsing, filing diff and search

Written 2026-10-15 by the Session 2 main loop. Inputs: [build phases](../BUILD-PHASES-and-RUST-PHASE1-HANDOFF.md) row 5, [ingest inventory](INGEST-INVENTORY.md), [phase-1 golden capture](GOLDEN-CAPTURE.md), [calc benchmark](CALC-BENCHMARK-2026-10-15.md). Scope readings: PENDING-APPROVALS Q9. Everything below is **planned** until the progress record says otherwise.

## Client outcome

Filings are parsed, split, chunked and diffed by one fast, exact engine. The same engine runs on the server, in the desktop app and in the browser. So "what changed" between filings is exact and instant, new filings reach clients sooner, and a local cache and search index let the desktop app work offline. Nothing a client has saved or cited changes underneath them: existing documents, chunks and citations stay exactly as they are.

## Acceptance evidence (exit evidence for phase 5)

| # | Requirement | Proof |
|---|---|---|
| R1 | Ingest goldens captured from **current** Python on cached bytes (format `fa-ingest-golden-v1`, `--check`), tier S committed and tier M local with a committed manifest; drift report of current Python against stored rows | `scripts/capture_ingest_golden.py`, `tests/golden/ingest/`, `docs/rust/INGEST-DRIFT-<date>.md` |
| R2 | Companyfacts flatten in Rust equals Python on tier S and M, and equals the `facts` table on the full unique key for the 20 issuers, then all 501 | Report + logs |
| R3 | Submissions → filing records and press-release exhibit pick equal Python for all cached files | Report |
| R4 | 10-K Item 1A heading diff ported exactly (same `ChangesOut` for every 10-K pair of the 20 issuers; API tests pass with the Rust path behind a flag); then extended to 10-K Item 7 and 10-Q risk-factor parts in Python and Rust together, with goldens | Report + API tests |
| R5 | Section split, chunking (cl100k BPE, overlap, headers, parent windows) and inline-XBRL fiscal label exact on tier M, including edge groups | Report |
| R6 | HTML to text: mismatch rate against Python measured on tier M. Go only if exact, or with every difference listed and accepted | Gate report |
| R7 | Local cache: a Rust cache reader makes the same accept/quarantine decisions as `_read_cache`, and a SQLite manifest is built from the cache | Report |
| R8 | Tantivy index over `chunks` in shadow mode: recall@10 and MRR against captured Postgres lists on ≥100 queries plus the `eval/` queries, identical filters, p95 latency | Report |
| R9 | Typed structs and a coarse boundary (one call per filing or per companyfacts blob), with speed measured against Python per stage. Also closes the phase-1 `rust-core-speed` item: `fa-core` analyze gets typed structs and the binding stops converting object by object | Benchmark doc |
| R10 | Python ingest retired path by path: per stage, Rust equals Python for new filings across at least one ingest cycle in shadow mode, then switch. **Production gate**: needs a deploy, so prepared and requested, not done autonomously | PENDING-APPROVALS gate |

## Slices

Order follows the inventory §6: 5.0 goldens → 5.1 facts flatten → 5.2 submissions and exhibit pick → 5.3 heading diff (port, then 10-Q/MD&A extension) → 5.4 section split → 5.5 chunking → 5.6 HTML gate → 5.7 fiscal label → 5.8 cache reader + SQLite manifest → 5.9 tantivy shadow → 5.P analyze speed (typed structs) → 5.10 retirement request.

## Rules

- New pure crate `rust/fa-ingest` (no I/O, native + wasm32), typed structs, plus a native CLI binary for golden and batch runs (`fa-ingest-cli`, reads the cache, writes JSONL). Thin PyO3 wrapper only for a live path, later.
- The cache is read-only: `/Users/zazu/Desktop/Projects/Stock Filing app/.cache/edgar` (37 GB). Never refetch from SEC.
- New crates (`tantivy`, a cl100k BPE crate) are development dependencies fetched from crates.io (covered by the standing authorization). Each slice that adds one checks disk first, uses its own `CARGO_TARGET_DIR` and stops below 3 GB free.
- No database writes; no change to stored documents or chunks.
