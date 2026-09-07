"""The web background reads as labeled, dated bullets with a tier each, a
who-is line, sources with badges, and follow-ups that go somewhere."""
from fa.present import webcard

ENRICHMENT = {
    "text": ("- Who is Virtu: Virtu Financial is a wholesale market maker. [W1]\n"
             "- 2025-01-13 · SEC settlement: The broker-dealers paid $45 million. [W2]\n"
             "- Community view: Users on r/investing argue the venue is fragile. [W3]"),
    "sources": [
        {"n": 1, "url": "https://en.wikipedia.org/wiki/Virtu", "domain": "wikipedia.org", "tier": "press", "title": "Virtu"},
        {"n": 2, "url": "https://www.sec.gov/x", "domain": "sec.gov", "tier": "official", "title": "SEC"},
        {"n": 3, "url": "https://www.reddit.com/r/investing/", "domain": "reddit.com", "tier": "community", "title": "r"},
    ],
    "tiers": ["official", "press", "community"],
    "followups": [
        {"text": "What does the 10-K say about liquidity providers?", "kind": "filings"},
        {"text": "How did Virtu respond to the outage?", "kind": "web"},
    ],
}


def test_the_card_lifts_the_who_is_line_and_keeps_dates_labels_and_tiers():
    who = webcard.who_is(ENRICHMENT)
    assert who == {"date": None, "label": "Who is Virtu",
                   "body": "Virtu Financial is a wholesale market maker. [W1]",
                   "markers": [1], "tier": "press"}
    settlement, community = webcard.web_units(ENRICHMENT)
    assert settlement == {"date": "2025-01-13", "label": "SEC settlement",
                          "body": "The broker-dealers paid $45 million. [W2]",
                          "markers": [2], "tier": "official"}
    assert community["date"] is None and community["label"] == "Community view"
    assert community["tier"] == "community" and community["markers"] == [3]


def test_a_bullet_wears_the_best_tier_among_its_sources():
    card = {"text": "- Mixed: Cited twice. [W2] [W3]\n- Uncited: No marker here.",
            "sources": [{"n": 2, "tier": "community"}, {"n": 3, "tier": "official"}]}
    mixed, uncited = webcard.web_units(card)
    assert mixed["tier"] == "official" and mixed["markers"] == [2, 3]
    assert uncited["tier"] == "web" and uncited["markers"] == []


def test_the_legend_lists_the_card_tiers_or_falls_back_to_the_sources():
    assert webcard.legend_tiers(ENRICHMENT) == ["official", "press", "community"]
    assert webcard.legend_tiers({"sources": ENRICHMENT["sources"]}) == ["community", "official", "press"]
    assert webcard.legend_tiers({}) == []
    assert webcard.TIER_LABELS == {"official": "Official", "press": "Press", "community": "Community", "web": "Web"}


def test_sources_are_labelled_with_their_marker_and_domain():
    wiki, sec, reddit = webcard.web_sources(ENRICHMENT)
    assert wiki["label"] == "[W1] wikipedia.org" and wiki["url"] == "https://en.wikipedia.org/wiki/Virtu"
    assert wiki["aria"] == "Open web source W1 in a new tab" and wiki["tier"] == "press"
    assert sec["n"] == 2 and reddit["tier"] == "community"
    (rejected,) = webcard.web_sources({"sources": [{"n": 4, "url": "http://insecure.example/x", "tier": "web"}]})
    assert rejected["url"] is None and rejected["label"] == "[W4] Web source"


def test_followups_split_into_filings_chips_and_web_searches():
    followups = webcard.web_followups(ENRICHMENT)
    assert followups["filings"] == ["What does the 10-K say about liquidity providers?"]
    assert followups["web"] == [{
        "text": "How did Virtu respond to the outage?",
        "url": "https://www.google.com/search?q=How+did+Virtu+respond+to+the+outage%3F",
        "aria": "Search the web for: How did Virtu respond to the outage?",
    }]
    many = {"followups": [{"text": f"Filing question {i}?", "kind": "filings"} for i in range(5)]
            + [{"text": f"Web question {i}?", "kind": "web"} for i in range(4)]
            + [{"text": "", "kind": "web"}]}
    assert len(webcard.web_followups(many)["filings"]) == 4
    assert len(webcard.web_followups(many)["web"]) == 3


