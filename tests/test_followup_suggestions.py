"""Follow-up suggestions point somewhere new and never echo the question."""
from fa.graph import suggested_followups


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
