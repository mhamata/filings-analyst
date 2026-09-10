"""Preview one audited filing recovery; execution requires a separate plan ID.

Default operation only reads the selected corpus row and existing SEC cache.
No ticker discovery, source downloads, fact refreshes or Tier 2 work occur.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import psycopg
from pgvector.psycopg import register_vector

from fa.chunking import SectionAwareSplitter, count_tokens, embedding_input
from fa.config import settings
from fa.ingest import fiscal_label_for
from fa.ingestion_budget import IngestionBudget, IngestionBudgetError, add_budget_arguments, require_budget
from fa.ingestion_recovery import RecoveryBlocked, RecoveryPlan, content_id, execute_recovery
from fa.parse import html_to_text, split_items
from scripts import plan_ingestion_recovery as planner

SNAPSHOT_FIELDS = (
    "cik", "ticker", "name", "fiscal_year_end", "accession", "form", "filing_date",
    "report_date", "primary_doc", "status", "attempt_count", "max_attempts", "retryable",
    "next_retry_at", "last_attempt_at", "error_code", "corpus_version_id", "has_facts", "has_indexed_prose",
)
CURRENT_SQL = """
select to_jsonb(selected) from (
  select f.cik, c.ticker, c.name, c.fiscal_year_end, f.accession, f.form,
         f.filing_date, f.report_date, f.primary_doc, f.status, f.attempt_count,
         f.max_attempts, f.retryable, f.next_retry_at, f.last_attempt_at,
         f.error_code, f.corpus_version_id,
         exists(select 1 from facts x where x.cik=f.cik) as has_facts,
         exists(select 1 from chunks x where x.cik=f.cik) as has_indexed_prose,
         exists(select 1 from documents x where x.accession=f.accession) as has_documents,
         exists(select 1 from chunks x where x.accession=f.accession) as has_chunks,
         not exists(select 1 from filings newer where newer.cik=f.cik and newer.form=f.form
             and (newer.filing_date, newer.accession) > (f.filing_date, f.accession)) as latest_registered
  from filings f join companies c using(cik) where f.accession=%s
  {row_lock}
) selected
"""


def _snapshot(row: dict) -> dict:
    result = {key: row[key] for key in SNAPSHOT_FIELDS}
    # Old audit artifacts used str(datetime), while Postgres JSON uses T.
    # Normalize the representation without weakening date/time equality.
    for key in ("filing_date", "report_date", "next_retry_at", "last_attempt_at"):
        value = result[key]
        if value is not None:
            parser = datetime.fromisoformat if key.endswith("_at") else date.fromisoformat
            result[key] = parser(str(value)).isoformat()
    return result


def selected_entry(manifest: dict, manifest_id: str, entry_id: str) -> dict:
    if not isinstance(manifest, dict):
        raise RecoveryBlocked("The manifest must be a saved audit object.")
    expected = {key: value for key, value in manifest.items() if key not in {"manifest_id", "generated_at"}}
    if (manifest.get("schema_version") != 1 or manifest.get("manifest_id") != manifest_id
            or content_id(expected) != manifest_id or manifest.get("execution_authorized") is not False
            or manifest.get("read_only") is not True):
        raise RecoveryBlocked("The immutable audited manifest does not match its approved identifier.")
    entries = manifest.get("entries")
    if (not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries)
            or len({entry.get("accession") for entry in entries}) != len(entries)):
        raise RecoveryBlocked("The manifest contains duplicate or invalid filing entries.")
    matching = [entry for entry in entries if entry.get("entry_id") == entry_id]
    if len(matching) != 1:
        raise RecoveryBlocked("Select exactly one audited entry ID.")
    entry = matching[0]
    if content_id({key: value for key, value in entry.items() if key != "entry_id"}) != entry_id:
        raise RecoveryBlocked("The selected entry does not match its audit hash.")
    if (entry.get("form") not in {"10-K", "10-Q"} or entry.get("status") != "failed"
            or entry.get("source_verified") is not True
            or isinstance(entry.get("embedding_input_tokens"), bool)
            or not isinstance(entry.get("embedding_input_tokens"), int)
            or entry["embedding_input_tokens"] <= 0):
        raise RecoveryBlocked("Recovery requires a failed original 10-K/10-Q with a verified source and exact positive token count.")
    return entry


def current_row(connection, accession: str, *, lock_row: bool = False, allow_historical: bool = False) -> dict:
    if not isinstance(allow_historical, bool):
        raise RecoveryBlocked("The historical-filing selection policy must be an explicit boolean.")
    row = connection.execute(CURRENT_SQL.format(row_lock="for update of f" if lock_row else ""), (accession,)).fetchone()
    if not row:
        raise RecoveryBlocked("The selected filing is no longer registered.")
    value = row[0]
    if not isinstance(value.get("latest_registered"), bool):
        raise RecoveryBlocked("The selected filing's current latest-registration status cannot be confirmed.")
    if value["has_documents"] or value["has_chunks"] or not allow_historical and not value["latest_registered"]:
        raise RecoveryBlocked("The selected filing is already partly indexed or is no longer the latest registered exact form.")
    return value


def prepare_plan(connection, *, manifest: dict, manifest_id: str, entry_id: str,
                 budget: IngestionBudget, cache_dir: Path, lock_row: bool = False,
                 allow_historical: bool = False) -> RecoveryPlan:
    entry = selected_entry(manifest, manifest_id, entry_id)
    current = current_row(connection, entry["accession"], lock_row=lock_row, allow_historical=allow_historical)
    if _snapshot(current) != _snapshot(entry):
        raise RecoveryBlocked("The filing or company coverage changed since the audit; prepare a fresh manifest.")
    if (isinstance(current["attempt_count"], bool) or not isinstance(current["attempt_count"], int)
            or current["attempt_count"] < 0 or not isinstance(current["max_attempts"], int)
            or current["max_attempts"] < 1):
        raise RecoveryBlocked("The current retry history is invalid.")
    require_budget(budget, model=settings.embed_model, provider=settings.embed_provider)
    if budget.dispatches or budget.reserved_input_tokens or budget.reserved_usd:
        raise RecoveryBlocked("A recovery preview requires a fresh, unused allowance.")
    # Reuse the existing read-only planner's exact parser/config identity and
    # source verification, without invoking a cache adoption or download path.
    planner_row = _snapshot(current)
    for key in ("filing_date", "report_date"):
        planner_row[key] = date.fromisoformat(planner_row[key]) if planner_row[key] else None
    refreshed = planner.build_manifest([planner_row], audit_id=manifest["audit_id"], cache_dir=cache_dir)
    if refreshed["settings"] != manifest["settings"]:
        raise RecoveryBlocked("The embedding model, dimensions, parser, fiscal headers, splitter or chunk settings changed since the audit.")
    source = refreshed["entries"][0]
    keys = ("source_url", "cache_bytes", "content_sha256", "source_verified", "chunks", "embedding_input_tokens")
    if any(source[key] != entry[key] for key in keys) or source["unavailable_reason"]:
        raise RecoveryBlocked("The cached source or its exact embedding workload changed since the audit.")
    _, cache_key = planner._source_identity(entry)
    raw = (cache_dir / cache_key).read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["content_sha256"]:
        raise RecoveryBlocked("The cached source changed while it was being verified.")
    # Fail closed on invalid UTF-8 instead of letting replacement characters
    # silently change the approved source bytes passed to the storage engine.
    html = raw.decode("utf-8")
    documents = SectionAwareSplitter().split_filing(
        split_items(html_to_text(html), entry["form"]), company=entry["name"], form=entry["form"],
        report_date=entry["report_date"], filing_date=entry["filing_date"],
        fiscal_label=fiscal_label_for(entry["form"], planner_row["report_date"], entry["fiscal_year_end"], source_html=html, cik=entry["cik"]),
    )
    texts = tuple(embedding_input(document) for document in documents)
    tokens = sum(count_tokens(text) for text in texts)
    if len(texts) != entry["chunks"] or tokens != entry["embedding_input_tokens"]:
        raise RecoveryBlocked("The exact embedding payload no longer matches the audited workload.")
    cost = Decimal(tokens) * budget.input_usd_per_million / Decimal(1_000_000)
    if tokens > budget.max_input_tokens or cost > budget.max_usd:
        raise RecoveryBlocked("The selected filing exceeds the explicitly supplied embedding allowance.")
    details = {"schema_version": 1, "audit_id": manifest["audit_id"], "manifest_id": manifest_id,
               "entry_id": entry_id, "snapshot": _snapshot(current), "settings": refreshed["settings"],
               # Both policy and the observed latest status bind the plan ID.
               # Opting in authorizes selection of only this audited original;
               # it cannot reuse a preview approved under another policy.
               "selection_policy": "explicit_audited_original" if allow_historical else "latest_registered_exact_form",
               "latest_registered": current["latest_registered"],
               "source_url": source["source_url"], "content_sha256": source["content_sha256"],
               "embedding_payload_sha256": content_id(list(texts)), "embedding_input_tokens": tokens,
               "chunks": len(texts), "embedding_budget": budget.summary(), "reserved_cost_if_dispatched_usd": str(cost),
               "max_attempts_after_claim": max(current["max_attempts"], current["attempt_count"] + 1),
               "automatic_retry_after_claim": False,
               "scope": "one cached original 10-K/10-Q; embedding input only; no discovery, downloads, fact refresh or Tier 2"}
    return RecoveryPlan(details, html, texts)


def explicit_budget(arguments) -> IngestionBudget:
    values = (arguments.max_embedding_tokens, arguments.max_embedding_usd,
              arguments.embedding_usd_per_million, arguments.embedding_model)
    if any(value is None for value in values):
        raise RecoveryBlocked("Supply the model, input price, token cap and USD cap explicitly for this selected filing.")
    return require_budget(IngestionBudget(*values, provider=settings.embed_provider),
                          model=settings.embed_model, provider=settings.embed_provider)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--manifest-id", required=True)
    parser.add_argument("--entry-id", required=True)
    parser.add_argument("--allow-historical", action="store_true",
                        help="Explicitly select this one audited original 10-K/10-Q even when it is not the latest registered exact form; requires its own reviewed plan ID")
    parser.add_argument("--execute", action="store_true", help="Explicitly execute the separately approved one-filing preview")
    parser.add_argument("--plan-id", help="Exact identifier returned by the reviewed dry-run preview")
    parser.add_argument("--approval-id", help="Unique operator approval/recovery identifier")
    parser.add_argument("--reason", help="Reason and approval reference for the durable audit ledger")
    add_budget_arguments(parser)
    args = parser.parse_args(argv)
    if args.execute and not all((args.plan_id, args.approval_id, args.reason)):
        parser.error("--execute requires --plan-id, --approval-id and --reason")
    try:
        if args.manifest.stat().st_size > 16 * 1024 * 1024:
            raise RecoveryBlocked("The selected manifest exceeds the local-read size limit.")
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        budget = explicit_budget(args)
        # Never use the application connection helper: it may bootstrap schema.
        # Dry-run explicitly enforces read-only at connection startup.
        options = "-c statement_timeout=45000" + ("" if args.execute else " -c default_transaction_read_only=on")
        with psycopg.connect(settings.database_url, options=options) as connection:
            def prepare(selected_connection, *, lock_row=False):
                return prepare_plan(selected_connection, manifest=manifest, manifest_id=args.manifest_id,
                                    entry_id=args.entry_id, budget=budget, cache_dir=Path(settings.cache_dir),
                                    lock_row=lock_row, allow_historical=args.allow_historical)
            plan = prepare(connection)
            if args.execute:
                # Registration performs no DDL. Missing vector/schema setup is
                # a prerequisite error, never an implicit migration here.
                register_vector(connection)
                result = execute_recovery(connection, plan, expected_plan_id=args.plan_id,
                                          recovery_id=args.approval_id, reason=args.reason, prepare=prepare)
            else:
                result = plan.preview()
        print(json.dumps(result, indent=2))
        if result.get("status") in {"failed", "uncertain"}:
            raise SystemExit(1)
    except (RecoveryBlocked, IngestionBudgetError) as error:
        raise SystemExit(str(error)) from None
    except Exception as error:
        # Provider bodies, database details and connection strings are never
        # printed by the recovery operator command.
        raise SystemExit(f"Recovery stopped ({type(error).__name__}); no automatic retry was scheduled.") from None


if __name__ == "__main__":
    main()
