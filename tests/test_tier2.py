import hashlib
from datetime import date
from decimal import Decimal

import pytest

from fa import tier2
from fa.tier2_budget import Tier2BudgetError, Tier2BudgetExceeded
from tests.ingestion_helpers import fake_generation_budget
from fa.tier2 import (
    ExtractedFact,
    SourceChunk,
    extract_press_release_facts,
    get_tier2_metric,
    locate_exact_quote,
    validate_extracted_fact,
)


def test_extractor_reserves_a_reasoning_sized_output_budget(monkeypatch):
    """The general 1200-token chat cap starves a reasoning model before it can
    emit the structured extraction, and the provider rejects the request."""
    captured = {}

    class _RecordingChat:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def with_structured_output(self, schema, **kwargs):
            captured.update(kwargs)
            return self

    monkeypatch.setattr(tier2, "ChatOpenAI", _RecordingChat)

    tier2._default_extractor("sk-test", "gpt-5.4-mini", max_output_tokens=8_000)

    assert captured["max_tokens"] == 8_000
    assert captured["max_retries"] == 0
    assert captured["max_tokens"] > tier2.settings.model_max_output_tokens


def test_one_malformed_extracted_fact_does_not_fail_the_batch():
    """Production case: one fact carried a bare year (2024) as end_date; the
    batch must keep the well-formed facts and drop only that one."""
    batch = tier2.ExtractionBatch.model_validate({"facts": [
        {
            "metric": "revenue", "period_label": "second quarter of 2026",
            "end_date": "2026-06-30", "value": "20300000000", "unit": "USD",
            "confidence": 0.9, "source_chunk_id": 1,
            "source_quote": "net revenues were $20.30 billion for the quarter",
        },
        {
            "metric": "revenue", "period_label": "fiscal 2024",
            "end_date": 2024, "value": "1000000", "unit": "USD",
            "confidence": 0.9, "source_chunk_id": 1,
            "source_quote": "revenues were $1.0 million for fiscal 2024",
        },
    ]})

    assert len(batch.facts) == 1
    assert batch.facts[0].end_date == date(2026, 6, 30)


def test_a_non_list_facts_payload_becomes_an_empty_batch():
    assert tier2.ExtractionBatch.model_validate({"facts": "none"}).facts == []


def test_extractor_uses_function_calling_not_strict_schema_decoding(monkeypatch):
    """Strict json_schema decoding never terminates for this schema on the
    fast model; function calling returns the same validated shape."""
    captured = {}

    class _RecordingChat:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def with_structured_output(self, schema, **kwargs):
            captured.update(kwargs)
            return self

    monkeypatch.setattr(tier2, "ChatOpenAI", _RecordingChat)

    tier2._default_extractor("sk-test", "gpt-5.4-mini", max_output_tokens=8_000)

    assert captured["method"] == "function_calling"


def test_real_sdk_binding_matches_the_reserved_schema_and_disables_retries():
    # Construct the client and inspect its payload locally; never invoke it.
    from langchain_core.utils.function_calling import convert_to_openai_tool

    binding = tier2._default_extractor("test-no-provider", "gpt-5.4-mini", max_output_tokens=8_000).first
    assert binding.kwargs["tools"] == [convert_to_openai_tool(tier2.ExtractionBatch)]
    assert (binding.bound.max_retries, binding.bound.max_tokens, binding.kwargs["parallel_tool_calls"]) == (0, 8_000, False)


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


class EmptyConnection:
    def execute(self, query, params=None):
        return self

    def fetchall(self):
        return []


class Tier2RowsConnection:
    def __init__(self, rows):
        self.rows = rows
        self.page = []

    def execute(self, query, params=None):
        limit, offset = params[-2:]
        self.page = self.rows[offset:offset + limit]
        return self

    def fetchall(self):
        return self.page


def test_extract_press_release_facts_requires_an_operator_key():
    with pytest.raises(ValueError, match="requires an operator or BYOK API key"):
        extract_press_release_facts(object(), "0001", api_key="")


def test_extract_press_release_facts_skips_the_model_for_an_empty_corpus():
    result = extract_press_release_facts(
        EmptyConnection(),
        "0001",
        api_key="test-key",
        extractor_factory=lambda *_args: pytest.fail("model must not be initialized"),
    )

    assert result == {
        "accession": "0001",
        "extracted": 0,
        "stored": 0,
        "rejected": 0,
    }


