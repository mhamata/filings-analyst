"""Source-binding tests for optional web background."""
from __future__ import annotations

import pytest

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
        "- The regulator filed a complaint. [W1]\n"
        "- Reuters reported the response. [W2]"
    )
    assert {source["n"] for source in result["sources"]} == {1, 2}


def test_background_is_dropped_when_no_sentence_has_a_surviving_source() -> None:
    text = "A forum post claims the product was cancelled."

    result = source_bound_background(text, [
        _annotation(text, "claims the product", "https://forum.example/thread"),
    ])

    assert result is None


def test_newly_covered_company_newsrooms_are_credible() -> None:
    from fa.web_enrich import is_credible

    assert is_credible("https://media.ford.com/some-release")
    assert is_credible("https://www.goldmansachs.com/pressroom/item")


def test_background_about_a_ticker_collision_company_is_dropped() -> None:
    """Production incident: GOLD is Gold.com here but Barrick's symbol on the
    open web; background about Barrick and Newmont never mentioned Gold.com
    and must never be shown."""
    from fa.web_enrich import _mentions_company

    barrick_text = ("Reuters reported that Barrick's separation plan depended "
                    "on Newmont's position in the joint venture.")
    assert not _mentions_company(barrick_text, ["Gold.com, Inc."], ["GOLD"])
    assert _mentions_company(
        "Gold.com attributed the quarter to retail demand.",
        ["Gold.com, Inc."], ["GOLD"])
    assert _mentions_company(
        "Ford cited plant downtime in Kentucky.", ["Ford Motor Co"], ["F"])
    assert _mentions_company("anything", [], None)


def test_a_companys_own_newsroom_is_credible_for_that_company() -> None:
    from fa.web_enrich import is_credible

    assert not is_credible("https://news.gold.com/press-release")
    assert is_credible("https://news.gold.com/press-release",
                       extra_domains={"gold.com"})


def test_cached_background_short_circuits_the_model(monkeypatch) -> None:
    import openai

    from fa import web_enrich

    class _Explodes:
        def __init__(self, **kwargs):
            raise AssertionError("the model must not be called on a cache hit")

    class _CacheConnection:
        def execute(self, query, params=None):
            return self

        def fetchone(self):
            return ({"text": "cached background", "sources": []},)

        def close(self):
            return None

    monkeypatch.setattr(openai, "OpenAI", _Explodes)
    monkeypatch.setattr(web_enrich.db, "connect", lambda: _CacheConnection())

    result = web_enrich.enrich("why did revenue move", "grounded", company="F",
                               api_key="sk-test")

    assert result == {"text": "cached background", "sources": []}


def test_movements_brief_reaches_the_search_prompt(monkeypatch) -> None:
    import openai

    from fa import web_enrich

    captured: dict = {}

    class _FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            raise RuntimeError("stop after capture")

    class _FakeClient:
        def __init__(self, **kwargs):
            self.responses = _FakeResponses()

    class _MissConnection:
        def execute(self, query, params=None):
            return self

        def fetchone(self):
            return None

        def fetchall(self):
            return []

        def commit(self):
            return None

        def close(self):
            return None

    monkeypatch.setattr(openai, "OpenAI", _FakeClient)
    monkeypatch.setattr(web_enrich.db, "connect", lambda: _MissConnection())
    monkeypatch.setattr(
        web_enrich, "consume_provider_request", lambda *args, **kwargs: None)

    assert web_enrich.enrich(
        "why did revenue move", "grounded", company="F", api_key="sk-test",
        movements="F revenue: 43,253,000,000 USD, down 8.3% vs prior period",
    ) is None
    assert "down 8.3% vs prior period" in captured["input"]
    assert "counterparties and competitors" in captured["input"]


def test_operator_extended_domains_become_credible(monkeypatch) -> None:
    from fa.web_enrich import is_credible

    assert not is_credible("https://ir.examplemotors.com/q1")
    monkeypatch.setenv("EXTRA_CREDIBLE_DOMAINS", "examplemotors.com")
    assert is_credible("https://ir.examplemotors.com/q1")


