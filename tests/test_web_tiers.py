"""The web background searches the open web with tiered sources: every
source gets a tier badge, only lookalikes and document mirrors are blocked,
community sources are opinion without figures, and the card streams."""
from __future__ import annotations

from types import SimpleNamespace

from fa import graph, pipeline, web_enrich
from ui import webcard


# ----------------------------------------------------------------- tiers --

def test_sources_are_classed_into_tiers():
    tier = web_enrich.tier_of
    assert tier("https://www.sec.gov/newsroom/press-releases/2020-321") == "official"
    assert tier("https://cdn.finra.org/606/2024/x.pdf") == "official"
    assert tier("https://www.nhtsa.gov/recalls") == "official"
    assert tier("https://www.reuters.com/markets/x") == "press"
    assert tier("https://www.fool.com/earnings/x") == "press"
    assert tier("https://en.wikipedia.org/wiki/Virtu_Financial") == "press"
    assert tier("https://www.reddit.com/r/investing/comments/abc/") == "community"
    assert tier("https://news.ycombinator.com/item?id=1") == "community"
    assert tier("https://some-unknown-blog.example/post") == "web"
    assert tier("https://robinhood.com/us/en/support/", frozenset({"robinhood.com"})) == "official"


def test_lookalikes_mirrors_and_unsafe_urls_are_blocked():
    tier = web_enrich.tier_of
    assert tier("http://www.reuters.com/x") == "blocked"
    assert tier("https://user:pass@www.reuters.com/x") == "blocked"
    assert tier("https://www.reuters.com:8443/x") == "blocked"
    assert tier("https://finra-news.co/alert") == "blocked"
    assert tier("https://secgov.info/filing") == "blocked"
    assert tier("https://xn--80ak6aa92e.com/x") == "blocked"
    assert tier("https://93.184.216.34/x") == "blocked"
    assert tier("https://www.scribd.com/document/1/hood-10k") == "blocked"
    assert web_enrich.is_credible("https://www.reddit.com/r/x") is False
    assert web_enrich.is_credible("https://www.reuters.com/x") is True


def test_tier_choices_map_to_allowed_tiers():
    assert web_enrich.tiers_for("official") == ("official",)
    assert web_enrich.tiers_for("press") == ("official", "press")
    assert web_enrich.tiers_for("all") == web_enrich.TIERS
    assert web_enrich.tiers_for(None) == web_enrich.TIERS
    assert "Reddit" in web_enrich._tier_instruction(web_enrich.TIERS)
    assert "only official" in web_enrich._tier_instruction(("official",))


# ------------------------------------------------------- tier-aware filter --

def _bullets(*lines):
    text = "\n".join(lines)
    spans, position = [], 0
    for line in lines:
        spans.append((position, position + len(line)))
        position += len(line) + 1
    return text, spans


def test_community_bullets_are_kept_as_opinion_but_lose_figures():
    text, spans = _bullets(
        "- Community view: Users on r/investing argue the overnight venue is fragile.",
        "- Community claim: A Reddit user says Virtu handles 60% of Robinhood's flow.",
        "- 2025-01-13 · SEC settlement: The SEC said the broker-dealers would pay $45 million.")
    annotations = [
        {"url": "https://www.reddit.com/r/investing/comments/a/", "title": "r/investing", "start": spans[0][0], "end": spans[0][1]},
        {"url": "https://www.reddit.com/r/wallstreetbets/comments/b/", "title": "wsb", "start": spans[1][0], "end": spans[1][1]},
        {"url": "https://www.sec.gov/newsroom/press-releases/2025-5", "title": "SEC", "start": spans[2][0], "end": spans[2][1]},
    ]

    card = web_enrich.source_bound_background(text, annotations, tiers=web_enrich.TIERS)

    lines = card["text"].split("\n")
    assert len(lines) == 2
    assert lines[0].startswith("- 2025-01-13 · SEC settlement")   # dated official first
    assert lines[1].startswith("- Community view")
    assert "60%" not in card["text"]
    assert [s["tier"] for s in card["sources"]] == ["official", "community"]
    assert card["tiers"] == ["official", "community"]
    assert card["dropped_units"] == 1


