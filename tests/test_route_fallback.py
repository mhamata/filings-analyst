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
    assert out["analysis"]["route"] == "numeric"                 # the facts stay available
    assert out["analysis"]["route_fallback"] == "numeric_with_passages"
    assert "facts_payload" not in out and out["retries"] == 0 and out["verification_failed"] is False
    assert [(e["rule"], e["decision"]) for e in events] == [("route_fallback", "pass")]


def test_graph_wires_the_fallback_back_into_retrieval():
    compiled = graph.build_graph()
    graph_def = compiled.get_graph()
    edges = {(e.source, e.target) for e in graph_def.edges}
    assert ("verify", "numeric_fallback") in edges
    assert ("numeric_fallback", "retrieve") in edges


def test_last_year_without_a_year_means_the_latest_annual_filing():
    assert graph._question_requests_latest_year("What was NVIDIA's employee attrition rate last year?")
    assert graph._question_requests_latest_year("How much did Apple spend on R&D in the most recent fiscal year?")
    assert not graph._question_requests_latest_year("What was revenue in fiscal 2025?")
    assert not graph._question_requests_latest_year("What happened last quarter?")


def test_grounded_absence_recognises_honest_missing_statements():
    from eval.run_experiments import grounded_absence
    for answer in ("Microsoft's FY2026 10-K does not state exactly how many GPUs it operated. [1]",
                   "The provided context does not include any Apple filing for that quarter, so the revenue is missing from the materials. [1]",
                   "The filing does not name any of the specific China-based customers. [2]",
                   "The excerpt only says its datacenters depend on servers. [1]"):
        assert grounded_absence({"answer": answer, "route": "narrative", "citations": [{"n": 1}]}), answer
    assert not grounded_absence({"answer": "Revenue was $94.0 billion. [1]", "route": "narrative", "citations": [{"n": 1}]})
    assert not grounded_absence({"answer": "The filing does not state it.", "route": "narrative", "citations": []})


def test_a_company_named_by_its_first_word_is_an_explicit_mention():
    assert graph._question_names_leading_token("What damages did the Netlist verdict assign to Micron?", "Micron Technology Inc")
    assert graph._question_names_leading_token("Tell me about Robinhood's risk with Virtu", "Robinhood Markets, Inc.")
    assert not graph._question_names_leading_token("General questions about the market", "General Motors Company")
    assert not graph._question_names_leading_token("What is a micron?", "Microsoft Corporation")


def test_numeric_route_decisions_are_recorded(monkeypatch):
    monkeypatch.setattr(graph, "fact_answer_discrepancies",
                        lambda draft, evidence, analysis=None, blocks=None: ["$1.0 billion does not match [F1]"])
    token = rule_events.start()
    try:
        graph.verify({"facts_payload": {"per_company": [{"company": "Apple", "ticker": "AAPL", "cik": 1,
                                                          "results": [{"evidence_id": "F1"}]}]},
                      "draft": "Revenue was $1.0 billion. [F1]", "retries": 3, "failure_count": None, "analysis": {}})
    finally:
        events = rule_events.drain(token)
    assert [(e["rule"], e["decision"]) for e in events] == [("fact_value", "fail")]
