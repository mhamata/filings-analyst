"""Calculated quarters retain every filed input through public serialization."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
import json

import pytest

from fa import facts, graph, pipeline, statements


def ytd_rows():
    return [{"concept": "Revenues", "unit": "USD", "val": Decimal(value),
             "start_date": date(2025, 1, 1), "end_date": date.fromisoformat(end),
             "filed": date(2026, 2, 15), "form": "10-K" if index == 4 else "10-Q",
             "accession": f"0000000001-25-00000{index}", "primary_doc": f"source-{index}.htm"}
            for index, (end, value) in enumerate([
                ("2025-03-31", "10"), ("2025-06-30", "35"),
                ("2025-09-30", "77"), ("2025-12-31", "140")], 1)]


def normalized_q4():
    return statements.canonical_series(statements.line_item("revenue"), ytd_rows())["quarter"][0]


def test_q4_retains_the_ytd_calculations_instead_of_promoting_them_to_filed_facts():
    source = facts.source_snapshot(normalized_q4(), "USD")
    children = source["derivation_sources"]

    assert [(node["value"], node["derived"], [leaf["value"] for leaf in node.get("derivation_sources", [])])
            for node in children] == [(140, False, []), (10, False, []), (25, True, [35, 10]), (42, True, [77, 35])]


def test_metric_provenance_contains_only_filed_leaves_and_recomputable_intermediate_nodes():
    provenance = pipeline._metric_provenance(1, "revenue", [normalized_q4()], year_end_month=12)
    values = {source["id"]: source["value"] for source in provenance["sources"]}
    for calculation in provenance["derivations"]:
        inputs = [values[identifier] for identifier in calculation["inputs"]]
        values[calculation["id"]] = inputs[0] - sum(inputs[1:])
        assert values[calculation["id"]] == calculation["value"]

    assert ({source["value"] for source in provenance["sources"]},
            {source["derived"] for source in provenance["sources"]},
            [values[identifier] for identifier in provenance["root_inputs"]]) == ({10, 35, 77, 140}, {False}, [63])


def test_conflicting_decimal_source_values_never_share_an_evidence_identity():
    original = ytd_rows()[0]
    original["val"] = Decimal("123456789012345678901234567890.01")
    other = {**original, "val": Decimal("123456789012345678901234567890.02")}
    leaves, _, roots = pipeline._provenance_graph(1, [original, other], "USD")

    assert (len(set(roots)), [source["value"] for source in leaves]) == (2, [original["val"], other["val"]])


@pytest.mark.parametrize("fault", ["cycle", "missing_inputs", "wrong_units", "wrong_value", "nonfinite", "unsupported_operation", "malformed_identity"])
def test_incomplete_or_invalid_source_graphs_have_no_provenance(fault):
    row = normalized_q4()
    if fault == "cycle":
        row["derivation_sources"][2]["derivation_sources"][0] = row
    elif fault == "missing_inputs":
        row["derivation_sources"][2].pop("derivation_sources")
    elif fault == "wrong_units":
        row["derivation_sources"][2]["derivation_sources"][0]["unit"] = "shares"
    elif fault == "wrong_value":
        row["derivation_sources"][2]["value"] = 99
    elif fault == "nonfinite":
        row["derivation_sources"][2]["derivation_sources"][0]["value"] = Decimal("NaN")
    elif fault == "unsupported_operation":
        row["derivation_sources"][2]["derived_from"] = "unrecognized_calculation"
    else:
        row["derivation_sources"][2]["derivation_sources"][0]["accession"] = {"unreadable": True}

    assert pipeline._metric_provenance(1, "revenue", [row], year_end_month=12) is None


def test_deep_source_graphs_are_bounded_before_serialization():
    leaf = facts.source_snapshot(ytd_rows()[0], "USD")
    zero = {**leaf, "value": 0}
    source = leaf
    for _ in range(18):
        source = {**leaf, "derived": True, "derivation_sources": [source, zero]}

    with pytest.raises(ValueError, match="bound"):
        facts.source_snapshot(source, "USD")


def test_nested_decimal_sources_survive_public_facts_telemetry_and_sse_without_losing_their_tree():
    from api.streaming import frame
    table = statements.build_from_rows(ytd_rows(), "income", statements.Horizon(quarters=4, years=1), cik=1, year_end_month=12)
    entry = next(entry for entry in statements.number_cells({"income": table})
                 if entry["line"] == "revenue" and entry["period"]["key"] == "Q:2025-12-31")
    public = graph._analysis_fact(entry, "TEST", "Test company", 1, 12)
    original = deepcopy(public)
    telemetry = json.loads(pipeline._json_for_log(public))
    streamed = json.loads(frame("evidence", public).split("data: ", 1)[1])
    nested = streamed["derivation_sources"][2]

    assert (public, telemetry, nested["derived"], nested["derived_from"], nested["value"],
            nested["derivation_sources"][0]["value"], nested["derivation_sources"][0]["filed"]) == (
                original, streamed, True, "year_to_date", "25", "35", "2026-02-15")


@pytest.mark.parametrize("start", [date(2025, 2, 15), date(2025, 4, 2)])
def test_q4_cannot_be_calculated_from_overlapping_or_gapped_quarters(start):
    quarters = statements.canonical_series(statements.line_item("revenue"), ytd_rows())["quarter"][1:]
    quarters[1]["start_date"] = start

    assert facts.derive_q4(ytd_rows()[-1], quarters) is None


def test_q4_cannot_be_calculated_when_the_remaining_period_is_not_a_quarter():
    quarters = statements.canonical_series(statements.line_item("revenue"), ytd_rows())["quarter"][1:]
    annual = {**ytd_rows()[-1], "end_date": date(2025, 11, 1)}

    assert facts.derive_q4(annual, quarters) is None


@pytest.mark.parametrize("first_end,second_end", [("2025-04-10", "2025-06-20"), ("2025-07-09", "2025-09-19")])
def test_valid_ytd_buckets_do_not_create_a_residual_shorter_than_one_quarter(first_end, second_end):
    first, second = ytd_rows()[:2]
    first["end_date"], second["end_date"] = date.fromisoformat(first_end), date.fromisoformat(second_end)
    series = statements.canonical_series(statements.line_item("revenue"), [first, second])

    assert all(row["end_date"] != second["end_date"] for row in series["quarter"])


def public_q4():
    result = graph._public_fact({**normalized_q4(), "metric": "revenue", "unit": "USD", "cik": 1}, "TEST", "Test company")
    return {**result, "evidence_id": "F1", "period_label": "Q4 2025", "fiscal_year_end_month": 12}


def answer_state(result, route="numeric"):
    return {"answer": "TEST revenue was $63 in Q4 2025 [F1].", "blocks": [],
            "facts_payload": {"per_company": [{"ticker": "TEST", "company": "Test company", "cik": 1, "results": [result]}]},
            "analysis": {"route": route, "tickers": ["TEST"]}, "standalone_question": "What was TEST revenue in Q4 2025?"}


@pytest.mark.parametrize("route", ["numeric", "analysis"])
def test_ask_keeps_the_cited_root_and_adds_every_nested_formula_and_filed_leaf(route):
    from api.schemas import Citation
    from api.streaming import frame
    finished = graph.finish(answer_state(public_q4(), route))
    citations = {str(citation["n"]): citation for citation in finished["citations"]}
    root = citations["F1"]
    reconstructed = {}
    def value(identifier):
        node = citations[identifier]
        if node.get("derived"):
            inputs = [value(child) for child in node["inputs"]]
            reconstructed[identifier] = inputs[0] - sum(inputs[1:])
            return reconstructed[identifier]
        return node["value"]
    streamed = json.loads(frame("evidence", finished).split("data: ", 1)[1])
    public = [json.loads(Citation.model_validate(citation).model_dump_json()) for citation in finished["citations"]]

    assert (value("F1"), root["evidence_span"]["kind"], root["period_end"],
            {node["value"] for node in citations.values() if not node.get("derived")},
            set(reconstructed.values()), len(streamed["citations"]), len(public),
            all(isinstance(node["value"], (int, float)) and isinstance(node["evidence_span"]["value"], (int, float))
                for node in streamed["citations"])) == (
                63, "derived_fact", "2025-12-31", {10, 35, 77, 140}, {25, 42, 63}, 7, 7, True)


def test_an_analysis_ratio_also_closes_the_uncited_q4_input_chain():
    root = public_q4()
    annual = graph._public_fact({**ytd_rows()[-1], "metric": "revenue", "unit": "USD", "cik": 1}, "TEST", "Test company")
    annual["evidence_id"] = "F2"
    state = answer_state(root, "analysis")
    state["answer"] = "Q4 accounted for 45% of annual revenue [D1]."
    state["facts_payload"]["per_company"][0]["results"].append(annual)
    state["facts_payload"]["derived"] = [{"evidence_id": "D1", "company": "Test company", "ticker": "TEST", "cik": 1,
        "key": "revenue_share", "label": "Q4 share of annual revenue", "value": .45, "unit": "ratio",
        "end": "2025-12-31", "period_label": "Q4 2025", "formula": "F1 ÷ F2", "inputs": ["F1", "F2"]}]
    citations = {str(citation["n"]): citation for citation in graph.finish(state)["citations"]}

    assert (citations["D1"]["inputs"], citations["F1"]["derived"],
            {child for citation in citations.values() for child in citation.get("inputs", []) if child not in citations}) == (
                ["F1", "F2"], True, set())


def test_broken_ask_source_graphs_withhold_the_final_answer_and_report():
    root = public_q4()
    root["derivation_sources"][2].pop("derivation_sources")
    state = answer_state(root, "analysis")
    state["report"] = {"headline": "Old numeric report"}
    finished = graph.finish(state)

    assert (finished["verification_failed"], finished["citations"], finished["report"], "No numeric answer" in finished["answer"]) == (
        True, [], None, True)


def test_source_ids_do_not_alias_across_companies_or_conflicting_filed_values():
    root = public_q4()
    first = graph.fact_citations(root, root)
    other_company = graph.fact_citations({**root, "cik": 2}, {**root, "cik": 2})
    changed = deepcopy(root)
    # Conflicting values from an otherwise identical filing source must remain
    # separate evidence nodes, even when the root arithmetic is unchanged.
    changed["derivation_sources"][0]["value"] += 1
    changed["derivation_sources"][1]["value"] += 1
    first_sources = {citation["n"] for citation in first if citation["n"] != "F1"}
    second_sources = {citation["n"] for citation in other_company if citation["n"] != "F1"}
    changed_sources = graph.fact_citations(changed, changed)
    conflicts = [source for source in changed_sources if source.get("accession") == "0000000001-25-000001"]

    assert (first_sources & second_sources, {identifier[:3] for identifier in first_sources},
            {source["value"] for source in conflicts}, len({source["n"] for source in conflicts})) == (
                set(), {"SF-", "SD-"}, {10, 11}, 2)


def test_agent_answers_use_the_same_closed_q4_source_graph():
    from langchain_core.messages import AIMessage
    from fa import agent_graph
    root = public_q4()
    finished = agent_graph.finish({"messages": [AIMessage(content="TEST revenue was $63 in Q4 2025 [F1].")],
        "fact_evidence": [{"company": {"ticker": "TEST", "company": "Test company", "cik": 1}, "result": root}], "blocks": []})
    citations = {str(citation["n"]): citation for citation in finished["citations"]}

    assert (citations["F1"]["evidence_span"]["kind"],
            {child for citation in citations.values() for child in citation.get("inputs", []) if child not in citations}) == (
                "derived_fact", set())
