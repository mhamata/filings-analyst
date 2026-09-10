"""Honest runtime and source boundaries, ported from the Streamlit contract
tests to ``api.runtime`` and ``api.services.console``."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from api import deps, runtime
from api.services import answers, console
from fa import demo_data
from fa import config
from tests.ingestion_helpers import budget_settings


def _live_status() -> runtime.RuntimeStatus:
    return runtime.RuntimeStatus(
        runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY,
        "LIVE · XBRL", "ready", False)


def _demo_status() -> runtime.RuntimeStatus:
    return runtime.RuntimeStatus(
        runtime.AppMode.DEMO, runtime.AppMode.DEMO, runtime.Availability.HEALTHY,
        "DEMO DATA", "synthetic", True)


@pytest.fixture(autouse=True)
def _fresh_caches():
    console.clear_caches()
    deps.reset()
    yield
    console.clear_caches()
    deps.reset()


def _use_backend(monkeypatch, backend) -> None:
    monkeypatch.setattr(deps, "_backend", backend)
    monkeypatch.setattr(deps, "_loaded", True)


def test_live_mode_is_unavailable_when_the_database_probe_fails():
    backend = SimpleNamespace(ingested_tickers=lambda: (_ for _ in ()).throw(RuntimeError()))

    status = runtime.resolve_runtime_status(runtime.AppMode.LIVE, backend)

    assert status.availability is runtime.Availability.UNAVAILABLE


def test_live_mode_preserves_nonfatal_backend_readiness_warnings():
    warning = "pending filings are not yet indexed"
    backend = SimpleNamespace(readiness=lambda: {
        "ready": True, "message": f"The filing corpus is ready. {warning}"})

    status = runtime.resolve_runtime_status(runtime.AppMode.LIVE, backend)

    assert status.availability is runtime.Availability.HEALTHY
    assert warning in status.detail


def test_auto_mode_falls_back_only_as_a_clearly_labelled_demo():
    backend = SimpleNamespace(ingested_tickers=lambda: (_ for _ in ()).throw(RuntimeError()))

    status = runtime.resolve_runtime_status(runtime.AppMode.AUTO, backend)

    assert (status.effective_mode, status.label, status.is_synthetic) == (
        runtime.AppMode.DEMO, "DEMO DATA", True)


def test_live_overview_never_substitutes_demo_numbers(monkeypatch):
    backend = SimpleNamespace(overview=lambda _ticker: (_ for _ in ()).throw(RuntimeError()))
    monkeypatch.setattr(runtime, "runtime_status", _live_status)
    _use_backend(monkeypatch, backend)
    demo_called = False

    def fake_demo(_ticker):
        nonlocal demo_called
        demo_called = True
        return {}

    monkeypatch.setattr(demo_data, "overview", fake_demo)

    with pytest.raises(runtime.DataUnavailable):
        console.overview("AAPL")
    assert demo_called is False


def test_unknown_live_company_is_a_lookup_error_not_a_service_failure(monkeypatch):
    backend = SimpleNamespace(overview=lambda ticker: (_ for _ in ()).throw(LookupError(f"Unknown ticker: {ticker}")))
    monkeypatch.setattr(runtime, "runtime_status", _live_status)
    _use_backend(monkeypatch, backend)

    with pytest.raises(LookupError):
        console.overview("ZZZZ")


def test_live_universe_keeps_companies_that_also_exist_in_the_demo(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _live_status)
    monkeypatch.setattr(console, "directory", lambda: {
        "AAPL": {"cik": 320193, "name": "Apple Inc."},
        "ZZZ": {"cik": 999, "name": "Zed Corp"},
    })

    assert console.universe() == ["AAPL", "ZZZ"]


def test_demo_overview_carries_synthetic_provenance(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _demo_status)

    overview = console.overview("AAPL")

    assert overview["source"] == "SYNTHETIC EXAMPLE"
    assert overview["is_synthetic"] is True


def test_demo_metric_series_uses_the_fixture_quarters(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _demo_status)

    points = console.metric_series("AAPL", "revenue")

    assert [point["period"] for point in points] == list(demo_data.QUARTERS)
    with pytest.raises(LookupError):
        console.metric_series("AAPL", "share_price")


def test_overview_cache_cannot_relabel_a_demo_response_after_runtime_recovers(monkeypatch):
    current = [_demo_status()]
    monkeypatch.setattr(runtime, "runtime_status", lambda: current[0])
    _use_backend(monkeypatch, SimpleNamespace(overview=lambda _ticker: {"ticker": "AAPL", "name": "Apple", "revenue_b": 999}))
    console.overview("AAPL")
    current[0] = _live_status()

    assert (console.overview("AAPL")["is_synthetic"], console.overview("AAPL")["revenue_b"]) == (False, 999)


def test_metric_history_cache_switches_from_demo_to_the_live_source(monkeypatch):
    current = [_demo_status()]
    monkeypatch.setattr(runtime, "runtime_status", lambda: current[0])
    _use_backend(monkeypatch, SimpleNamespace(metric_series=lambda _ticker, _metric: [("Q3 2026", 999)]))
    console.metric_series("AAPL", "revenue")
    current[0] = _live_status()

    assert console.metric_series("AAPL", "revenue") == [{"period": "Q3 2026", "value": 999.0}]


def test_unavailable_live_mode_does_not_return_a_cached_healthy_overview(monkeypatch):
    current = [_live_status()]
    monkeypatch.setattr(runtime, "runtime_status", lambda: current[0])
    _use_backend(monkeypatch, SimpleNamespace(overview=lambda _ticker: {"ticker": "AAPL", "revenue_b": 999}))
    console.overview("AAPL")
    current[0] = runtime.resolve_runtime_status(runtime.AppMode.LIVE, None)

    with pytest.raises(runtime.DataUnavailable):
        console.overview("AAPL")


def test_live_query_is_gated_before_execution_when_user_key_is_required(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _live_status)
    monkeypatch.setenv("REQUIRE_USER_KEY", "1")

    readiness = runtime.query_readiness(None)

    assert (readiness.ready, readiness.code) == (False, "api_key_required")


def test_demo_questions_are_ready_without_a_key(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _demo_status)

    assert runtime.query_readiness(None).code == "demo"


def test_public_ingestion_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _live_status)
    monkeypatch.delenv("ALLOW_PUBLIC_INGEST", raising=False)

    assert runtime.can_ingest() is False


def test_public_ingestion_accepts_the_documented_true_spellings(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _live_status)
    monkeypatch.setattr(config, "settings", budget_settings(config.settings))

    for value in ("1", "true", "yes", "on"):
        monkeypatch.setenv("ALLOW_PUBLIC_INGEST", value)
        assert runtime.can_ingest() is True


def test_example_questions_follow_the_active_symbol(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _demo_status)
    monkeypatch.setattr(console, "company_name", lambda ticker: "Gold.com, Inc.")
    monkeypatch.setattr(console, "is_indexed", lambda ticker: True)

    questions = console.example_questions("GOLD")

    assert all("NVIDIA" not in question for question in questions)
    assert any("Gold.com's revenue" in question for question in questions)
    assert any("risk factors Gold.com lists" in question for question in questions)
    assert "Should I buy GOLD before earnings?" in questions


def test_examples_and_placeholder_follow_the_indexed_set(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _live_status)
    monkeypatch.setattr(runtime, "can_ingest", lambda: True)
    monkeypatch.setattr(console, "is_indexed", lambda ticker: ticker in {"AAPL", "MSFT", "TSLA"})
    monkeypatch.setattr(console, "ingested_tickers", lambda: {"AAPL", "MSFT", "TSLA"})
    monkeypatch.setattr(console, "company_name", lambda ticker: {
        "AAPL": "Apple Inc.", "MSFT": "Microsoft Corp", "TSLA": "Tesla, Inc.",
        "NVDA": "NVIDIA Corp"}.get(ticker, ticker))

    questions = console.example_questions("NVDA")

    assert questions[0] == "What was Apple's revenue in the most recent quarter?"
    assert not any("NVDA" in question or "NVIDIA" in question for question in questions[:-1])
    assert console.placeholder_text("NVDA") == (
        "NVDA is not indexed yet. Ask about AAPL, MSFT, TSLA, or ingest NVDA above")
    assert console.example_note("NVDA").startswith("NVDA is not indexed yet")
    assert console.example_note("AAPL") is None
    assert console.placeholder_text("AAPL") == "Ask about AAPL's revenue, risks, or SEC filings"
    assert console.example_questions("AAPL")[0] == "What was Apple's revenue in the most recent quarter?"


def test_demo_answer_is_labelled_before_any_financial_claim():
    result = answers.demo_result("What was Apple's revenue?", "AAPL")

    assert result["answer"].startswith(
        "Synthetic demo fixture — not company-reported or SEC-sourced.")
    assert "reported revenue" not in result["answer"]
    assert "exact as filed" not in result["answer"]
    assert result["citations"][0]["form"] == "SYNTHETIC FIXTURE"
    assert (result["is_synthetic"], result["query_id"], result["can_rate"]) == (True, None, False)


@pytest.mark.parametrize("question, forbidden_claim", [
    ("What did NVIDIA's data center release say?", "latest earnings press release reports"),
    ("Compare Microsoft and Alphabet capital expenditures", "reported capital expenditures"),
    ("What risks does Tesla list?", "In its latest 10-K"),
    ("What is Meta's diluted EPS trend over eight quarters?", "Meta Platforms, Inc.'s diluted EPS"),
])
def test_every_demo_route_avoids_presenting_fixture_values_as_filed_facts(question, forbidden_claim):
    result = answers.demo_result(question, None)

    assert forbidden_claim not in result["answer"]


def test_company_summary_is_one_read_for_the_console(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _demo_status)

    summary = console.company_summary("aapl")

    assert summary["ticker"] == "AAPL"
    assert summary["ingested"] is True and summary["is_synthetic"] is True
    assert summary["examples"][0].startswith("What was Apple")
    with pytest.raises(LookupError):
        console.company_summary("ZZZZ")


def test_filing_urls_are_only_ever_https_sec_links(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", _demo_status)
    monkeypatch.setattr(demo_data, "filings_for", lambda _ticker: [
        {"form": "10-K", "title": "Annual report", "date": "Feb 1, 2026", "url": "javascript:alert(1)"},
        {"form": "10-Q", "title": "Quarterly report", "date": "May 1, 2026",
         "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000079/aapl.htm"},
    ])

    result = console.filings_for("AAPL")

    assert result.filings[0]["url"] is None
    assert result.filings[1]["url"].startswith("https://www.sec.gov/")


def test_invalid_app_mode_fails_with_an_actionable_message():
    with pytest.raises(ValueError, match="demo, live, auto"):
        runtime.configured_mode("production")


@pytest.mark.parametrize("spelling", ["1", "true", "yes", "on", "TRUE"])
def test_require_user_key_accepts_the_documented_true_spellings(monkeypatch, spelling):
    monkeypatch.setenv("REQUIRE_USER_KEY", spelling)
    assert runtime.require_user_key() is True


@pytest.mark.parametrize("spelling", ["0", "false", "no", "off", ""])
def test_require_user_key_is_off_for_false_spellings(monkeypatch, spelling):
    monkeypatch.setenv("REQUIRE_USER_KEY", spelling)
    assert runtime.require_user_key() is False
