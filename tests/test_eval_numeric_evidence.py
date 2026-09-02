"""Numeric grading binds magnitude to issuer, filing, period, and metric."""
from __future__ import annotations

from copy import deepcopy

from eval.metrics import numeric_evidence_details, numeric_evidence_match


GOLDEN = {
    "expected_value": 94_036_000_000,
    "unit": "USD",
    "tickers": ["AAPL"],
    "expected_cik": "0000320193",
    "expected_accession": "0000320193-26-000020",
    "period_end": "2025-06-28",
    "metric": "revenue",
}
RESULT = {
    "answer": "Apple reported revenue of $94.036 billion [F1].",
    "citations": [{
        "evidence_id": "F1",
        "ticker": "AAPL",
        "cik": 320193,
        "accession": "0000320193-26-000020",
        "period_end": "2025-06-28",
        "metric": "revenue",
        "value": 94_036_000_000,
        "unit": "USD",
    }],
}


def test_numeric_grade_passes_only_with_value_and_exact_source_identity():
    assert numeric_evidence_match(RESULT, GOLDEN)


def test_numeric_grade_rejects_the_right_value_cited_to_the_wrong_company():
    result = deepcopy(RESULT)
    result["citations"][0]["ticker"] = "MSFT"
    result["citations"][0]["cik"] = 789019

    details = numeric_evidence_details(result, GOLDEN)

    assert details["answer_value"]
    assert not details["citation_identity"]
    assert not details["passed"]


def test_numeric_grade_does_not_infer_the_issuer_from_the_accession_prefix():
    """Meta and Tesla file through an agent whose CIK leads the accession
    number, so the prefix is not the issuer. Identity is judged on ticker,
    accession, period, metric, and unit; CIK only when the row states it."""
    golden = deepcopy(GOLDEN)
    del golden["expected_cik"]
    golden["expected_accession"] = "0001628280-26-049270"
    result = deepcopy(RESULT)
    result["citations"][0]["accession"] = "0001628280-26-049270"
    result["citations"][0]["cik"] = 1318605

    details = numeric_evidence_details(result, golden)

    assert details["citation_identity"] is True


def test_numeric_grade_rejects_the_right_value_from_the_wrong_period():
    result = deepcopy(RESULT)
    result["citations"][0]["period_end"] = "2025-03-29"

    assert not numeric_evidence_match(result, GOLDEN)


def test_numeric_grade_rejects_identity_without_a_matching_citation_value():
    result = deepcopy(RESULT)
    result["citations"][0]["value"] = 95_000_000_000

    details = numeric_evidence_details(result, GOLDEN)

    assert details["citation_identity"]
    assert not details["citation_value"]
    assert not details["passed"]
