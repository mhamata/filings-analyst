"""Answer decoration and follow-up suggestion behavior."""
from fa.graph import suggested_followups
from ui.components import _decorate


def test_hyphen_bullets_become_a_real_list():
    html = _decorate("Two risks stand out:\n- Competition across markets [1]\n"
                     "- Regulatory exposure [2]\nBoth are material.")
    assert html.count("<li>") == 2
    assert "Competition across markets" in html
    assert "<p>Both are material.</p>" in html


def test_blank_lines_inside_a_bullet_run_keep_one_list():
    html = _decorate("- First risk [1]\n\n- Second risk [1]\n\n- Third risk [2]")
    assert html.count("<ul>") == 1
    assert html.count("<li>") == 3


def test_prose_without_bullets_stays_paragraphs():
    html = _decorate("Revenue was $200.6 billion. [F]\n\nThat was up 20%.")
    assert "<ul>" not in html
    assert html.count("<p>") == 2
    assert '<a class="cref" href="#source-f"' in html
    assert 'aria-label="Go to source F"' in html


def test_web_citation_markers_chip_too():
    html = _decorate("The actor is tracked as Midnight Blizzard. [W1]")
    assert '<a class="cref" href="#source-w1"' in html


def test_citation_chips_survive_inside_bullets():
    html = _decorate("- Competition [1]\n- Regulation [2]")
    assert html.count('<a class="cref"') == 2


def test_bare_fact_marker_targets_the_first_matching_fact_card():
    rendered = _decorate("Revenue was reported [F].", "answer-2-source", ["F1"])

    assert 'href="#answer-2-source-f1"' in rendered


def test_numeric_followups_point_at_trend_and_narrative():
    analysis = {"tickers": ["AMZN"], "metric": "revenue"}
    followups = suggested_followups(analysis, "numeric", "what was AMZN revenue last quarter")
    assert len(followups) == 3
    assert any("trended" in s for s in followups)
    assert any("risk factor" in s for s in followups)


def test_followups_do_not_echo_the_current_question():
    analysis = {"tickers": ["AMZN"], "metric": "revenue"}
    followups = suggested_followups(
        analysis, "narrative", "List every risk factor in AMZN's latest filing")
    assert all("risk factor" not in s.lower() for s in followups)


def test_refusals_get_no_followups():
    assert suggested_followups({"tickers": []}, "out_of_scope", "buy?") == []
