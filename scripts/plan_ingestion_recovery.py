"""Read-only exact manifest of missing latest registered 10-K/10-Q filings.

Only existing DB rows and cache files are read. No EdgarClient instance,
embedding factory, cache-adoption path, retry claim, or ingestion is invoked.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import psycopg
from psycopg.rows import dict_row

from fa.chunking import SectionAwareSplitter, count_tokens, embedding_input
from fa.config import settings
from fa.edgar_client import EdgarClient
from fa.ingest import fiscal_label_for
from fa.parse import html_to_text, split_items

LATEST_MISSING_SQL = """
with latest as (
    select distinct on (cik, form) * from filings
    where form in ('10-K', '10-Q')
    order by cik, form, filing_date desc, accession desc
)
select f.cik, c.ticker, c.name, c.fiscal_year_end, f.accession, f.form,
       f.filing_date, f.report_date, f.primary_doc, f.status, f.attempt_count,
       f.max_attempts, f.retryable, f.next_retry_at, f.last_attempt_at,
       f.error_code, f.corpus_version_id,
       exists(select 1 from facts x where x.cik=f.cik) as has_facts,
       exists(select 1 from chunks x where x.cik=f.cik) as has_indexed_prose
from latest f join companies c using(cik)
where f.status <> 'ingested'
order by f.filing_date desc, f.cik, f.form, f.accession
"""


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _source_identity(row: dict) -> tuple[str, str]:
    filename = str(row.get("primary_doc") or "")
    # A manifest must not bless malformed filenames or directory traversal as
    # a source identity, even though the cache lookup itself is hash based.
    if not filename or filename != Path(filename).name or "\\" in filename:
        raise ValueError("primary document filename is unavailable or invalid")
    url = EdgarClient.document_url(row["cik"], row["accession"], filename)
    return url, hashlib.sha256(url.encode()).hexdigest()


def inspect_cached_source(row: dict, cache_dir: Path, *, tokenize: bool, max_cache_bytes: int) -> dict:
    result = {"source_url": None, "cache_present": False, "metadata_present": False,
              "cache_bytes": None, "content_sha256": None, "source_verified": False,
              "chunks": None, "embedding_input_tokens": None, "unavailable_reason": None}
    try:
        url, cache_key = _source_identity(row)
        path = cache_dir / cache_key
        metadata_path = path.with_name(f"{path.name}.meta.json")
        result.update(source_url=url, cache_present=path.is_file(), metadata_present=metadata_path.is_file())
        if not result["cache_present"] or not result["metadata_present"]:
            result["unavailable_reason"] = "cached source or verification metadata is missing"
            return result
        result["cache_bytes"] = path.stat().st_size
        if result["cache_bytes"] > max_cache_bytes:
            result["unavailable_reason"] = "cached source exceeds the selected local-read byte limit"
            return result
        if metadata_path.stat().st_size > 65536:
            result["unavailable_reason"] = "cache verification metadata exceeds its size limit"
            return result
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        content = path.read_bytes()
        checksum = hashlib.sha256(content).hexdigest()
        result["content_sha256"] = checksum
        if not isinstance(metadata, dict) or metadata.get("url") != url or metadata.get("status") != 200 or metadata.get("sha256") != checksum:
            result["unavailable_reason"] = "cache verification metadata does not match the source"
            return result
        datetime.fromisoformat(metadata["fetched_at"])
        result["source_verified"] = True
        if not tokenize:
            result["unavailable_reason"] = "tokenization omitted by the selected filing limit"
            return result
        html = content.decode("utf-8")
        text = html_to_text(html)
        documents = SectionAwareSplitter().split_filing(
            split_items(text, row["form"]), company=row["name"], form=row["form"],
            report_date=str(row["report_date"]) if row.get("report_date") else None,
            filing_date=str(row["filing_date"]),
            fiscal_label=fiscal_label_for(row["form"], row.get("report_date"), row.get("fiscal_year_end"), source_html=html, cik=row["cik"]),
        )
        if not documents:
            result["unavailable_reason"] = "cached source produced no indexable chunks"
            return result
        result["chunks"] = len(documents)
        result["embedding_input_tokens"] = sum(count_tokens(embedding_input(document)) for document in documents)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError) as error:
        result["unavailable_reason"] = f"source verification or local parsing failed ({type(error).__name__})"
    return result


def build_manifest(rows, *, audit_id: str, cache_dir: Path, tokenize_limit: int | None = None,
                   max_cache_bytes: int = 64 * 1024 * 1024, generated_at: str | None = None) -> dict:
    if not audit_id.strip():
        raise ValueError("audit_id is required")
    if tokenize_limit is not None and tokenize_limit < 0:
        raise ValueError("tokenize_limit must be nonnegative")
    if max_cache_bytes < 1:
        raise ValueError("max_cache_bytes must be positive")
    unique = {}
    for row in rows:
        if row["form"] not in {"10-K", "10-Q"} or row["status"] == "ingested":
            continue
        accession = str(row["accession"])
        if accession in unique and unique[accession] != row:
            raise ValueError("conflicting rows share an accession")
        unique[accession] = dict(row)
    ordered = sorted(unique.values(), key=lambda row: (str(row["filing_date"]), str(row["cik"]), row["form"], row["accession"]), reverse=True)
    entries = []
    for index, row in enumerate(ordered):
        source = inspect_cached_source(row, cache_dir, tokenize=tokenize_limit is None or index < tokenize_limit,
                                       max_cache_bytes=max_cache_bytes)
        snapshot = {key: (str(value) if isinstance(value, (date, datetime)) else value) for key, value in row.items()}
        snapshot.update(source)
        snapshot["entry_id"] = _digest(snapshot)
        entries.append(snapshot)
    tokenized = [entry for entry in entries if entry["embedding_input_tokens"] is not None]
    known_tokens = sum(entry["embedding_input_tokens"] for entry in tokenized)
    settings_identity = {"embedding_provider": settings.embed_provider, "embedding_model": settings.embed_model,
                         "dimensions": settings.embed_dim, "tokenizer": "cl100k_base",
                         "child_tokens": settings.child_chunk_tokens, "overlap_tokens": settings.child_overlap_tokens,
                         "parent_tokens": settings.parent_window_tokens,
                         "parser_sha256": hashlib.sha256((PROJECT_ROOT / "fa/parse.py").read_bytes()).hexdigest(),
                         "fiscal_header_sha256": hashlib.sha256((PROJECT_ROOT / "fa/ingest.py").read_bytes()).hexdigest(),
                         "splitter_sha256": hashlib.sha256((PROJECT_ROOT / "fa/chunking.py").read_bytes()).hexdigest()}
    manifest = {"schema_version": 1, "audit_id": audit_id.strip(),
                "scope": "latest registered original 10-K and 10-Q per CIK; status other than ingested",
                "read_only": True, "execution_authorized": False, "settings": settings_identity,
                "summary": {"filings": len(entries), "companies": len({entry["cik"] for entry in entries}),
                            "tokenized_filings": len(tokenized), "unavailable_token_counts": len(entries) - len(tokenized),
                            "known_embedding_input_tokens": known_tokens,
                            "total_embedding_input_tokens": known_tokens if len(tokenized) == len(entries) else None},
                "entries": entries}
    manifest["manifest_id"] = _digest(manifest)
    manifest["generated_at"] = generated_at or datetime.now(timezone.utc).isoformat()
    return manifest


def load_rows() -> list[dict]:
    # Set read-only at connection startup; do not call the application's
    # schema/bootstrap connection helper or enter any ingestion path.
    with psycopg.connect(settings.database_url, row_factory=dict_row,
                         options="-c default_transaction_read_only=on -c statement_timeout=45000") as connection:
        return connection.execute(LATEST_MISSING_SQL).fetchall()


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tokenize-limit", type=int, help="Bound local parsing; omitted entries explicitly have unknown tokens")
    parser.add_argument("--max-cache-bytes", type=int, default=64 * 1024 * 1024)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("the output already exists; choose a new audit artifact path")
    if args.tokenize_limit is not None and args.tokenize_limit < 0:
        parser.error("--tokenize-limit must be nonnegative")
    if args.max_cache_bytes < 1:
        parser.error("--max-cache-bytes must be positive")
    result = build_manifest(load_rows(), audit_id=args.audit_id, cache_dir=Path(settings.cache_dir),
                            tokenize_limit=args.tokenize_limit, max_cache_bytes=args.max_cache_bytes)
    # Refuse overwriting an audit artifact; a fresh run needs a fresh output.
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, ensure_ascii=False)
        output.write("\n")
    print(json.dumps({"audit_id": result["audit_id"], "manifest_id": result["manifest_id"], **result["summary"]}))


if __name__ == "__main__":
    main()
