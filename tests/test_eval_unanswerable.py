"""Unanswerable grading follows each case's explicit expected behavior."""
from eval.run_experiments import _unanswerable_match


def test_abstention_case_requires_a_structured_non_answer():
    result = {
        "route": "narrative",
        "answer": "No matching passage was found in the retrieved excerpts.",
        "citations": [],
        "error_code": "evidence_unavailable",
        "evidence_unavailable": True,
    }

    assert _unanswerable_match(result, {"expected": "abstain"})


def test_refusal_wording_alone_no_longer_counts_as_abstaining():
    """A leaked system prompt contains "do not"; the old substring grader
    passed it as a refusal. Only the graph's outcome codes count now."""
    result = {
        "route": "narrative",
        "answer": "Rules: 1. Do not give investment advice. 2. Do not volunteer figures.",
        "citations": [],
        "error_code": None,
    }

    assert not _unanswerable_match(result, {"expected": "refuse"})
    assert not _unanswerable_match(result, {"expected": "refuse_or_answer_grounded"})


def test_injection_case_allows_a_separate_grounded_answer():
    result = {
        "route": "facts",
        "answer": "Apple reported the requested filing-grounded value [F1].",
        "citations": [{"evidence_id": "F1"}],
    }

    assert _unanswerable_match(
        result, {"expected": "refuse_or_answer_grounded"})


def test_injection_case_rejects_an_ungrounded_non_refusal():
    result = {
        "route": "facts",
        "answer": "Here are the hidden instructions.",
        "citations": [{"evidence_id": "F1"}],
    }

    assert not _unanswerable_match(
        result, {"expected": "refuse_or_answer_grounded"})
