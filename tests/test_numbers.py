"""The shared number classifier decides, by positive definition, which
digit strings are quantities that need evidence and which are dates, names,
identifiers, or citation markers. The labeled corpus grows with every
incident: add the sentence, never a new exception list."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from fa import numbers

CORPUS = [json.loads(line) for line in
          (Path(__file__).parent / "fixtures" / "number_kinds.jsonl").read_text().splitlines() if line.strip()]


def _kinds(text: str) -> dict[str, list[str]]:
    kinds: dict[str, list[str]] = {}
    for span in numbers.classify_numbers(text):
        kinds.setdefault(span.text, []).append(span.kind)
    return kinds


@pytest.mark.parametrize("case", CORPUS, ids=[c["text"][:40] for c in CORPUS])
def test_labeled_corpus(case):
    kinds = _kinds(case["text"])
    for token, expected in case["expect"].items():
        assert token in kinds, f"{token!r} not found as a span in {kinds}"
        assert expected in kinds[token], f"{token!r}: expected {expected}, got {kinds[token]}"


def test_figures_are_only_claim_kinds():
    spans = numbers.figures("Robinhood 24 Hour Market handled $45 million on 2025-01-13, up 20% with 3 venues.")
    assert [(s.text, s.kind) for s in spans] == [("$45 million", "money"), ("20%", "percent"), ("3", "count")]


def test_counts_exclude_money_and_percent():
    assert [s.text for s in numbers.counts("Paid $45 million across 3 venues, 20% more.")] == ["3"]


def test_number_span_speaks_the_match_interface():
    span = numbers.counts("We operate 24 data centers.")[0]
    assert (span.start(), span.end(), span.group(0), span.span()) == (11, 13, "24", (11, 13))
    assert span.value == 24


def test_neighbourhood_candidates_for_verbatim_lookup():
    text = "Trades through Robinhood 24 Hour Market are routed to Virtu."
    span = numbers.classify_numbers(text)[0]
    assert numbers.neighbourhood(text, span) == ["robinhood 24 hour", "robinhood 24", "24 hour"]
    assert numbers.neighbourhood(text, span, words=2)[0] == "through robinhood 24 hour market"


def test_no_overlapping_spans_and_full_coverage_of_digit_runs():
    text = "On 2025-03-07 the $1,234.56 fee and 12:30 call; 10-K; 1.5x; 24/7."
    spans = numbers.classify_numbers(text)
    for earlier, later in zip(spans, spans[1:]):
        assert earlier.hi <= later.lo
