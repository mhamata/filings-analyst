"""Operator batch stop behavior with fake directories and no provider calls."""
import json
import sys
from types import SimpleNamespace

import pytest

from fa.ingestion_jobs import ProviderQuotaExhausted
from scripts import ingest_sp500, ingest_ticker


def test_company_batch_stops_on_quota_before_attempting_the_next_company(monkeypatch, capsys):
    members = [SimpleNamespace(sec_ticker=ticker, cik=index, name=ticker,
                               resolved=True, index_symbol=ticker)
               for index, ticker in enumerate(("FIRST", "UNTOUCHED"), 1)]
    calls = []
    monkeypatch.setattr(sys, "argv", ["ingest_sp500.py"])
    monkeypatch.setattr(ingest_sp500, "resolve_current_members", lambda: members)

    def rejected(ticker, **_kwargs):
        calls.append(ticker)
        raise ProviderQuotaExhausted()

    monkeypatch.setattr(ingest_sp500, "ingest_ticker", rejected)

    with pytest.raises(SystemExit) as stopped:
        ingest_sp500.main()

    output = capsys.readouterr().out
    result = json.loads(output[output.index("{"):])
    assert (calls, stopped.value.code) == (["FIRST"], 1)
    assert (result["selected"], result["attempted"], result["stopped_reason"]) == (
        2, 1, "insufficient_quota"
    )


def test_a_company_connection_failure_does_not_stop_the_next_company(monkeypatch, capsys):
    members = [SimpleNamespace(sec_ticker=ticker, cik=index, name=ticker,
                               resolved=True, index_symbol=ticker)
               for index, ticker in enumerate(("FIRST", "SECOND"), 1)]
    calls = []
    monkeypatch.setattr(sys, "argv", ["ingest_sp500.py"])
    monkeypatch.setattr(ingest_sp500, "resolve_current_members", lambda: members)

    def ingest(ticker, **_kwargs):
        calls.append(ticker)
        if ticker == "FIRST":
            raise ConnectionError("temporary connection failure")
        return {"ticker": ticker}

    monkeypatch.setattr(ingest_sp500, "ingest_ticker", ingest)

    ingest_sp500.main()

    assert calls == ["FIRST", "SECOND"]


def test_single_ticker_cli_reports_quota_stop_without_a_provider_traceback(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["ingest_ticker.py", "--ticker", "ACME", "--limit", "1"])

    def rejected(*_args, **_kwargs):
        raise ProviderQuotaExhausted()

    monkeypatch.setattr(ingest_ticker, "ingest_ticker", rejected)

    with pytest.raises(SystemExit, match="Provider quota is exhausted"):
        ingest_ticker.main()
