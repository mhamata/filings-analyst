"""Evaluation metrics (PRD 13.5). Pure functions, no I/O, fully unit-tested.

Retrieval metrics take chunk-id lists; numeric_match grades an answer string
against an exact expected value, tolerant of formatting ("$94.2 billion",
"94,200 million") but strict about magnitude.
"""
from __future__ import annotations

import math
import re

_SCALE = {"trillion": 1e12, "tn": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9,
          "million": 1e6, "mm": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
_NUMBER_RE = re.compile(
    r"\$?\s*(\()?\s*(-?[\d,]+(?:\.\d+)?)\)?\s*"
    r"(trillion|billion|million|thousand|tn|bn|mm|b|m|k)?\b",
    re.IGNORECASE)


def recall_at_k(retrieved_ids: list[int], relevant: set[int], k: int) -> float:
    if not relevant:
        return 0.0
    return 1.0 if any(chunk_id in relevant for chunk_id in retrieved_ids[:k]) else 0.0


def mrr(retrieved_ids: list[int], relevant: set[int]) -> float:
    for rank, chunk_id in enumerate(retrieved_ids, start=1):
        if chunk_id in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved_ids: list[int], relevant: set[int], k: int) -> float:
    dcg = sum(1.0 / math.log2(rank + 1)
              for rank, chunk_id in enumerate(retrieved_ids[:k], start=1)
              if chunk_id in relevant)
    ideal = sum(1.0 / math.log2(rank + 1)
                for rank in range(1, min(len(relevant), k) + 1))
    return dcg / ideal if ideal else 0.0


def numeric_match(answer_text: str, expected: float, unit: str,
                  tolerance: float = 0.005) -> bool:
    """Does any number in the answer equal the expected value within tolerance?

    Handles scale words and comma grouping. Per-share values never carry scale
    words, so candidates over 1,000 are skipped for USD/shares: "$94 billion"
    must not match an EPS of 94 cents worth of dollars.
    """
    for match in _NUMBER_RE.finditer(answer_text):
        try:
            value = float(match.group(2).replace(",", ""))
        except ValueError:
            continue
        if match.group(1):  # accounting-style parentheses mean negative
            value = -value
        scale_word = (match.group(3) or "").lower()
        value *= _SCALE.get(scale_word, 1.0)
        if unit == "USD/shares" and abs(value) > 1000:
            continue
        allowed = tolerance * abs(expected) + (0.005 if unit == "USD/shares" else 0.0)
        if abs(value - expected) <= allowed:
            return True
    return False


def _same_cik(actual: object, expected: object) -> bool:
    try:
        return int(str(actual)) == int(str(expected))
    except (TypeError, ValueError):
        return False


def numeric_evidence_details(result: dict, golden: dict) -> dict[str, bool]:
    """Grade a numeric answer and the identity of the fact supporting it.

    A correct magnitude is not sufficient: at least one returned citation must
    bind that value to the expected metric, unit, issuer, accession, and period.
    CIK is also enforced when the independently checked golden row supplies it.
    """
    answer_value = numeric_match(
        result.get("answer", ""), golden["expected_value"], golden["unit"])
    identity_match = False
    citation_value = False
    expected_tickers = {
        str(ticker).upper() for ticker in golden.get("tickers", [])
    }
    expected_accession = golden.get("expected_accession")
    # CIK is enforced only when the golden row states it. An accession's
    # prefix is the CIK of whoever transmitted the filing, which for Meta and
    # Tesla is a filing agent, not the issuer; deriving the issuer from it
    # made every one of their correct citations fail identity.
    expected_cik = golden.get("expected_cik")

    for citation in result.get("citations", []):
        ticker_ok = (not expected_tickers or
                     str(citation.get("ticker", "")).upper() in expected_tickers)
        cik_ok = (expected_cik is None or
                  _same_cik(citation.get("cik"), expected_cik))
        accession_ok = (
            expected_accession is None or
            citation.get("accession") == expected_accession)
        period_ok = (
            "period_end" not in golden or
            str(citation.get("period_end")) == str(golden["period_end"]))
        metric_ok = (
            "metric" not in golden or citation.get("metric") == golden["metric"])
        unit_ok = citation.get("unit") == golden["unit"]
        this_identity = all((ticker_ok, cik_ok, accession_ok, period_ok,
                             metric_ok, unit_ok))
        if not this_identity:
            continue
        identity_match = True
        try:
            raw_value = float(citation["value"])
        except (KeyError, TypeError, ValueError):
            continue
        citation_value = numeric_match(
            str(raw_value), golden["expected_value"], golden["unit"])
        if citation_value:
            break

    return {
        "answer_value": answer_value,
        "citation_identity": identity_match,
        "citation_value": citation_value,
        "passed": answer_value and identity_match and citation_value,
    }


def numeric_evidence_match(result: dict, golden: dict) -> bool:
    """Return whether value and exact source-bound citation both match."""
    return numeric_evidence_details(result, golden)["passed"]