def test_credible_urls_must_use_clean_https_origins() -> None:
    assert is_credible("https://www.sec.gov/Archives/example") is True
    assert is_credible("http://www.sec.gov/Archives/example") is False
    assert is_credible("https://sec.gov.evil.example/Archives/example") is False
    assert is_credible("https://user:password@sec.gov/Archives/example") is False


def test_enrichment_reserves_a_reasoning_sized_output_budget(monkeypatch) -> None:
    """The web-searching call must not run under the 1200-token chat cap."""
    import openai

    from fa import web_enrich

    captured: dict = {}

    class _FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            raise RuntimeError("stop after capture")

    class _FakeClient:
        def __init__(self, **kwargs):
            self.responses = _FakeResponses()

    monkeypatch.setattr(openai, "OpenAI", _FakeClient)
    monkeypatch.setattr(
        web_enrich, "consume_provider_request", lambda *args, **kwargs: None)

    assert web_enrich.enrich(
        "why did revenue move", "grounded answer", company="F",
        api_key="sk-test") is None
    assert captured["max_output_tokens"] == (
        web_enrich.settings.enrich_max_output_tokens)
    assert captured["max_output_tokens"] > (
        web_enrich.settings.model_max_output_tokens)


def test_financial_topic_prose_without_figures_survives() -> None:
    """The card exists to explain financial context; topic words and period
    references are not figures."""
    text = ("Ford attributed the softer quarter to planned downtime at its "
            "Kentucky truck plant and weaker fleet demand in Q1 2026.")

    result = source_bound_background(text, [
        _annotation(text, "planned downtime", "https://www.reuters.com/story"),
    ])

    assert result is not None
    assert "Kentucky truck plant" in result["text"]


def test_a_bare_metric_decimal_is_still_a_forbidden_figure() -> None:
    text = "Reuters noted the operating margin came in near 8.4 for the year."

    result = source_bound_background(text, [
        _annotation(text, "operating margin", "https://www.reuters.com/story"),
    ])

    assert result is None


def test_trusted_source_cannot_smuggle_financial_figures_or_predictions() -> None:
    text = "Reuters says revenue was $999 billion and the stock will double."

    result = source_bound_background(text, [
        _annotation(text, "revenue was", "https://www.reuters.com/story"),
    ])

    assert result is None


def test_trusted_source_cannot_smuggle_an_unscaled_currency_figure() -> None:
    text = "Reuters reported that revenue was USD 999,000,000."

    result = source_bound_background(text, [
        _annotation(text, "revenue was", "https://www.reuters.com/story"),
    ])

    assert result is None


def test_trusted_source_cannot_smuggle_an_eps_figure() -> None:
    text = "Reuters reported that EPS was 3.40."

    result = source_bound_background(text, [
        _annotation(text, "EPS was", "https://www.reuters.com/story"),
    ])

    assert result is None


def test_trusted_source_cannot_smuggle_a_spelled_out_financial_figure() -> None:
    text = "Reuters says revenue was nine hundred million dollars."

    result = source_bound_background(text, [
        _annotation(text, "revenue was", "https://www.reuters.com/story"),
    ])

    assert result is None


def test_trusted_source_cannot_smuggle_an_ebitda_figure() -> None:
    text = "Reuters says adjusted EBITDA was $999 million."

    result = source_bound_background(text, [
        _annotation(text, "EBITDA was", "https://www.reuters.com/story"),
    ])

    assert result is None


def test_trusted_source_cannot_smuggle_a_turnover_figure() -> None:
    text = "Reuters says company turnover was USD 999 million."

    result = source_bound_background(text, [
        _annotation(text, "turnover was", "https://www.reuters.com/story"),
    ])

    assert result is None


