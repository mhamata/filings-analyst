"""Watchlist context stays selected, dated and distinct from filing evidence."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import date, datetime, timezone
from threading import Event, Lock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import runtime
from api.routes.watchlist import router
from api.services import documents, edgar, market, watchlist

NOW = datetime(2026, 9, 7, 12, tzinfo=timezone.utc)


def status(mode=runtime.AppMode.DEMO, availability=runtime.Availability.HEALTHY):
    return runtime.RuntimeStatus(mode, mode, availability, "test", "test", mode is runtime.AppMode.DEMO)


def quote(**changes):
    return {"price": 100.0, "previous_close": 100.0, "change": 0.0, "change_pct": 0.0,
        "currency": "USD", "observed_at": "2026-09-04T20:00:00+00:00", "retrieved_at": NOW.isoformat(), **changes}


def filing(**changes):
    return {"cik": 123, "company": "Example Corp", "tickers": ["EX"], "accession": "0000000123-26-000001", "form": "8-K",
        "filing_date": "2026-09-04", "report_date": "2026-09-03", "status": "failed", "primary_doc": "exact.htm", "indexed": False, **changes}


@pytest.fixture(autouse=True)
def caches():
    watchlist._live_feed.clear()
    yield
    watchlist._live_feed.clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: status())
    app = FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def live_sources(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: status(runtime.AppMode.LIVE))
    monkeypatch.setattr(edgar, "ticker_directory", lambda: {"EX": {"name": "Example Corp", "cik": 123}, "ALT": {"name": "Other Corp", "cik": 456}})
    monkeypatch.setattr(market, "live_quote", lambda _ticker: quote())
    monkeypatch.setattr(watchlist, "_read_feed", lambda _tickers: ([filing()], []))


@pytest.mark.parametrize("path", ["/api/watchlist", "/api/watchlist/feed"])
def test_an_empty_watchlist_does_not_read_the_directory_provider_or_corpus(client, monkeypatch, path):
    monkeypatch.setattr(edgar, "ticker_directory", lambda: pytest.fail("Empty scope read directory"))
    monkeypatch.setattr(market, "live_quote", lambda _: pytest.fail("Empty scope requested quote"))
    monkeypatch.setattr(documents, "_demo_sources", lambda: pytest.fail("Empty scope read fixtures"))
    result = client.get(path).json()
    assert result.get("rows", result.get("filings")) == []


@pytest.mark.parametrize("value", ["AAPL,,MSFT", "AAPL;DROP", "A" * 13, ",".join(f"T{index}" for index in range(21))])
@pytest.mark.parametrize("path", ["/api/watchlist", "/api/watchlist/feed"])
def test_invalid_or_oversized_scopes_are_rejected_before_source_reads(client, value, path):
    assert client.get(path, params={"tickers": value}).status_code == 422


def test_demo_quotes_keep_selected_order_and_fixed_synthetic_timestamps(client, monkeypatch):
    monkeypatch.setattr(market, "live_quote", lambda _: pytest.fail("Demo requested market quote"))
    result = client.get("/api/watchlist", params={"tickers": "msft,aapl,MSFT"}).json()
    assert (result["tickers"], [row["ticker"] for row in result["rows"]], result["is_synthetic"], result["rows"][0]["quote"]["observed_at"], result["rows"][0]["quote"]["source_url"]) == (["MSFT", "AAPL"], ["MSFT", "AAPL"], True, "2026-09-06T20:00:00Z", None)


def test_unknown_demo_symbols_do_not_get_fabricated_quotes(client):
    row = client.get("/api/watchlist", params={"tickers": "UNKNOWN"}).json()["rows"][0]
    assert (row["company"], row["quote"]["price"], row["quote"]["availability"]) == (None, None, "unavailable")


def test_live_quotes_preserve_directory_names_zero_change_currency_and_both_source_times(client, live_sources):
    row = client.get("/api/watchlist", params={"tickers": "EX"}).json()["rows"][0]
    assert (row["company"], row["quote"]["change_pct"], row["quote"]["currency"], row["quote"]["observed_at"], row["quote"]["retrieved_at"]) == ("Example Corp", 0, "USD", "2026-09-04T20:00:00Z", "2026-09-07T12:00:00Z")


@pytest.mark.parametrize("changes", [{"price": None}, {"price": float("nan")}, {"price": True}, {"currency": None}, {"observed_at": None}, {"observed_at": "2026-09-04T20:00:00"}, {"observed_at": "2026-09-08T20:00:00Z"}, {"change_pct": 99}, {"change": 10}])
def test_incomplete_or_inconsistent_live_quotes_remain_unavailable(client, live_sources, monkeypatch, changes):
    monkeypatch.setattr(market, "live_quote", lambda _: quote(**changes))
    row = client.get("/api/watchlist", params={"tickers": "EX"}).json()["rows"][0]
    assert (row["quote"]["availability"], row["quote"]["price"], row["quote"]["change_pct"]) == ("unavailable", None, None)


def test_a_quote_failure_does_not_drop_another_company_or_replace_it_with_demo_values(client, live_sources, monkeypatch):
    def read(ticker):
        if ticker == "EX": raise ConnectionError("Provider unavailable")
        return quote(currency="GBp")
    monkeypatch.setattr(market, "live_quote", read)
    result = client.get("/api/watchlist", params={"tickers": "EX,ALT"}).json()
    assert (result["is_synthetic"], result["rows"][0]["quote"]["price"], result["rows"][1]["quote"]["currency"]) == (False, None, "GBp")


def test_quote_workers_never_run_more_than_four_provider_reads_at_once(monkeypatch):
    lock, four_started, release = Lock(), Event(), Event()
    running, maximum = 0, 0
    def read(_ticker):
        nonlocal running, maximum
        with lock:
            running += 1; maximum = max(maximum, running)
            if running == 4: four_started.set()
        release.wait(3)
        with lock: running -= 1
        return quote()
    monkeypatch.setattr(market, "live_quote", read)
    with ThreadPoolExecutor(max_workers=1) as caller:
        result = caller.submit(watchlist._quotes, [f"T{index}" for index in range(12)])
        try:
            assert four_started.wait(2)
        finally:
            release.set()
        quotes = result.result(timeout=3)
    assert (maximum, len(quotes), all(value.availability == "available" for value in quotes.values())) == (4, 12, True)


def test_a_full_admission_queue_returns_retryable_missing_quotes_without_dispatch(monkeypatch):
    monkeypatch.setattr(market, "live_quote", lambda _: pytest.fail("A saturated queue dispatched provider work"))
    for _ in range(watchlist.MAX_SYMBOLS): watchlist._QUOTE_ADMISSIONS.acquire()
    try:
        result = watchlist._quotes(["EX"])["EX"]
    finally:
        for _ in range(watchlist.MAX_SYMBOLS): watchlist._QUOTE_ADMISSIONS.release()
    assert (result.availability, result.price, "busy" in result.message) == ("unavailable", None, True)


def test_batch_deadline_retains_completed_quotes_and_skips_expired_queued_provider_work(monkeypatch):
    release, all_running = Event(), Event()
    calls, lock = [], Lock()
    def read(ticker):
        with lock:
            calls.append(ticker)
            if len(calls) == 5: all_running.set()
        if ticker != "READY": release.wait(3)
        return quote()
    monkeypatch.setattr(market, "live_quote", read)
    monkeypatch.setattr(watchlist, "QUOTE_BATCH_DEADLINE_SECONDS", .1)
    try:
        result = watchlist._quotes(["READY", *[f"T{index}" for index in range(19)]])
        assert (result["READY"].availability, result["T18"].availability, "deadline" in result["T18"].message) == ("available", "unavailable", True)
        assert all_running.is_set()
    finally:
        release.set()
        # A FIFO barrier behind all queued jobs makes the admission cleanup
        # observable without sleeping or allowing fake workers into later tests.
        watchlist._QUOTE_WORKERS.submit(lambda: None).result(timeout=2)
    assert len(calls) == 5


def test_feed_keeps_filing_date_report_date_accession_and_actual_failed_status(client, live_sources):
    row = client.get("/api/watchlist/feed", params={"tickers": "EX"}).json()["filings"][0]
    assert (row["filing_date"], row["report_date"], row["accession"], row["title"], row["status"], row["indexed"]) == ("2026-09-04", "2026-09-03", "0000000123-26-000001", "Current report", "failed", False)


def test_feed_measures_acceptance_to_index_latency_from_both_exact_source_timestamps(client, live_sources, monkeypatch):
    monkeypatch.setattr(watchlist, "_read_feed", lambda _: ([filing(acceptance_datetime="2026-09-04T12:00:00Z", ingested_at="2026-09-04T12:25:00Z", indexed=True, status="ingested")], []))
    row = client.get("/api/watchlist/feed", params={"tickers": "EX"}).json()["filings"][0]
    assert (row["freshness_state"], row["freshness"], row["acceptance_datetime"], row["ingested_at"]) == ("within_target", "Indexed 25m after SEC acceptance · met 1h target", "2026-09-04T12:00:00Z", "2026-09-04T12:25:00Z")


@pytest.mark.parametrize("changes", [{}, {"acceptance_datetime": "2026-09-04T12:00:00Z"}, {"acceptance_datetime": "2026-09-04T12:00:00", "ingested_at": "2026-09-04T12:25:00Z"}, {"acceptance_datetime": "2026-09-04T12:00:00Z", "ingested_at": "2026-09-03T12:25:00Z"}])
def test_indexed_status_alone_never_implies_measured_freshness(changes):
    row = watchlist._filing(filing(indexed=True, status="ingested", **changes))
    assert (row.freshness_state, row.freshness) == ("unmeasured", "Freshness unmeasured")


def test_feed_reads_registered_aliases_in_one_bounded_query(monkeypatch):
    calls = []
    monkeypatch.setattr(documents, "_connection", lambda: nullcontext(object()))
    def read(_connection, sql, parameters):
        calls.append((sql, parameters))
        return [{"filings": [filing(tickers=["EX", "EX.A"], indexed=True, status="ingested")], "unknown_symbols": ["MISSING"]}]
    monkeypatch.setattr(documents, "_query", read)
    rows, unknown = watchlist._read_feed(("EX", "EX.A", "MISSING"))
    assert (len(calls), calls[0][1], rows[0]["tickers"], unknown) == (1, (["EX", "EX.A", "MISSING"], 41, 41), ["EX", "EX.A"], ["MISSING"])
    assert "company_tickers" in calls[0][0] and "join chunks" in calls[0][0]


def test_feed_limits_output_and_reports_older_entries_without_fetching_all(client, live_sources, monkeypatch):
    monkeypatch.setattr(watchlist, "_read_feed", lambda _: ([filing(accession=f"0000000123-26-{index:06d}") for index in range(41)], []))
    result = client.get("/api/watchlist/feed", params={"tickers": "EX"}).json()
    assert (len(result["filings"]), result["more_available"]) == (40, True)


def test_feed_cache_keeps_distinct_selected_company_scopes(client, live_sources, monkeypatch):
    monkeypatch.setattr(watchlist, "_read_feed", lambda tickers: ([filing(tickers=list(tickers))], []))
    result = [client.get("/api/watchlist/feed", params={"tickers": ticker}).json()["filings"][0]["ticker"] for ticker in ("EX", "ALT", "EX")]
    assert result == ["EX", "ALT", "EX"]


def test_unavailable_live_database_hides_prior_cached_feed_and_never_substitutes_demo(client, live_sources, monkeypatch):
    client.get("/api/watchlist/feed", params={"tickers": "EX"})
    monkeypatch.setattr(runtime, "runtime_status", lambda: status(runtime.AppMode.LIVE, runtime.Availability.UNAVAILABLE))
    result = client.get("/api/watchlist/feed", params={"tickers": "EX"}).json()
    assert (result["filings"], result["availability"], result["is_synthetic"]) == ([], "unavailable", False)


def test_demo_feed_filters_selected_companies_and_keeps_registered_form_names(client, monkeypatch):
    monkeypatch.setattr(watchlist, "_read_feed", lambda _: pytest.fail("Demo read corpus"))
    result = client.get("/api/watchlist/feed", params={"tickers": "AAPL"}).json()
    assert (result["is_synthetic"], {row["ticker"] for row in result["filings"]}, next(row["title"] for row in result["filings"] if row["form"] == "8-K")) == (True, {"AAPL"}, "Current report")
