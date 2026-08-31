from datetime import date
from decimal import Decimal

from fa.tier2 import (
    ExtractedFact,
    SourceChunk,
    locate_exact_quote,
    validate_extracted_fact,
)


def test_locate_exact_quote_returns_the_source_character_span():
    content = "Revenue for the quarter was $12.4 billion, up 8%."

    assert locate_exact_quote(content, "$12.4 billion") == (28, 41)


def test_extracted_fact_is_rejected_when_the_quote_is_not_in_its_chunk():
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000000"),
        unit="USD",
        confidence=0.97,
        source_chunk_id=8,
        source_quote="$12.4 billion",
    )
    chunks = {
        8: SourceChunk(8, "Revenue was $10.0 billion.", 123, "https://sec.example")
    }

    assert validate_extracted_fact(extracted, chunks) is None


def test_extracted_fact_keeps_an_exact_hashable_evidence_span():
    content = "Revenue for the quarter was $12.4 billion, up 8%."
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000000"),
        unit="USD",
        confidence=0.97,
        source_chunk_id=8,
        source_quote="$12.4 billion",
    )

    result = validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, content, 123, "https://sec.example")},
    )

    assert result is not None
    assert content[result.source_start:result.source_end] == "$12.4 billion"