def test_narrowing_the_tiers_drops_community_bullets_and_their_sources():
    text, spans = _bullets(
        "- Community view: Users on r/investing argue the overnight venue is fragile.",
        "- Press report: Reuters reported the overnight system crashed in August 2024.")
    annotations = [
        {"url": "https://www.reddit.com/r/investing/comments/a/", "title": "r", "start": spans[0][0], "end": spans[0][1]},
        {"url": "https://www.reuters.com/markets/x", "title": "Reuters", "start": spans[1][0], "end": spans[1][1]},
    ]

    card = web_enrich.source_bound_background(text, annotations, tiers=("official", "press"))

    # a single surviving unit is rendered as prose, not a one-item list
    assert card["text"] == "Press report: Reuters reported the overnight system crashed in August 2024. [W1]"
    assert [s["domain"] for s in card["sources"]] == ["reuters.com"]


def test_default_filter_still_behaves_like_the_historical_allowlist():
    text = "A forum post claims the product was cancelled."
    annotations = [{"url": "https://forum.example/thread", "title": "t", "start": 0, "end": len(text)}]

    assert web_enrich.source_bound_background(text, annotations) is None
    assert web_enrich.source_bound_background(text, annotations, tiers=web_enrich.TIERS)["sources"][0]["tier"] == "web"


def test_who_is_bullet_leads_and_dated_bullets_run_newest_first():
    text, spans = _bullets(
        "- 2020-12-17 · Best execution case: The SEC charged Robinhood over execution quality.",
        "- Who is Virtu: Virtu Financial is a wholesale market maker.",
        "- 2025-03-07 · FINRA order: FINRA fined the broker-dealers.",
        "- Market structure: Overnight venues are thinner than regular hours.")
    annotations = [{"url": f"https://www.sec.gov/x{i}", "title": "SEC", "start": s, "end": e}
                   for i, (s, e) in enumerate(spans)]

    card = web_enrich.source_bound_background(text, annotations, tiers=web_enrich.TIERS)

    labels = [line.split(" [W")[0] for line in card["text"].split("\n")]
    assert labels[0].startswith("- Who is Virtu")
    assert labels[1].startswith("- 2025-03-07")
    assert labels[2].startswith("- 2020-12-17")
    assert labels[3].startswith("- Market structure")


# ------------------------------------------------------------ follow-ups --

def test_followups_are_split_from_the_bullets_and_typed():
    text = ("- Label: A bullet. \n"
            "FOLLOW-UPS\n"
            "- (filings) What does the 10-K say about liquidity providers\n"
            "- (web) How did Virtu respond to the outage?\n"
            "- (filings) What does the 10-K say about liquidity providers?\n")

    body, followups = web_enrich.split_followups(text)

    assert body.strip() == "- Label: A bullet."
    assert followups == [
        {"text": "What does the 10-K say about liquidity providers?", "kind": "filings"},
        {"text": "How did Virtu respond to the outage?", "kind": "web"},
    ]


def test_assemble_card_attaches_followups_and_ignores_annotations_in_the_tail():
    text = "- Press report: Reuters reported the crash.\nFOLLOW-UPS\n- (web) What next?"
    end = text.index("\nFOLLOW-UPS")
    annotations = [
        {"url": "https://www.reuters.com/x", "title": "R", "start": 0, "end": end},
        {"url": "https://www.reddit.com/r/x", "title": "r", "start": end + 12, "end": len(text)},
    ]

    card = web_enrich.assemble_card(text, annotations, tiers=web_enrich.TIERS)

    assert card["followups"] == [{"text": "What next?", "kind": "web"}]
    assert [s["domain"] for s in card["sources"]] == ["reuters.com"]


# ------------------------------------------------------------- streaming --

def _delta(text):
    return SimpleNamespace(type="response.output_text.delta", delta=text)


def _annotation(url, start, end):
    return SimpleNamespace(type="response.output_text.annotation.added",
                           annotation=SimpleNamespace(type="url_citation", url=url, title="t",
                                                      start_index=start, end_index=end))


