"""Trust, provenance, and chart-boundary behavior in custom UI rendering."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ui import safety
from ui import components
from ui.components import (
    _finite_frame,
    _metric_cards,
    _query_choice,
    _same_filing_markers,
    _source_card,
)


def test_repeat_citations_of_one_filing_point_back_to_the_first():
    citations = [
        {"n": "1", "accession": "A"},
        {"n": "2", "accession": "B"},
        {"n": "3", "accession": "A"},
        {"n": "4", "accession": "C"},
        {"n": "5", "accession": "B"},
    ]

    assert _same_filing_markers(citations) == {
        0: None, 1: None, 2: "1", 3: None, 4: "2"}


def test_compact_source_card_does_not_repeat_the_filing_identity():
    rendered = _source_card({
        "n": "3", "company": "Gold.com, Inc.", "ticker": "GOLD",
        "form": "10-Q", "filed": "2025-05-12", "period": "2025-03-31",
        "section": "PII-1A", "accession": "0000950170-25-069268",
        "snippet": "our Direct-to-Consumer businesses",
        "url": "https://www.sec.gov/Archives/example",
    }, anchor_prefix="answer-1-source", same_as="1")

    assert "Same filing as [1]" in rendered
    assert "Accession" not in rendered
    assert "Filed" not in rendered
    assert 'id="answer-1-source-3"' in rendered
    assert "Section" in rendered

THEME = Path(__file__).parent.parent / "ui" / "theme.py"


def test_every_backend_failure_route_has_an_explicit_badge():
    for route in (
        "service_error",
        "setup_required",
        "invalid_request",
        "service_busy",
        "quota_exceeded",
    ):
        label, _color = components._route_badge(route)
        assert label != "NARRATIVE · RETRIEVAL"


def test_verification_failure_overrides_the_numeric_source_badge():
    label, _color = components._route_badge(
        "numeric", error_code="verification_failed"
    )

    assert label == "VERIFICATION FAILED"


def test_evidence_gap_codes_have_distinct_badges():
    evidence_label, _color = components._route_badge(
        "narrative", error_code="evidence_unavailable"
    )
    transcript_label, _color = components._route_badge(
        "narrative", error_code="outside_corpus_transcript"
    )

    assert evidence_label == "EVIDENCE NOT AVAILABLE"
    assert transcript_label == "CALL TRANSCRIPT NOT INCLUDED"


def test_answer_card_shows_the_answer_tickers_as_its_scope(monkeypatch):
    rendered = []
    monkeypatch.setattr(
        components.st, "markdown",
        lambda body, **_kwargs: rendered.append(body),
    )

    components.answer_card({
        "answer": "Tesla filed an update.",
        "route": "narrative",
        "tickers": ["tsla"],
        "can_rate": False,
    }, index=0)

    assert '<span class="fa-chip">TSLA</span>' in rendered[0]


def test_external_link_accepts_only_expected_https_host_family():
    link = safety.external_link(
        "Open filing", "https://www.sec.gov/Archives/example.htm",
        expected_hosts=safety.SEC_HOSTS)

    assert 'href="https://www.sec.gov/Archives/example.htm"' in link
    assert 'rel="noopener noreferrer"' in link
    assert 'target="_blank"' in link


def test_external_link_rejects_lookalike_credentials_and_non_https_urls():
    rejected = [
        "http://www.sec.gov/Archives/example.htm",
        "https://sec.gov.evil.example/Archives/example.htm",
        "https://sec.gov@evil.example/Archives/example.htm",
        "javascript:alert(1)",
    ]

    for url in rejected:
        assert safety.external_link(
            "Open filing", url, expected_hosts=safety.SEC_HOSTS) == "Open filing"


def test_external_link_escapes_upstream_label_and_attribute_text():
    link = safety.external_link(
        '<img src=x onerror="alert(1)">',
        "https://www.sec.gov/Archives/example.htm", expected_hosts=safety.SEC_HOSTS)

    assert "<img" not in link
    assert "&lt;img" in link


def test_only_valid_fragment_urls_are_treated_as_deep_links():
    assert safety.is_https_deep_link(
        "https://www.sec.gov/Archives/example.htm#item-1a",
        expected_hosts=safety.SEC_HOSTS)
    assert not safety.is_https_deep_link(
        "https://www.sec.gov/Archives/example.htm", expected_hosts=safety.SEC_HOSTS)
    assert not safety.is_https_deep_link(
        "https://sec.gov.evil.example/#item-1a", expected_hosts=safety.SEC_HOSTS)


def test_source_card_has_complete_identity_and_safe_real_filing_link(monkeypatch):
    monkeypatch.setattr("ui.components.data.directory", lambda: {})
    rendered = _source_card({
        "n": "F1", "company": "Example Corp", "ticker": "EXM",
        "form": "10-Q", "filed_date": "2026-08-01", "period_end": "2026-06-30",
        "section": "Statements of Operations", "accession": "0001-26-000001",
        "snippet": '<script>alert("x")</script>',
        "url": "https://www.sec.gov/Archives/example.htm",
    }, anchor_prefix="answer-1-source")

    assert 'id="answer-1-source-f1"' in rendered
    assert "Example Corp (EXM) · 10-Q" in rendered
    assert "2026-08-01" in rendered and "2026-06-30" in rendered
    assert "Statements of Operations" in rendered and "0001-26-000001" in rendered
    assert "<script>" not in rendered
    assert "Open filing" in rendered


def test_metric_cards_prefer_metric_specific_provenance():
    rendered = _metric_cards({
        "revenue_b": 10, "revenue_yoy": 0.1,
        "net_income_b": 2, "net_income_yoy": 0.2,
        "eps": 1.5, "eps_yoy": 0.3, "gross_margin": None,
        "period": "generic period", "filed_date": "generic date", "source": "generic source",
        "metric_provenance": {
            "revenue": {
                "period_end": "2026-06-30", "filed_date": "2026-08-01", "form": "10-Q",
                "accession": "0001-26-000001", "concept": "us-gaap:Revenue",
                "source": "SEC XBRL", "url": "https://www.sec.gov/Archives/revenue.htm",
            }
        },
    })

    revenue_card = rendered.split('</div><div class="fa-card">', maxsplit=1)[0]
    assert "2026-06-30" in revenue_card and "2026-08-01" in revenue_card
    assert "0001-26-000001" in revenue_card and "us-gaap:Revenue" in revenue_card
    assert 'rel="noopener noreferrer"' in revenue_card


def test_synthetic_source_card_never_presents_the_browse_link_as_evidence(monkeypatch):
    monkeypatch.setattr("ui.components.data.directory", lambda: {})
    rendered = _source_card({
        "n": 1, "company": "Example Corp", "ticker": "EXM", "form": "10-K",
        "snippet": "Illustrative revenue", "url": "https://www.sec.gov/example",
    }, anchor_prefix="answer-0-source", synthetic=True)

    assert "Illustrative fixture only" in rendered
    assert "not SEC-sourced" in rendered
    assert "SEC browse link does not support the claim" in rendered
    assert "separate from this demo fixture" in rendered


def test_chart_boundary_rejects_empty_non_numeric_and_non_finite_values():
    assert _finite_frame(pd.DataFrame(), "quarter", "value") is None
    assert _finite_frame(pd.DataFrame({"quarter": ["Q1", "Q2"],
                                      "value": [1.0, float("inf")]}),
                         "quarter", "value") is None
    assert _finite_frame(pd.DataFrame({"quarter": ["Q1", "Q2"],
                                      "value": ["bad", 2]}),
                         "quarter", "value") is None


def test_chart_boundary_accepts_two_finite_points():
    frame = pd.DataFrame({"quarter": ["Q1", "Q2"], "value": [1, 2.5]})

    normalized = _finite_frame(frame, "quarter", "value")

    assert normalized is not None
    assert normalized["value"].tolist() == [1.0, 2.5]


def test_url_ui_state_accepts_only_allowlisted_values(monkeypatch):
    monkeypatch.setattr(components.st, "query_params", {"metric": "<script>"})

    assert _query_choice("metric", ["revenue", "eps"], "revenue") == "revenue"


def test_theme_includes_focus_motion_touch_and_mobile_safe_area_rules():
    source = THEME.read_text(encoding="utf-8")

    assert ":focus-visible" in source
    assert "min-height: 44px" in source
    assert "prefers-reduced-motion: reduce" in source
    assert "env(safe-area-inset-bottom)" in source
    assert "transition: all" not in source


def test_collapsed_sidebar_keeps_a_touch_sized_reopen_control():
    source = THEME.read_text(encoding="utf-8")

    assert '[data-testid="stExpandSidebarButton"]' in source
    assert "visibility: visible !important" in source
    assert "min-width: 44px !important" in source


def test_mobile_settings_drawer_is_separated_from_page_content():
    source = THEME.read_text(encoding="utf-8")

    assert '[data-testid="stSidebar"][aria-expanded="true"]::after' in source
    assert "transform: translateX(-10px)" in source
    assert "overscroll-behavior: contain" in source
    assert "top: 60px; height: calc(100% - 60px)" in source


def test_feedback_controls_require_a_persisted_query_and_bounded_reason_contract():
    source = (Path(__file__).parent.parent / "ui" / "components.py").read_text(
        encoding="utf-8"
    )

    assert 'or not result.get("query_id")' in source
    assert 'max_chars=RATING_COMMENT_MAX_CHARS' in source
    assert 'reason=_NEGATIVE_FEEDBACK_REASONS[reason_label]' in source


def test_recent_filing_feed_exposes_measured_or_explicitly_unmeasured_freshness():
    source = (Path(__file__).parent.parent / "ui" / "components.py").read_text(
        encoding="utf-8"
    )

    assert 'f.get("freshness_state") or "unmeasured"' in source
    assert 'f.get("freshness") or "Freshness unmeasured"' in source


def test_market_quote_is_visually_separate_from_filing_answers():
    source = (Path(__file__).parent.parent / "ui" / "components.py").read_text(
        encoding="utf-8"
    )

    assert "Separate market context" in source
    assert "not used in filing answers" in source
