"""Explicit operator entry point for bounded ticker ingestion."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fa.ingest import default_ingestion_since, ingest_ticker
from fa.ingestion_jobs import ProviderQuotaExhausted
from fa.config import settings
from fa.ingestion_budget import IngestionBudgetError, add_budget_arguments, argument_budget


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest SEC filings for one ticker")
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--since", default=default_ingestion_since())
    parser.add_argument("--limit", type=int)
    add_budget_arguments(parser)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    try:
        budget = argument_budget(args, settings)
        result = ingest_ticker(args.ticker, since=args.since, limit=args.limit, budget=budget)
    except (ProviderQuotaExhausted, IngestionBudgetError) as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