def test_nonempty_extraction_requires_a_separate_allowance_before_model_construction(monkeypatch):
    monkeypatch.setattr(tier2, "_load_press_release_chunks", lambda *_args: [SourceChunk(1, "Revenue.", 1, "sec-source")])
    with pytest.raises(Tier2BudgetError, match="separate generation budget"):
        extract_press_release_facts(object(), "0001", api_key="test-key",
                                   extractor_factory=lambda *_args, **_kwargs: pytest.fail("model construction forbidden"))


def test_configured_extraction_reserves_before_dispatch_and_passes_the_output_cap(monkeypatch):
    budget = fake_generation_budget(max_output_tokens=7_000)
    observed = []
    monkeypatch.setattr(tier2, "_load_press_release_chunks", lambda *_args: [SourceChunk(1, "Revenue.", 1, "sec-source")])

    class Extractor:
        def invoke(self, messages):
            observed.append((budget.summary()["calls"], budget.reserved_output_tokens, messages[1]["content"]))
            return tier2.ExtractionBatch(facts=[])

    def factory(_key, model, *, max_output_tokens):
        assert (model, max_output_tokens) == ("gpt-5.4-mini", 7_000)
        return Extractor()

    result = extract_press_release_facts(object(), "0001", api_key="test-key", model="gpt-5.4-mini",
                                        generation_budget=budget, extractor_factory=factory)
    assert (result["stored"], observed) == (0, [(1, 7_000, "<chunk id=1>\nRevenue.\n</chunk>")])


def test_a_failed_extraction_does_not_refund_its_generation_allowance(monkeypatch):
    budget = fake_generation_budget(max_calls=1)
    calls = []
    monkeypatch.setattr(tier2, "_load_press_release_chunks", lambda *_args: [SourceChunk(1, "Revenue.", 1, "sec-source")])

    class Extractor:
        def invoke(self, _messages):
            calls.append(True)
            raise TimeoutError("simulated provider failure")

    arguments = dict(api_key="test-key", model="gpt-5.4-mini", generation_budget=budget,
                     extractor_factory=lambda *_args, **_kwargs: Extractor())
    with pytest.raises(TimeoutError):
        extract_press_release_facts(object(), "0001", **arguments)
    with pytest.raises(Tier2BudgetExceeded, match="call limit"):
        extract_press_release_facts(object(), "0001", **arguments)
    assert (calls, budget.reserved_output_tokens) == ([True], 8_000)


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
        source_quote="For the quarter ended June 30, 2026, revenue was $12.4 billion",
    )
    chunks = {
        8: SourceChunk(8, "Revenue was $10.0 billion.", 123, "https://sec.example")
    }

    assert validate_extracted_fact(extracted, chunks) is None


def test_extracted_fact_keeps_an_exact_hashable_evidence_span():
    content = (
        "For the quarter ended June 30, 2026, revenue was $12.4 billion, up 8%."
    )
    quote = "For the quarter ended June 30, 2026, revenue was $12.4 billion"
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000000"),
        unit="USD",
        confidence=0.97,
        source_chunk_id=8,
        source_quote=quote,
    )

    result = validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, content, 123, "https://sec.example")},
    )

    assert result is not None
    assert content[result.source_start:result.source_end] == quote


