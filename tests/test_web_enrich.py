"""Source-binding tests for optional web background."""
from __future__ import annotations

from fa.web_enrich import is_credible, source_bound_background


def _annotation(text: str, phrase: str, url: str, title: str = "Source") -> dict:
    start = text.index(phrase)
    return {
        "title": title,
        "url": url,
        "start": start,
        "end": start + len(phrase),
    }


def test_source_filter_removes_the_claim_when_its_domain_is_not_allowed() -> None:
    text = (
        "The agency opened a review. "
        "An anonymous blog predicts the company will lose the case."
    )
    annotations = [
        _annotation(text, "opened a review", "https://www.sec.gov/news/review"),
        _annotation(text, "predicts the company", "https://rumors.example/post"),
    ]

    result = source_bound_background(text, annotations)

    assert result is not None
    assert result["text"] == "The agency opened a review. [W1]"
    assert [source["domain"] for source in result["sources"]] == ["sec.gov"]


def test_every_displayed_sentence_keeps_its_own_source_marker() -> None:
    text = "The regulator filed a complaint. Reuters reported the response."
    result = source_bound_background(text, [
        _annotation(text, "filed a complaint", "https://www.ftc.gov/case"),
        _annotation(text, "reported the response", "https://www.reuters.com/story"),
    ])

    assert result is not None
    assert result["text"] == (
        "The regulator filed a complaint. [W1] "
        "Reuters reported the response. [W2]"
    )
    assert {source["n"] for source in result["sources"]} == {1, 2}


def test_background_is_dropped_when_no_sentence_has_a_surviving_source() -> None:
    text = "A forum post claims the product was cancelled."

    result = source_bound_background(text, [
        _annotation(text, "claims the product", "https://forum.example/thread"),
    ])

    assert result is None


def test_credible_urls_must_use_clean_https_origins() -> None:
    assert is_credible("https://www.sec.gov/Archives/example") is True
    assert is_credible("http://www.sec.gov/Archives/example") is False
    assert is_credible("https://sec.gov.evil.example/Archives/example") is False
    assert is_credible("https://user:password@sec.gov/Archives/example") is False