@pytest.mark.parametrize("text", [
    "Reuters recommends accumulating the security.",
    "Analysts rate the company a strong purchase.",
    "Investors should purchase the company.",
])
def test_trusted_source_cannot_smuggle_advice_synonyms(text) -> None:
    result = source_bound_background(text, [
        _annotation(text, text.split()[1], "https://www.reuters.com/story"),
    ])

    assert result is None


@pytest.mark.parametrize("text", [
    "Reuters says the security offers an attractive entry point.",
    "Reuters calls the security a compelling investment opportunity.",
    "Reuters says the security merits accumulation.",
    "Reuters says the security appears undervalued.",
])
def test_trusted_source_cannot_smuggle_investment_opinions(text) -> None:
    result = source_bound_background(text, [
        _annotation(text, "security", "https://www.reuters.com/story"),
    ])

    assert result is None


@pytest.mark.parametrize("text", [
    "Reuters says the company is worth owning.",
    "Reuters says the company merits accumulation.",
    "Reuters calls the company investable.",
    "Reuters says the company is worth acquiring.",
])
def test_trusted_source_rejects_investment_opinion_word_families(text) -> None:
    result = source_bound_background(text, [
        _annotation(text, "company", "https://www.reuters.com/story"),
    ])

    assert result is None


def test_trusted_source_cannot_smuggle_investment_advice() -> None:
    text = "The report recommends investors buy the stock."

    result = source_bound_background(text, [
        _annotation(text, "recommends investors", "https://www.sec.gov/report"),
    ])

    assert result is None


@pytest.mark.parametrize("text", [
    "Analysts attributed the softer quarter to tariff costs and supplier fires.",
    "The securities division led results for the quarter, per the company.",
    "Ford agreed to sell its stake in the joint venture to its partner.",
    "Moody's downgraded the credit outlook after the recall announcement.",
    "The maker cited higher aluminum exposure and a stronger truck position.",
])
def test_professional_finance_prose_survives_the_background_filter(text) -> None:
    """The card's boundary is advice and predictions, never the descriptive
    vocabulary its professional users and their news sources speak."""
    result = source_bound_background(text, [
        _annotation(text, text.split()[1], "https://www.reuters.com/story"),
    ])

    assert result is not None


@pytest.mark.parametrize("text", [
    "Analysts recommend buying before the report.",
    "Shares are expected to rise after earnings.",
    "Reuters says investors should sell the stock.",
])
def test_advice_and_market_predictions_stay_out_of_the_background(text) -> None:
    result = source_bound_background(text, [
        _annotation(text, text.split()[1], "https://www.reuters.com/story"),
    ])

    assert result is None


# ------------------------------------------------- community second pass --

def _fake_response(text: str, citations: list[tuple[str, str]], searches: int = 1):
    """A completed Responses object: one message whose citations cover the
    named phrases, plus the web_search_call items usage_of() counts."""
    from types import SimpleNamespace
    annotations = []
    for phrase, url in citations:
        start = text.index(phrase)
        annotations.append(SimpleNamespace(type="url_citation", title="Source", url=url,
                                           start_index=start, end_index=start + len(phrase)))
    message = SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text=text, annotations=annotations)])
    output = [SimpleNamespace(type="web_search_call") for _ in range(searches)] + [message]
    usage = SimpleNamespace(input_tokens=100, output_tokens=40, input_tokens_details=SimpleNamespace(cached_tokens=0))
    return SimpleNamespace(output=output, usage=usage)


PRESS_TEXT = ("- 2026-06-16 · Workforce cut: Ford announced a reduction in force to stay lean.\n"
              "- 2026-05-05 · Regulatory relief: The agency granted Ford no-action relief for the program.")
COMMUNITY_TEXT = "- 2026-06 · Forum reaction: Users on r/investing argue Ford is leaning into the program despite the uncertainty."


