"""The verifier binds values, units, subjects, and periods, not vocabulary."""
from __future__ import annotations

from fa import graph

APPLE_BLOCK = {
    "n": 2, "accession": "0000320193-25-000073", "cik": 320193,
    "ticker": "AAPL", "company": "Apple Inc.", "form": "10-Q",
    "period_end": "2025-06-28", "fiscal_year_end_month": 9,
    "header": "Apple Inc. | 10-Q (period ended 2025-06-28) | Item 2: MD&A",
    "text": (
        "Total net sales increased 10% or $8.6 billion to $94.0 billion during "
        "the third quarter of 2025 compared to the same quarter in 2024. "
        "Services net sales were $27.4 billion, a new record. "
        "iPhone net sales were $44.6 billion. "
        "Mac net sales were $8.0 billion."
    ),
}


def _narrative(draft: str, blocks=None, question="What happened to Apple's sales?"):
    return graph._verify_narrative({
        "draft": draft, "blocks": blocks or [APPLE_BLOCK], "retries": 1,
        "standalone_question": question, "analysis": {},
    })


# ---------------------------------------------------- comparative sentences --

def test_a_figure_from_a_comparative_filing_sentence_is_supported():
    result = _narrative("Apple's net sales reached $94.0 billion in the third quarter of 2025. [2]")

    assert result["verification_failed"] is False
    assert "$94.0 billion" in result["answer"]


def test_percent_and_dollars_may_share_one_answer_sentence():
    result = _narrative("Net sales rose 10% to $94.0 billion in the third quarter of 2025. [2]")

    assert result["verification_failed"] is False
    assert "10%" in result["answer"] and "$94.0 billion" in result["answer"]


def test_paraphrase_verbs_do_not_fail_a_correct_figure():
    result = _narrative("Services net sales climbed to a record $27.4 billion. [2]")

    assert result["verification_failed"] is False
    assert "$27.4 billion" in result["answer"]


# ------------------------------------------------------- real conflicts --

def test_a_segment_figure_presented_as_the_total_is_still_rejected():
    result = _narrative("Apple's net sales were $27.4 billion in the quarter. [2]")

    assert "$27.4 billion" not in result["answer"]


def test_a_figure_moved_to_a_different_product_is_still_rejected():
    result = _narrative("iPhone net sales were $8.0 billion. [2]")

    assert "$8.0 billion" not in result["answer"]


def test_an_equal_value_with_the_wrong_year_is_still_rejected():
    result = _narrative("Apple's net sales were $94.0 billion in the third quarter of 2024. [2]")

    assert "$94.0 billion" not in result["answer"]


def test_a_year_ago_comparative_cannot_pose_as_the_current_quarter():
    block = dict(APPLE_BLOCK, text=(
        "Net sales were $94.0 billion for the third quarter of 2025 compared "
        "to $85.8 billion in the same quarter a year ago."))

    current = _narrative("Apple's net sales were $85.8 billion in the third quarter of 2025. [2]", [block])
    relative = _narrative("Net sales were $94.0 billion, up from $85.8 billion a year earlier. [2]", [block])

    assert "$85.8 billion" not in current["answer"]
    assert relative["verification_failed"] is False
    assert "$85.8 billion" in relative["answer"]


# ------------------------------------------------------------- losses --

def test_a_loss_written_in_words_matches_a_negative_fact():
    fact = {"company": "Ford Motor Co", "ticker": "F", "cik": 37996,
            "accession": "0000037996-25-000020", "form": "10-Q",
            "end": "2025-06-30", "metric": "net_income", "value": -1_200_000_000,
            "unit": "USD", "frame": "CY2025Q2"}

    problems = graph.fact_answer_discrepancies(
        "Ford reported a net loss of $1.2 billion for the quarter ended June 30, 2025. [F1]",
        {"F1": fact}, analysis={})

    assert problems == []


def test_a_loss_reported_as_income_still_fails():
    fact = {"company": "Ford Motor Co", "ticker": "F", "cik": 37996,
            "accession": "0000037996-25-000020", "form": "10-Q",
            "end": "2025-06-30", "metric": "net_income", "value": -1_200_000_000,
            "unit": "USD", "frame": "CY2025Q2"}

    problems = graph.fact_answer_discrepancies(
        "Ford's net income was $1.2 billion for the quarter ended June 30, 2025. [F1]",
        {"F1": fact}, analysis={})

    assert any("does not match [F1]" in problem for problem in problems)


