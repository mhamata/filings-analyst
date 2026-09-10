"""Isolated Yahoo adapter: the parent enforces a hard process deadline.

yfinance's cookie/retry machinery has no per-calendar deadline and shares a
global session. A short-lived process prevents changing quote-server settings
and lets the parent terminate all outstanding network work at the deadline.
One JSON line per completed symbol preserves partial progress on timeout.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date


def read_symbol(ticker: str) -> dict:
    import yfinance

    try:
        calendar = yfinance.Ticker(ticker).calendar
        if not calendar or "Earnings Date" not in calendar:
            return {"ticker": ticker, "ok": False}
        dates = sorted({value.isoformat() for value in calendar["Earnings Date"] if isinstance(value, date)})
        if len(dates) > 2:
            return {"ticker": ticker, "ok": False}

        # The product explains filed facts; provider consensus estimates are excluded.
        return {"ticker": ticker, "ok": True, "dates": dates}
    except Exception:
        return {"ticker": ticker, "ok": False}


def main() -> None:
    tickers = sys.argv[1:]
    if not 1 <= len(tickers) <= 20 or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,11}", ticker) for ticker in tickers):
        raise SystemExit(2)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for future in as_completed([pool.submit(read_symbol, ticker) for ticker in tickers]):
            print(json.dumps(future.result(), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
