"""Ingest the current S&P 500 into the shared SEC corpus."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fa.ingest import default_ingestion_since, ingest_ticker
from fa.ingestion_jobs import ProviderQuotaExhausted, is_provider_quota_exhausted
from fa.sp500 import resolve_current_members
from fa.config import settings
from fa.ingestion_budget import IngestionBudgetError, add_budget_arguments, argument_budget


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest five years of SEC filings for the S&P 500")
    parser.add_argument("--since", default=default_ingestion_since())
    parser.add_argument("--company-limit", type=int)
    parser.add_argument("--filing-limit", type=int)
    parser.add_argument("--dry-run", action="store_true")
    add_budget_arguments(parser)
    args = parser.parse_args()
    for name, value in (("--company-limit", args.company_limit), ("--filing-limit", args.filing_limit)):
        if value is not None and value < 1:
            parser.error(f"{name} must be at least 1")

    try:
        budget = None if args.dry_run else argument_budget(args, settings)
    except IngestionBudgetError as error:
        raise SystemExit(str(error)) from None
    members = resolve_current_members()
    unresolved = [member.index_symbol for member in members if not member.resolved]
    result = {
        "source": "current S&P 500 membership table",
        "source_url": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
        "since": args.since,
        "constituents": len(members),
        "unresolved": unresolved,
        "companies": [],
    }
    if unresolved:
        raise SystemExit(json.dumps({**result, "error": "unresolved SEC identities"}, indent=2))

    selected = members[:args.company_limit] if args.company_limit else members
    if args.dry_run:
        result["companies"] = [member.__dict__ for member in selected]
        result["selected"] = len(selected)
        print(json.dumps(result, indent=2))
        return

    for position, member in enumerate(selected, start=1):
        print(f"[{position}/{len(selected)}] {member.sec_ticker} {member.name}", flush=True)
        try:
            company_result = ingest_ticker(member.sec_ticker, since=args.since, limit=args.filing_limit, budget=budget)
            result["companies"].append(company_result)
        except Exception as error:  # keep the batch resumable across company failures
            quota_exhausted = is_provider_quota_exhausted(error)
            result["companies"].append({
                "ticker": member.sec_ticker,
                "cik": member.cik,
                "error": "ProviderQuotaExhausted" if quota_exhausted else type(error).__name__,
                "detail": str(ProviderQuotaExhausted()) if quota_exhausted else str(error)[:500],
            })
            if quota_exhausted:
                # Another company uses the same blocked provider account;
                # preserve its unclaimed filings and remaining attempts.
                result["stopped_reason"] = "insufficient_quota"
                break
            if isinstance(error, IngestionBudgetError):
                result["stopped_reason"] = "embedding_budget"
                break
    result["selected"] = len(selected)
    result["attempted"] = len(result["companies"])
    result["embedding_budget"] = budget.summary()
    result["failed_companies"] = sum("error" in company for company in result["companies"])
    print(json.dumps(result, indent=2, default=str))
    if result.get("stopped_reason"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