def test_total_net_sales_is_an_acceptable_way_to_name_revenue():
    fact = {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193,
            "accession": "0000320193-25-000073", "form": "10-Q",
            "end": "2025-06-28", "metric": "revenue", "value": 94_036_000_000,
            "unit": "USD", "frame": "CY2025Q2", "fiscal_year_end_month": 9}

    problems = graph.fact_answer_discrepancies(
        "Apple's total net sales for the quarter ended June 28, 2025 were $94.0 billion. [F1]",
        {"F1": fact}, analysis={})

    assert problems == []


def test_fiscal_quarter_labels_name_the_period_on_the_filers_calendar():
    fact = {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193,
            "accession": "0000320193-25-000073", "form": "10-Q",
            "end": "2025-06-28", "metric": "revenue", "value": 94_036_000_000,
            "unit": "USD", "frame": "CY2025Q2", "fiscal_year_end_month": 9}

    problems = graph.fact_answer_discrepancies(
        "Apple's revenue in Q3 2025 was $94.0 billion. [F1]", {"F1": fact}, analysis={})

    assert problems == []


# ------------------------------------------------------- repair retries --

def test_retry_feedback_carries_the_draft_and_an_instruction():
    fact = {"company": "Apple Inc.", "ticker": "AAPL", "cik": 320193,
            "accession": "0000320193-25-000073", "form": "10-Q",
            "end": "2025-06-28", "metric": "revenue", "value": 94_036_000_000,
            "unit": "USD", "frame": "CY2025Q2"}
    draft = "Apple's revenue for the quarter ended June 28, 2025 was $90.0 billion. [F1]"

    result = graph.verify({
        "draft": draft, "retries": 0, "analysis": {}, "blocks": [],
        "facts_payload": {"per_company": [{
            "company": "Apple Inc.", "ticker": "AAPL", "cik": 320193,
            "results": [dict(fact, evidence_id="F1")]}]},
    })

    assert result["retries"] == 1
    assert result["failure_count"] == 1
    assert "does not match [F1]" in result["feedback"]
    assert "PREVIOUS DRAFT" in result["feedback"]
    assert draft in result["feedback"]
    assert "exact value" in result["feedback"]


def test_a_second_retry_happens_only_when_the_first_made_progress():
    assert graph._should_retry({"retries": 0}, 5) is True
    assert graph._should_retry({"retries": 1, "failure_count": 5}, 2) is True
    assert graph._should_retry({"retries": 1, "failure_count": 2}, 2) is False
    assert graph._should_retry({"retries": 1}, 1) is False
    assert graph._should_retry({"retries": 2, "failure_count": 9}, 1) is False


def test_salvage_reports_how_many_sentences_it_removed():
    result = _narrative(
        "Services net sales were $27.4 billion. [2] "
        "Wearables revenue was $9.9 billion. [2]")

    assert result["verification_failed"] is False
    assert result["omitted_sentences"] == 1
    assert "$9.9 billion" not in result["answer"]


# --------------------------------------------------- analyzer fiscal scope --

class _QuarterModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=["AAPL"], route="numeric", metric="revenue",
            metrics=["revenue"], period_type="quarter")


def test_a_fiscal_filers_quarter_label_is_read_on_its_own_calendar(monkeypatch):
    monkeypatch.setattr(graph, "_ingested_companies",
                        lambda: {"AAPL": (320193, "Apple Inc.")})
    monkeypatch.setattr(graph, "_fiscal_year_end_months", lambda: {"AAPL": 9})
    monkeypatch.setattr(graph, "_model", lambda fast=False: _QuarterModel())
    identities = {"2025-06-28": {"fiscal_year": 2025, "fiscal_quarter": 3, "period_kind": "quarter"}}
    monkeypatch.setattr(graph, "_company_fiscal_identities", lambda companies: {"AAPL": identities})

    analysis = graph.analyze({
        "standalone_question": "What was Apple's revenue in Q3 2025?",
        "context_ticker": "AAPL"})["analysis"]

    assert analysis["fiscal_quarter"] == {
        "year": 2025, "quarter": 3, "fiscal_year_end_month": 9, "fiscal_identities": identities}
    assert analysis["calendar_frame"] is None


