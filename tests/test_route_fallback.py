"""Explanation questions are answered from prose whatever metric they name,
and a numeric answer that cannot be verified falls back to prose once."""
from fa import graph, rule_events


def test_intent_reads_why_and_how_as_explanation_and_what_was_as_value():
    intent = graph.question_intent
    assert intent("What was the main driver of AWS sales growth in Q2 2026?") == "explain"
    assert intent("Why did Apple's gross margin fall?") == "explain"
    assert intent("How did NVIDIA describe its supply commitments?") == "explain"
    assert intent("What does Meta say about Reality Labs revenue?") == "explain"
    assert intent("What was Apple's revenue in the most recent quarter?") == "value"
    assert intent("How much did Tesla spend on capital expenditures?") == "value"
    assert intent("Compare Apple and Microsoft revenue for 2025") is None


def test_verify_routes_a_dead_numeric_answer_to_the_fallback_once():
    state = {"feedback": "", "verification_failed": True, "facts_payload": {"per_company": []},
             "blocks": [], "analysis": {"route": "numeric"}}
    assert graph._route_after_verify(state) == "numeric_fallback"
    state["analysis"]["route_fallback"] = "numeric_unverified"
    assert graph._route_after_verify(state) == "finish"
    assert graph._route_after_verify({"feedback": "fix", "verification_failed": True,
                                      "facts_payload": {"x": 1}, "blocks": [], "analysis": {}}) == "generate"
    assert graph._route_after_verify({"feedback": "", "verification_failed": True,
                                      "facts_payload": None, "blocks": [], "analysis": {}}) == "finish"


def test_fallback_node_restarts_on_the_narrative_path_with_provenance():
    token = rule_events.start()
    try:
        out = graph.numeric_fallback({"analysis": {"route": "numeric", "tickers": ["META"]},
                                      "standalone_question": "What was Meta's DAP for June 2026?",
                                      "facts_payload": {"per_company": []}, "retries": 2})
    finally:
        events = rule_events.drain(token)
    assert out["analysis"]["route"] == "narrative"
    assert out["analysis"]["route_fallback"] == "numeric_unverified"
    assert out["facts_payload"] is None and out["retries"] == 0 and out["verification_failed"] is False
    assert [(e["rule"], e["decision"]) for e in events] == [("route_fallback", "pass")]


def test_graph_wires_the_fallback_back_into_retrieval():
    compiled = graph.build_graph()
    graph_def = compiled.get_graph()
    edges = {(e.source, e.target) for e in graph_def.edges}
    assert ("verify", "numeric_fallback") in edges
    assert ("numeric_fallback", "retrieve") in edges
