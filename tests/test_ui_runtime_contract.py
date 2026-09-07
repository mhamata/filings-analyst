"""Behavior tests for honest runtime/source boundaries."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from fa import demo_data
from ui import data


def _live_status() -> data.RuntimeStatus:
    return data.RuntimeStatus(
        data.AppMode.LIVE, data.AppMode.LIVE, data.Availability.HEALTHY,
        "LIVE · XBRL", "ready", False)


def _demo_status() -> data.RuntimeStatus:
    return data.RuntimeStatus(
        data.AppMode.DEMO, data.AppMode.DEMO, data.Availability.HEALTHY,
        "DEMO DATA", "synthetic", True)


def test_live_mode_is_unavailable_when_the_database_probe_fails():
    backend = SimpleNamespace(ingested_tickers=lambda: (_ for _ in ()).throw(RuntimeError()))

    status = data.resolve_runtime_status(data.AppMode.LIVE, backend)

    assert status.availability is data.Availability.UNAVAILABLE


def test_live_mode_preserves_nonfatal_backend_readiness_warnings():
    warning = "pending filings are not yet indexed"
    backend = SimpleNamespace(readiness=lambda: {
        "ready": True,
        "message": f"The filing corpus is ready. {warning}",
    })

    status = data.resolve_runtime_status(data.AppMode.LIVE, backend)

    assert status.availability is data.Availability.HEALTHY
    assert warning in status.detail


def test_auto_mode_falls_back_only_as_a_clearly_labelled_demo():
    backend = SimpleNamespace(ingested_tickers=lambda: (_ for _ in ()).throw(RuntimeError()))

    status = data.resolve_runtime_status(data.AppMode.AUTO, backend)

    assert (status.effective_mode, status.label, status.is_synthetic) == (
        data.AppMode.DEMO, "DEMO DATA", True)


def test_live_overview_never_substitutes_demo_numbers(monkeypatch):
    backend = SimpleNamespace(overview=lambda _ticker: (_ for _ in ()).throw(RuntimeError()))
    monkeypatch.setattr(data, "runtime_status", _live_status)
    monkeypatch.setattr(data, "_backend", backend)
    demo_called = False

    def fake_demo(_ticker):
        nonlocal demo_called
        demo_called = True
        return {}

    monkeypatch.setattr(demo_data, "overview", fake_demo)

    with pytest.raises(data.DataUnavailable):
        data.overview("AAPL")
    assert demo_called is False


def test_live_universe_keeps_companies_that_also_exist_in_the_demo(monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _live_status)
    monkeypatch.setattr(data, "directory", lambda: {
        "AAPL": {"cik": 320193, "name": "Apple Inc."},
        "ZZZ": {"cik": 999, "name": "Zed Corp"},
    })

    assert data.universe() == ["AAPL", "ZZZ"]


def test_demo_overview_carries_synthetic_provenance(monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _demo_status)

    overview = data.overview("AAPL")

    assert overview["source"] == "SYNTHETIC EXAMPLE"


def test_live_query_is_gated_before_execution_when_user_key_is_required(
        monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _live_status)
    monkeypatch.setenv("REQUIRE_USER_KEY", "1")

    readiness = data.query_readiness(None)

    assert (readiness.ready, readiness.code) == (False, "api_key_required")


def test_public_ingestion_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _live_status)
    monkeypatch.delenv("ALLOW_PUBLIC_INGEST", raising=False)

    assert data.can_ingest() is False


def test_public_ingestion_accepts_the_documented_true_spellings(monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _live_status)

    for value in ("1", "true", "yes", "on"):
        monkeypatch.setenv("ALLOW_PUBLIC_INGEST", value)
        assert data.can_ingest() is True


def test_live_answer_passes_ticker_context_and_explicit_web_opt_in(monkeypatch):
    captured = {}

    def answer(question, **kwargs):
        captured.update(question=question, **kwargs)
        return {"answer": "ok"}

    monkeypatch.setattr(data, "runtime_status", _live_status)
    monkeypatch.setattr(data, "query_readiness",
                        lambda _key: data.QueryReadiness(True, "ready", "ready"))
    monkeypatch.setattr(data, "_backend", SimpleNamespace(answer=answer))

    data.answer("What were the risks?", context_ticker="MSFT", enrich=True)

    assert (captured["context_ticker"], captured["enrich"]) == ("MSFT", True)


def test_demo_context_scopes_ambiguous_question(monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _demo_status)

    result = data.answer("What was revenue?", context_ticker="MSFT")

    assert "Microsoft" in result["answer"]


def test_demo_answer_is_labelled_before_any_financial_claim(monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _demo_status)

    result = data.answer("What was Apple's revenue?", context_ticker="AAPL")

    assert result["answer"].startswith(
        "Synthetic demo fixture — not company-reported or SEC-sourced."
    )
    assert "reported revenue" not in result["answer"]
    assert "exact as filed" not in result["answer"]
    assert result["citations"][0]["form"] == "SYNTHETIC FIXTURE"


@pytest.mark.parametrize("question, forbidden_claim", [
    ("What did NVIDIA's data center release say?", "latest earnings press release reports"),
    ("Compare Microsoft and Alphabet capital expenditures", "reported capital expenditures"),
    ("What risks does Tesla list?", "In its latest 10-K"),
    ("What is Meta's diluted EPS trend over eight quarters?", "Meta Platforms, Inc.'s diluted EPS"),
])
def test_every_demo_route_avoids_presenting_fixture_values_as_filed_facts(
        monkeypatch, question, forbidden_claim):
    monkeypatch.setattr(data, "runtime_status", _demo_status)

    result = data.answer(question)

    assert forbidden_claim not in result["answer"]


def test_explicit_company_in_demo_question_overrides_selected_context(monkeypatch):
    monkeypatch.setattr(data, "runtime_status", _demo_status)

    result = data.answer("What was Apple's revenue?", context_ticker="MSFT")

    assert "Apple" in result["answer"]


def test_invalid_app_mode_fails_with_an_actionable_message():
    with pytest.raises(ValueError, match="demo, live, auto"):
        data.configured_mode("production")