def test_the_word_calendar_keeps_the_sec_frame(monkeypatch):
    monkeypatch.setattr(graph, "_ingested_companies",
                        lambda: {"AAPL": (320193, "Apple Inc.")})
    monkeypatch.setattr(graph, "_fiscal_year_end_months", lambda: {"AAPL": 9})
    monkeypatch.setattr(graph, "_model", lambda fast=False: _QuarterModel())
    monkeypatch.setattr(graph, "_company_fiscal_identities", lambda companies: {"AAPL": {}})

    analysis = graph.analyze({
        "standalone_question": "What was Apple's revenue in calendar Q3 2025?",
        "context_ticker": "AAPL"})["analysis"]

    assert analysis["calendar_frame"] == "CY2025Q3"
    assert analysis["fiscal_quarter"] is None


def test_december_filers_use_verified_issuer_quarters_unless_calendar_is_explicit(monkeypatch):
    monkeypatch.setattr(graph, "_ingested_companies",
                        lambda: {"TSLA": (1318605, "Tesla, Inc.")})
    monkeypatch.setattr(graph, "_fiscal_year_end_months", lambda: {"TSLA": 12})
    identities = {"2025-09-30": {"fiscal_year": 2025, "fiscal_quarter": 3, "period_kind": "quarter"}}
    monkeypatch.setattr(graph, "_company_fiscal_identities", lambda companies: {"TSLA": identities})

    class TeslaModel(_QuarterModel):
        def invoke(self, messages):
            return graph.Analysis(tickers=["TSLA"], route="numeric",
                                  metric="revenue", metrics=["revenue"])

    monkeypatch.setattr(graph, "_model", lambda fast=False: TeslaModel())

    analysis = graph.analyze({
        "standalone_question": "What was Tesla's revenue in Q3 2025?",
        "context_ticker": "TSLA"})["analysis"]

    assert analysis["calendar_frame"] is None
    assert analysis["fiscal_quarter"] == {
        "year": 2025, "quarter": 3, "fiscal_year_end_month": 12, "fiscal_identities": identities}


def test_fact_scoping_uses_the_fiscal_quarter():
    results = [
        {"end": "2025-09-27", "ticker": "AAPL"},
        {"end": "2025-06-28", "ticker": "AAPL"},
        {"end": "2025-03-29", "ticker": "AAPL"},
    ]

    scoped = graph._scope_fact_results(results, {"fiscal_quarter": {
        "year": 2025, "quarter": 3, "fiscal_year_end_month": 9}})

    assert [result["end"] for result in scoped] == ["2025-06-28"]


def test_fiscal_year_scoping_follows_the_filers_year():
    results = [
        {"end": "2025-12-31", "ticker": "MSFT"},
        {"end": "2025-09-30", "ticker": "MSFT"},
        {"end": "2025-06-30", "ticker": "MSFT"},
        {"end": "2025-03-31", "ticker": "MSFT"},
        {"end": "2024-12-31", "ticker": "MSFT"},
        {"end": "2024-09-30", "ticker": "MSFT"},
    ]

    scoped = graph._scope_fact_results(results, {
        "fiscal_year": 2025, "fiscal_year_end_months": {"MSFT": 6},
        "fiscal_year_is_fiscal": True})

    assert [result["end"] for result in scoped] == [
        "2025-06-30", "2025-03-31", "2024-12-31", "2024-09-30"]


def test_a_bare_year_asks_for_the_annual_figure():
    assert graph._default_period_type(
        {"fiscal_year": 2024}, "What was Apple's revenue in 2024?") == "annual"
    assert graph._default_period_type(
        {"fiscal_year": 2024}, "What was Apple's revenue in Q3 2024?") == "quarter"
    assert graph._default_period_type(
        {"fiscal_year": 2024, "latest": True}, "latest quarter revenue") == "quarter"
    assert graph._default_period_type({}, "What was revenue?") == "quarter"