def test_stream_events_fold_into_text_annotations_and_line_callbacks():
    first = "- Press report: Reuters reported the crash."
    second = "- Community view: Users argue the venue is fragile."
    events = [
        _delta(first[:20]), _delta(first[20:]), _delta("\n"),
        _annotation("https://www.reuters.com/x", 0, len(first)),
        _delta(second[:10]), _delta(second[10:]), _delta("\n"),
        _annotation("https://www.reddit.com/r/x", len(first) + 1, len(first) + 1 + len(second)),
        _delta("FOLLOW-UPS\n- (web) What next?"),
        SimpleNamespace(type="response.completed", response=SimpleNamespace(usage=None)),
    ]
    partials = []

    text, annotations, final = web_enrich.consume_stream(
        events, on_lines=lambda t, a: partials.append((t, len(a))))

    assert text.startswith(first) and text.endswith("What next?")
    assert [a["url"] for a in annotations] == ["https://www.reuters.com/x", "https://www.reddit.com/r/x"]
    assert final is not None
    # the callback fires as the renderable prefix or its annotations change
    assert (first, 1) in partials
    assert partials[-1][1] == 2


def test_enrich_streams_when_a_partial_callback_is_given(monkeypatch):
    first = "- Press report: Reuters reported the crash."
    second = "- Community view: Users argue the venue is fragile."
    body = f"{first}\n{second}\nFOLLOW-UPS\n- (filings) What does the 10-K say?"
    events = [
        _delta(first + "\n"), _annotation("https://www.reuters.com/x", 0, len(first)),
        _delta(second + "\n"), _annotation("https://www.reddit.com/r/x", len(first) + 1, len(first) + 1 + len(second)),
        _delta("FOLLOW-UPS\n- (filings) What does the 10-K say?"),
        SimpleNamespace(type="response.completed", response=None),
    ]
    calls = {}

    class Responses:
        def create(self, **kwargs):
            calls.update(kwargs)
            assert kwargs.get("stream") is True
            return iter(events)

    class Client:
        def __init__(self, **kwargs):
            self.responses = Responses()

    import openai
    monkeypatch.setattr(openai, "OpenAI", Client)
    monkeypatch.setattr(web_enrich, "_cache_lookup", lambda key: None)
    monkeypatch.setattr(web_enrich, "_cache_store", lambda key, payload: None)
    monkeypatch.setattr(web_enrich, "consume_provider_request", lambda prompts: None)
    monkeypatch.setattr(web_enrich, "_mentions_company", lambda *a, **k: True)
    partials = []

    card = web_enrich.enrich("q", "grounded", "Robinhood Markets", tickers=["HOOD"],
                             company_names=["Robinhood Markets"], tiers=web_enrich.TIERS,
                             on_partial=partials.append)

    assert partials and partials[0]["streaming"] is True
    assert partials[0]["text"].startswith("Press report")   # one unit renders as prose
    assert card["followups"] == [{"text": "What does the 10-K say?", "kind": "filings"}]
    assert [s["tier"] for s in card["sources"]] == ["press", "community"]
    assert "filters" not in calls["tools"][0]          # open web: no search-time allowlist
    assert "Reddit" in calls["input"]


def test_narrow_tiers_filter_at_search_time(monkeypatch):
    calls = {}

    class Responses:
        def create(self, **kwargs):
            calls.update(kwargs)
            return SimpleNamespace(output=[])

    class Client:
        def __init__(self, **kwargs):
            self.responses = Responses()

    import openai
    monkeypatch.setattr(openai, "OpenAI", Client)
    monkeypatch.setattr(web_enrich, "_cache_lookup", lambda key: None)
    monkeypatch.setattr(web_enrich, "consume_provider_request", lambda prompts: None)

    web_enrich.enrich("q", "g", "Co", tiers=("official",))
    official_only = calls["tools"][0]["filters"]["allowed_domains"]
    web_enrich.enrich("q", "g", "Co", tiers=("official", "press"))
    with_press = calls["tools"][0]["filters"]["allowed_domains"]

    assert "sec.gov" in official_only and "reuters.com" not in official_only
    assert "reuters.com" in with_press and len(with_press) <= 20


# ------------------------------------------------------------- plumbing --