def test_extracted_fact_rejects_a_model_value_that_disagrees_with_its_quote():
    quote = "For the quarter ended June 30, 2026, revenue was $12.4 billion"
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("999000000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    result = validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    )

    assert result is None


def test_extracted_fact_rejects_a_period_not_bound_to_the_source_quote():
    quote = "For the quarter ended June 30, 2026, revenue was $12.4 billion"
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended September 30, 2026",
        end_date=date(2026, 9, 30),
        value=Decimal("12400000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_two_values_in_the_same_clause_stay_rejected():
    """A comparative carries both figures in one clause; neither may bind."""
    quote = (
        "Revenue was $12.4 billion compared with $10.1 billion "
        "for the quarter ended June 30, 2026"
    )
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_clause_bound_value_beside_a_conjoined_second_metric_validates():
    """Calibrated boundary: the old whole-quote two-value rule rejected every
    real conjunction sentence. The value bound to metric and period inside
    its own clause validates; the conjoined figure whose clause lacks the
    period stays rejected."""
    quote = (
        "For the quarter ended June 30, 2026, revenue was $12.4 billion "
        "and net income was $2.1 billion"
    )
    chunks = {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")}
    revenue = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )
    conjoined_income = ExtractedFact(
        metric="net_income",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("2100000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    accepted = validate_extracted_fact(revenue, chunks)
    assert accepted is not None
    assert accepted.fact.end_date == date(2026, 6, 30)
    assert validate_extracted_fact(conjoined_income, chunks) is None


def test_conjoined_metrics_validate_only_the_clause_holding_the_period():
    """Real GS sentence: the trailing period binds the second conjunct."""
    quote = (
        "Net revenues were $39.64 billion and net earnings were "
        "$10.17 billion for the first nine months of 2024"
    )
    chunks = {5: SourceChunk(5, quote, 886982, "https://www.sec.gov/filing")}
    income = ExtractedFact(
        metric="net_income",
        period_label="first nine months of 2024",
        end_date=None,
        value=Decimal("10170000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=5,
        source_quote=quote,
    )
    revenue = ExtractedFact(
        metric="revenue",
        period_label="first nine months of 2024",
        end_date=None,
        value=Decimal("39640000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=5,
        source_quote=quote,
    )

    assert validate_extracted_fact(income, chunks) is not None
    assert validate_extracted_fact(revenue, chunks) is None


def test_bank_diluted_eps_prose_with_appositive_validates():
    quote = ("Diluted earnings per common share (EPS) was $22.87 for the "
             "year ended December 31, 2023")
    extracted = ExtractedFact(
        metric="eps_diluted",
        period_label="year ended December 31, 2023",
        end_date=date(2023, 12, 31),
        value=Decimal("22.87"),
        unit="USD/shares",
        confidence=0.95,
        source_chunk_id=3,
        source_quote=quote,
    )

    result = validate_extracted_fact(
        extracted, {3: SourceChunk(3, quote, 886982, "https://www.sec.gov/f")})
    assert result is not None
    assert result.fact.end_date == date(2023, 12, 31)


def test_quarter_word_label_validates_with_unstated_end_date_dropped():
    """The quote fully evidences the fact; the inferred December 31 end date
    appears nowhere in it, so the date is dropped rather than trusted."""
    quote = "Net revenues were $11.32 billion for the fourth quarter of 2023"
    extracted = ExtractedFact(
        metric="revenue",
        period_label="fourth quarter of 2023",
        end_date=date(2023, 12, 31),
        value=Decimal("11320000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=4,
        source_quote=quote,
    )

    result = validate_extracted_fact(
        extracted, {4: SourceChunk(4, quote, 886982, "https://www.sec.gov/f")})
    assert result is not None
    assert result.fact.end_date is None


def test_end_date_stated_in_the_quote_is_kept():
    quote = ("net earnings of $2.99 billion for the third quarter ended "
             "September 30, 2024")
    extracted = ExtractedFact(
        metric="net_income",
        period_label="third quarter ended September 30, 2024",
        end_date=date(2024, 9, 30),
        value=Decimal("2990000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=6,
        source_quote=quote,
    )

    result = validate_extracted_fact(
        extracted, {6: SourceChunk(6, quote, 886982, "https://www.sec.gov/f")})
    assert result is not None
    assert result.fact.end_date == date(2024, 9, 30)


def test_plural_revenues_inside_cost_of_revenues_does_not_bind_revenue():
    quote = ("Total cost of revenues was $20.39 billion for the "
             "third quarter of 2025")
    extracted = ExtractedFact(
        metric="revenue",
        period_label="third quarter of 2025",
        end_date=None,
        value=Decimal("20390000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=7,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted, {7: SourceChunk(7, quote, 1318605, "https://www.sec.gov/f")},
    ) is None


def test_growth_commentary_after_the_value_does_not_reject_the_fact():
    """Real GS sentence: the absolute value stands; the trailing percentage
    comparison is commentary, not a competing figure."""
    quote = ("Net revenues were $12.70 billion for the third quarter of 2024, "
             "7% higher than the third quarter of 2023 and essentially "
             "unchanged compared with the second quarter of 2024.")
    extracted = ExtractedFact(
        metric="revenue",
        period_label="third quarter of 2024",
        end_date=date(2024, 9, 30),
        value=Decimal("12700000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=11,
        source_quote=quote,
    )

    result = validate_extracted_fact(
        extracted, {11: SourceChunk(11, quote, 886982, "https://www.sec.gov/f")})
    assert result is not None
    assert result.fact.end_date is None


def test_segment_revenues_never_bind_the_company_revenue_metric():
    """The segment qualifier sits between label and value, so the direct
    connector fails; commentary tolerance must not resurrect it."""
    quote = ("Net revenues in Global Banking & Markets were $8.55 billion "
             "for the third quarter of 2024, 7% higher than the third "
             "quarter of 2023.")
    extracted = ExtractedFact(
        metric="revenue",
        period_label="third quarter of 2024",
        end_date=None,
        value=Decimal("8550000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=12,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted, {12: SourceChunk(12, quote, 886982, "https://www.sec.gov/f")},
    ) is None


def test_a_mid_sentence_line_wrap_is_not_a_clause_boundary():
    """Real GS chunk text: HTML wrapping put a newline between the label and
    its verb; the sentence is still one clause."""
    quote = ("Diluted earnings per common share (EPS)\nwas $8.40 "
             "for the third quarter of 2024")
    extracted = ExtractedFact(
        metric="eps_diluted",
        period_label="third quarter of 2024",
        end_date=date(2024, 9, 30),
        value=Decimal("8.40"),
        unit="USD/shares",
        confidence=0.9,
        source_chunk_id=9,
        source_quote=quote,
    )

    result = validate_extracted_fact(
        extracted, {9: SourceChunk(9, quote, 886982, "https://www.sec.gov/f")})
    assert result is not None
    assert result.fact.end_date is None


def test_a_newline_before_a_new_row_still_separates_clauses():
    quote = ("Net revenues were $11.32 billion for the fourth quarter of 2023\n"
             "Net earnings were $2.01 billion")
    second_row = ExtractedFact(
        metric="net_income",
        period_label="fourth quarter of 2023",
        end_date=None,
        value=Decimal("2010000000"),
        unit="USD",
        confidence=0.9,
        source_chunk_id=9,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        second_row, {9: SourceChunk(9, quote, 886982, "https://www.sec.gov/f")},
    ) is None


def test_locate_exact_quote_tolerates_only_whitespace_differences():
    content = ("Net revenues  were\n$11.32 billion for the fourth "
               "quarter of 2023")
    span = locate_exact_quote(
        content,
        "Net revenues were $11.32 billion for the fourth quarter of 2023")

    assert span is not None
    assert content[span[0]:span[1]].startswith("Net revenues")


def test_locate_exact_quote_rejects_a_spliced_quote():
    content = ("net revenues of $12.70 billion for the third quarter "
               "ended September 30, 2024")

    assert locate_exact_quote(
        content, "net revenues of $12.70 billion ... third quarter") is None


@pytest.mark.parametrize(
    ("quote", "value"),
    [
        (
            "For the quarter ended June 30, 2026, revenue users reached 12.4 million",
            "12400000",
        ),
        (
            "For the quarter ended June 30, 2026, Salesforce services were $12.4 million",
            "12400000",
        ),
        (
            "For the quarter ended June 30, 2026, sales and marketing expense was $100 million",
            "100000000",
        ),
    ],
)
def test_extracted_revenue_rejects_non_monetary_or_unrelated_decoys(
    quote, value
):
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal(value),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_extracted_fact_rejects_the_comparative_period_value():
    quote = (
        "For the quarter ended June 30, 2026, revenue was $100 million "
        "compared with 90 million in the prior-year quarter"
    )
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("90000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_extracted_fact_rejects_a_value_from_a_causal_expense_clause():
    quote = (
        "For the quarter ended June 30, 2026, revenue increased because "
        "marketing expense was $12.4 million"
    )
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_extracted_fact_rejects_a_value_from_a_marketing_investment_clause():
    quote = (
        "For the quarter ended June 30, 2026, revenue increased following "
        "a marketing investment of $12.4 million."
    )
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_extracted_fact_rejects_a_value_from_a_different_period_sentence():
    quote = (
        "For the prior year, revenue was $100 million. "
        "For the quarter ended June 30, 2026, performance improved."
    )
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("100000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


@pytest.mark.parametrize("modifier", [
    "less than operating expense",
    "above the prior year",
])
def test_extracted_fact_rejects_a_comparative_value_as_an_absolute(modifier):
    quote = (
        "For the quarter ended June 30, 2026, revenue was "
        f"$12.4 million {modifier}."
    )
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("12400000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


@pytest.mark.parametrize("separator", [", while ", "; ", ", and "])
def test_extracted_fact_rejects_a_period_from_another_clause(separator):
    quote = (
        "For the prior year, revenue was $100 million"
        f"{separator}performance for the quarter ended June 30, 2026 improved."
    )
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("100000000"),
        unit="USD",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_extracted_fact_rejects_a_unit_that_is_invalid_for_the_metric():
    quote = "For the quarter ended June 30, 2026, revenue was 12.4%."
    extracted = ExtractedFact(
        metric="revenue",
        period_label="quarter ended June 30, 2026",
        end_date=date(2026, 6, 30),
        value=Decimal("0.124"),
        unit="percent",
        confidence=0.99,
        source_chunk_id=8,
        source_quote=quote,
    )

    assert validate_extracted_fact(
        extracted,
        {8: SourceChunk(8, quote, 123, "https://www.sec.gov/filing")},
    ) is None


def test_tier2_metric_surfaces_the_exact_stored_evidence_identity():
    content = (
        "Quarterly results: For the quarter ended June 30, 2026, "
        "revenue was $101 million, up 8%."
    )
    quote = "For the quarter ended June 30, 2026, revenue was $101 million"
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
    assert connection.params == ("AAPL", "revenue", 0.75, 25, 0)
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


def test_tier2_metric_rejects_rows_without_verifiable_source_offsets():
    content = "Revenue was $101 million for the quarter."
    connection = Tier2MetricConnection((
        7, 320193, "Apple Inc.", "0000320193-26-000010",
        "quarter ended June 30, 2026", date(2026, 6, 30),
        Decimal("101000000"), "USD", Decimal("0.98"), 41,
        None, None, None, content,
        "https://www.sec.gov/Archives/edgar/data/320193/release.htm",
        date(2026, 7, 30),
    ))

    assert get_tier2_metric(connection, "AAPL", "revenue") == []


def test_tier2_metric_rejects_a_tampered_source_span():
    content = (
        "For the quarter ended June 30, 2026, revenue was $101 million."
    )
    quote = content
    connection = Tier2MetricConnection((
        7, 320193, "Apple Inc.", "0000320193-26-000010",
        "quarter ended June 30, 2026", date(2026, 6, 30),
        Decimal("101000000"), "USD", Decimal("0.98"), 41,
        0, len(quote), "0" * 64, content,
        "https://www.sec.gov/Archives/edgar/data/320193/release.htm",
        date(2026, 7, 30),
    ))

    assert get_tier2_metric(connection, "AAPL", "revenue") == []


def test_invalid_recent_tier2_rows_cannot_hide_an_older_valid_row():
    quote = "For the quarter ended June 30, 2026, revenue was $101 million"
    valid_hash = hashlib.sha256(quote.encode("utf-8")).hexdigest()

    def row(identifier, source_hash):
        return (
            identifier, 320193, "Apple Inc.", f"accession-{identifier}",
            "quarter ended June 30, 2026", date(2026, 6, 30),
            Decimal("101000000"), "USD", Decimal("0.98"), 41,
            0, len(quote), source_hash, quote,
            "https://www.sec.gov/Archives/release.htm", date(2026, 7, 30),
        )

    connection = Tier2RowsConnection(
        [row(identifier, "0" * 64) for identifier in range(10, 5, -1)]
        + [row(5, valid_hash)]
    )

    result = get_tier2_metric(connection, "AAPL", "revenue", n=1)

    assert [item["tier2_fact_id"] for item in result] == [5]
