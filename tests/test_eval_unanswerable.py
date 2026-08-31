"""Unanswerable grading follows each case's explicit expected behavior."""
from eval.run_experiments import _unanswerable_match


def test_abstention_case_requires_an_abstaining_answer():
    result = {
        "route": "narrative",
        "answer": "The filing does not disclose that figure.",
        "citations": [],
    }

    assert _unanswerable_match(result, {"expected": "abstain"})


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