def test_web_search_url_encodes_the_question():
    assert webcard.web_search_url("How did Virtu respond?") == "https://www.google.com/search?q=How+did+Virtu+respond%3F"


def test_the_empty_card_explains_why():
    assert webcard.empty_note({"text": "", "sources": [], "empty": True, "reason": "operator_budget"}) == (
        "Web background is paused for operator-funded answers under the daily spend cap. "
        "Add your own key to include it.")
    assert webcard.empty_note({"text": "", "sources": [], "empty": True}) == (
        "Web background: no credible web sources were found for this answer.")
    assert webcard.empty_note(ENRICHMENT) is None
    assert webcard.empty_note(None) is None


def test_present_web_marks_a_streaming_card_and_withholds_followups_and_thumbs():
    streaming = webcard.present_web({**ENRICHMENT, "streaming": True}, can_rate=True)
    assert streaming["label"] == "Background from the web · not from filings · still searching"
    assert streaming["streaming"] is True
    assert streaming["followups"] == {"filings": [], "web": []}
    assert streaming["can_rate"] is False
    assert len(streaming["units"]) == 2 and streaming["who_is"]["label"] == "Who is Virtu"
    final = webcard.present_web(ENRICHMENT, can_rate=True)
    assert final["label"] == "Background from the web · not from filings"
    assert final["can_rate"] is True and final["followups"]["filings"]
    assert final["followups_label"] == "People also ask"
    assert final["beyond_label"] == "Beyond the filings"
    assert final["thumbs"] == {"prompt": "Was this background useful?", "thanks": "Thanks for the feedback.",
                               "up_help": "This background was useful",
                               "down_help": "This background was not useful"}
    assert final["legend_tiers"] == ["official", "press", "community"]
    assert final["empty_note"] is None
    assert webcard.present_web(ENRICHMENT)["can_rate"] is False


def test_present_web_is_absent_without_a_card():
    assert webcard.present_web(None) is None
    assert webcard.present_web({"text": "", "sources": []}) is None
    empty = webcard.present_web({"text": "", "sources": [], "empty": True, "reason": "operator_budget"})
    assert empty["empty_note"].startswith("Web background is paused")
    assert empty["units"] == [] and empty["sources"] == [] and empty["who_is"] is None
    assert empty["can_rate"] is False


def test_only_the_first_who_is_bullet_is_lifted():
    card = {"text": "- Who is Virtu: A market maker. [W1]\n- What is Blue Ocean: An overnight venue. [W1]",
            "sources": [{"n": 1, "tier": "press"}]}
    assert webcard.who_is(card)["label"] == "Who is Virtu"
    (unit,) = webcard.web_units(card)
    assert unit["label"] == "What is Blue Ocean"


def test_a_label_that_carries_a_marker_is_not_a_label():
    (unit,) = webcard.web_units({"text": "- Reuters [W1]: said the venue crashed.", "sources": [{"n": 1, "tier": "press"}]})
    assert unit["label"] is None
    assert unit["body"] == "Reuters [W1]: said the venue crashed."
    assert unit["tier"] == "press"


def test_prose_and_numbered_bullets_are_units_too():
    card = {"text": "Press report: Reuters reported the crash. [W1]\n1. Second point.\n\n• Third point.",
            "sources": [{"n": 1, "tier": "press"}]}
    units = webcard.web_units(card)
    assert [unit["body"] for unit in units] == ["Reuters reported the crash. [W1]", "Second point.", "Third point."]
    assert units[0]["label"] == "Press report" and units[1]["label"] is None
