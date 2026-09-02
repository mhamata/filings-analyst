"""Every verifier decision is recorded as an event so the rules can be graded."""
from __future__ import annotations

from fa import graph, rule_events, web_enrich


def _collect(fn):
    token = rule_events.start()
    try:
        result = fn()
    finally:
        events = rule_events.drain(token)
    return result, events


def test_recording_is_a_no_op_without_a_collector():
    rule_events.record("figure_bound", "fail", "x")   # must not raise
    assert rule_events.active() is False


def test_verifier_emits_pass_and_fail_events_with_evidence():
    block = {"n": 1, "header": "Co | 10-K | 1A",
             "text": "We route orders to several liquidity providers and operate 24 data centers."}
    state = {"standalone_question": "How are orders routed?",
             "draft": ("The company operates 24 data centers. [1] "
                       "Virtu handled 60% of the flow. [1] "
                       "Orders go to the Apex 24 Hour Desk. [1]"),
             "blocks": [block], "analysis": {}, "draft_quotes": {}, "draft_figures": {},
             "retries": 3, "failure_count": None}

    result, events = _collect(lambda: graph._verify_narrative(state))

    by_rule = {}
    for event in events:
        by_rule.setdefault((event["rule"], event["decision"]), []).append(event)
    assert ("count_bound", "pass") in by_rule            # 24 data centers, bound or copied
    assert ("figure_bound", "fail") in by_rule           # 60% is not in the passage
    assert ("name_in_passage", "fail") in by_rule        # Apex 24 Hour Desk
    assert ("sentence_removed", "fail") in by_rule
    fail = by_rule[("figure_bound", "fail")][0]
    assert fail["token"] == "60%" and "liquidity providers" in fail["evidence"]
    assert by_rule[("citation_required", "pass")]
    removed = by_rule[("sentence_removed", "fail")][0]
    assert removed["figures_present"] is False and removed["quote_covered"] is False
    assert result["omitted_sentences"] == 2


def test_web_card_drops_are_events_too():
    text, spans = "- Community view: Commenters say Virtu handles 60% of the flow.", None
    annotations = [{"url": "https://www.reddit.com/r/x/", "title": "r", "start": 0, "end": len(text)}]

    _, events = _collect(lambda: web_enrich.source_bound_background(text, annotations, tiers=web_enrich.TIERS))

    assert [(e["rule"], e["decision"]) for e in events] == [("web_figure_rule", "fail")]


def test_events_are_capped_and_compact():
    token = rule_events.start()
    for i in range(rule_events.MAX_EVENTS + 20):
        rule_events.record("figure_bound", "pass", "s" * 1000, token="t" * 200)
    events = rule_events.drain(token)
    assert len(events) == rule_events.MAX_EVENTS
    assert len(events[0]["sentence"]) == 400 and len(events[0]["token"]) == 80