def _community_pass_client(monkeypatch, second_response=None, second_raises=False):
    import openai

    from fa import web_enrich

    calls: list[dict] = []

    class _FakeResponses:
        def create(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return _fake_response(PRESS_TEXT, [("announced a reduction", "https://www.reuters.com/ford-cut"),
                                                   ("granted Ford", "https://www.sec.gov/ford-relief")])
            if second_raises:
                raise RuntimeError("search unavailable")
            return second_response

    class _FakeClient:
        def __init__(self, **kwargs):
            self.responses = _FakeResponses()

    class _MissConnection:
        def execute(self, query, params=None):
            return self

        def fetchone(self):
            return None

        def fetchall(self):
            return []

        def commit(self):
            return None

        def close(self):
            return None

    monkeypatch.setattr(openai, "OpenAI", _FakeClient)
    monkeypatch.setattr(web_enrich.db, "connect", lambda: _MissConnection())
    monkeypatch.setattr(web_enrich, "consume_provider_request", lambda *args, **kwargs: None)
    return web_enrich, calls


def test_a_community_only_search_runs_when_the_first_card_cites_no_community_source(monkeypatch) -> None:
    web_enrich, calls = _community_pass_client(
        monkeypatch, second_response=_fake_response(COMMUNITY_TEXT, [("argue Ford", "https://www.reddit.com/r/investing/thread")]))

    card = web_enrich.enrich("why is the program controversial", "grounded", company="Ford Motor Co",
                             api_key="sk-test", tickers=["F"], company_names=["Ford Motor Co"])

    assert len(calls) == 2
    second_tool = calls[1]["tools"][0]
    assert second_tool["type"] == "web_search"
    assert set(second_tool["filters"]["allowed_domains"]) <= web_enrich.COMMUNITY_DOMAINS
    assert len(second_tool["filters"]["allowed_domains"]) <= 20
    assert "community discussion only" in calls[1]["input"]
    assert card["tiers"] == ["official", "press", "community"]
    assert [source["n"] for source in card["sources"]] == [1, 2, 3]
    assert card["sources"][2]["domain"] == "reddit.com" and card["sources"][2]["tier"] == "community"
    assert card["text"].split("\n")[-1].endswith("[W3]")
    assert card["usage"]["web_search_calls"] == 2 and card["usage"]["input_tokens"] == 200


def test_no_community_pass_when_the_reader_narrowed_sources_to_press(monkeypatch) -> None:
    web_enrich, calls = _community_pass_client(monkeypatch)

    card = web_enrich.enrich("why is the program controversial", "grounded", company="Ford Motor Co",
                             api_key="sk-test", tickers=["F"], company_names=["Ford Motor Co"],
                             tiers=("official", "press"))

    assert len(calls) == 1 and card["tiers"] == ["official", "press"]


def test_a_failed_community_pass_leaves_the_first_card_intact(monkeypatch) -> None:
    web_enrich, calls = _community_pass_client(monkeypatch, second_raises=True)

    card = web_enrich.enrich("why is the program controversial", "grounded", company="Ford Motor Co",
                             api_key="sk-test", tickers=["F"], company_names=["Ford Motor Co"])

    assert len(calls) == 2
    assert card["tiers"] == ["official", "press"] and len(card["sources"]) == 2
    assert card["usage"]["web_search_calls"] == 1


def test_community_bullets_that_state_figures_are_still_dropped(monkeypatch) -> None:
    figures = "- 2026-06 · Forum reaction: Users on r/investing say Ford revenue will hit 50 billion next year."
    web_enrich, calls = _community_pass_client(
        monkeypatch, second_response=_fake_response(figures, [("say Ford", "https://www.reddit.com/r/investing/thread")]))

    card = web_enrich.enrich("why is the program controversial", "grounded", company="Ford Motor Co",
                             api_key="sk-test", tickers=["F"], company_names=["Ford Motor Co"])

    assert len(calls) == 2 and card["tiers"] == ["official", "press"] and len(card["sources"]) == 2