def test_pipeline_passes_the_tier_setting_and_callback_to_the_graph(monkeypatch):
    seen = {}

    def fake_enrich(question, grounded, company, **kwargs):
        seen.update(kwargs)
        return {"text": "- A: b. [W1]", "sources": [], "tiers": [], "followups": []}

    monkeypatch.setattr(web_enrich, "enrich", fake_enrich)
    token = graph.ENRICH_ENABLED.set(True)
    tiers_token = graph.ENRICH_TIERS.set(("official", "press"))
    partial_token = graph.ENRICH_ON_PARTIAL.set(print)
    try:
        graph.enrich_node({"analysis": {"route": "narrative", "tickers": ["HOOD"],
                                        "company_names": ["Robinhood Markets"]},
                           "answer": "x", "standalone_question": "q"})
    finally:
        graph.ENRICH_ENABLED.reset(token)
        graph.ENRICH_TIERS.reset(tiers_token)
        graph.ENRICH_ON_PARTIAL.reset(partial_token)

    assert seen["tiers"] == ("official", "press")
    assert seen["on_partial"] is print


def test_pipeline_answer_accepts_the_new_arguments():
    import inspect
    params = inspect.signature(pipeline.answer).parameters
    assert "web_tiers" in params and "on_background" in params


# -------------------------------------------------------------------- UI --

def test_card_html_shows_dates_labels_badges_and_a_who_is_line():
    enrichment = {
        "text": ("- Who is Virtu: Virtu Financial is a wholesale market maker. [W1]\n"
                 "- 2025-01-13 · SEC settlement: The broker-dealers paid $45 million. [W2]\n"
                 "- Community view: Users on r/investing argue the venue is fragile. [W3]"),
        "sources": [
            {"n": 1, "url": "https://en.wikipedia.org/wiki/Virtu", "domain": "wikipedia.org", "tier": "press", "title": "Virtu"},
            {"n": 2, "url": "https://www.sec.gov/x", "domain": "sec.gov", "tier": "official", "title": "SEC"},
            {"n": 3, "url": "https://www.reddit.com/r/investing/", "domain": "reddit.com", "tier": "community", "title": "r"},
        ],
        "tiers": ["official", "press", "community"],
    }

    html = webcard.card_body_html(enrichment, "answer-0-web-source")

    assert html.startswith('<div class="fa-web-who"><b>Who is Virtu:</b>')
    assert '<span class="fa-web-date">2025-01-13</span>' in html
    assert '<b>SEC settlement:</b>' in html
    assert html.count('class="fa-tier fa-tier-official"') == 1
    assert html.count('class="fa-tier fa-tier-community"') == 1
    assert 'href="#answer-0-web-source-w2"' in html
    assert '<span class="num">$45</span>' in html
    assert "Community</span>" in webcard.legend_html(enrichment)
    assert webcard.web_search_url("How did Virtu respond?") == "https://www.google.com/search?q=How+did+Virtu+respond%3F"


# ------------------------------------------------- figure rule precision --

def test_dates_and_numbers_in_names_are_not_figures_even_in_strict_mode():
    forbidden = web_enrich._forbidden_background_sentence
    assert forbidden("2023-05-10 · Overnight venue: When Robinhood launched its 24 Hour Market, "
                     "symbols were chosen from Blue Ocean ATS volume.", strict=True) is False
    assert forbidden("Users on r/investing argue Rule 606 reports hide overnight routing.", strict=True) is False
    assert forbidden("On August 5, 2024 the overnight session did not open.", strict=True) is False
    assert forbidden("Commenters say Virtu handles 60% of the flow.", strict=True) is True
    assert forbidden("A Reddit user says the fine was $45 million.", strict=True) is True


def test_a_fine_beside_the_word_revenue_is_not_a_financial_result():
    forbidden = web_enrich._forbidden_background_sentence
    assert forbidden("The SEC charged Robinhood with misleading customers about its revenue "
                     "sources and failing its best-execution duty; Robinhood agreed to pay a "
                     "$65 million penalty.") is False
    assert forbidden("Robinhood's revenue rose 20% to $2.1 billion.") is True
    assert forbidden("Analysts put the company's revenue near $3 billion for the year.") is True


def test_identifiers_with_digits_are_not_figures():
    forbidden = web_enrich._forbidden_background_sentence
    assert forbidden("NHTSA opened Engineering Analysis EA26002 into the driver-assistance system.", strict=True) is False
    assert forbidden("Commenters compared the 10-K language with the 8-K filed a week later.", strict=True) is False
    assert forbidden("Commenters say the recall covers 2 million vehicles.", strict=True) is True
