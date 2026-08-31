import hashlib
from datetime import date
from decimal import Decimal

from fa.tier2 import (
    ExtractedFact,
    SourceChunk,
    get_tier2_metric,
    locate_exact_quote,
    validate_extracted_fact,
)


class Tier2MetricConnection:
    def __init__(self, row):
        self.row = row
        self.query = ""
        self.params = None

    def execute(self, query, params=None):
        self.query = query
        self.params = params
        return self

    def fetchall(self):
        return [self.row]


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


def test_tier2_metric_surfaces_the_exact_stored_evidence_identity():
    content = "Quarterly results: Revenue was $101 million, up 8%."
    quote = "Revenue was $101 million"
    source_start = content.index(quote)
    source_end = source_start + len(quote)
    source_text_hash = hashlib.sha256(quote.encode("utf-8")).hexdigest()
    connection = Tier2MetricConnection((
        7, 320193, "Apple Inc.", "0000320193-26-000010",
        "quarter ended June 30, 2026", date(2026, 6, 30),
        Decimal("101000000"), "USD", Decimal("0.98"), 41,
        source_start, source_end, source_text_hash, content,
        "https://www.sec.gov/Archives/edgar/data/320193/release.htm",
        date(2026, 7, 30),
    ))

    result = get_tier2_metric(connection, "aapl", "revenue")[0]

    assert "pr.source_text_hash" in connection.query
    assert connection.params == ("AAPL", "revenue", 0.75, 1)
    assert {
        "source_chunk_id": result["source_chunk_id"],
        "source_start": result["source_start"],
        "source_end": result["source_end"],
        "source_text_hash": result["source_text_hash"],
        "source_quote": result["source_quote"],
    } == {
        "source_chunk_id": 41,
        "source_start": source_start,
        "source_end": source_end,
        "source_text_hash": source_text_hash,
        "source_quote": quote,
    }
    assert hashlib.sha256(result["source_quote"].encode("utf-8")).hexdigest() == (
        result["source_text_hash"]
    )


def test_tier2_metric_keeps_missing_offsets_null_for_evidence_text_fallback():
    content = "Revenue was $101 million for the quarter."
    connection = Tier2MetricConnection((
        7, 320193, "Apple Inc.", "0000320193-26-000010",
        "quarter ended June 30, 2026", date(2026, 6, 30),
        Decimal("101000000"), "USD", Decimal("0.98"), 41,
        None, None, None, content,
        "https://www.sec.gov/Archives/edgar/data/320193/release.htm",
        date(2026, 7, 30),
    ))

    result = get_tier2_metric(connection, "AAPL", "revenue")[0]

    assert result["source_start"] is None
    assert result["source_end"] is None
    assert result["source_text_hash"] is None
    assert result["source_quote"] == content
