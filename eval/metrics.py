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
