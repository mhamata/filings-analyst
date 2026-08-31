from datetime import date
from types import SimpleNamespace

import pytest

from fa import graph


def _evidence(evidence_id: str, ticker: str, cik: int, value: int,
              accession: str) -> dict:
    return {
        "evidence_id": evidence_id,
        "metric": "revenue",
        "concept": "Revenues",
        "taxonomy": "us-gaap",
        "value": value,
        "unit": "USD",
        "start": "2026-01-01",
        "end": "2026-03-31",
        "filed": "2026-04-20",
        "frame": "CY2026Q1",
        "form": "10-Q",
        "accession": accession,
        "primary_doc": f"{ticker.lower()}-20260331.htm",
        "cik": cik,
        "ticker": ticker,
        "company": ticker,
        "derived": False,
        "tier": 1,
    }


def _payload() -> dict:
    apple = _evidence("F1", "AAPL", 320193, 100_000_000, "0000320193-26-000001")
    microsoft = _evidence("F2", "MSFT", 789019, 200_000_000, "0000789019-26-000002")
    return {
        "metric": "revenue",
        "period": "quarter",
        "frame": "CY2026Q1",
        "per_company": [
            {"company": "AAPL", "ticker": "AAPL", "cik": 320193,
             "results": [apple]},
            {"company": "MSFT", "ticker": "MSFT", "cik": 789019,
             "results": [microsoft]},
        ],
    }


def _tesla_revenue_payload() -> dict:
    tesla = {
        **_evidence(
            "F1", "TSLA", 1318605, 28_236_000_000,
            "0001628280-26-049270",
        ),
        "company": "Tesla, Inc.",
        "start": "2026-04-01",
        "end": "2026-06-30",
        "filed": "2026-07-23",
        "frame": "CY2026Q2",
        "primary_doc": "tsla-20260630.htm",
    }
    return {
        "metric": "revenue",
        "period": "quarter",
        "frame": "CY2026Q2",
        "per_company": [{
            "company": "Tesla, Inc.",
            "ticker": "TSLA",
            "cik": 1318605,
            "results": [tesla],
        }],
    }


def test_verifier_rejects_a_value_bound_to_the_wrong_company_fact():
    state = {
        "draft": "AAPL revenue was $200 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "does not match [F1]" in result["feedback"]


def test_verifier_fails_closed_after_one_correction_attempt():
    state = {
        "draft": "AAPL revenue was $200 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 1,
    }

    result = graph.verify(state)

    assert result["verification_failed"] is True


def test_verifier_accepts_company_period_value_and_exact_fact_marker():
    state = {
        "draft": "AAPL revenue was $100 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == state["draft"]


@pytest.mark.parametrize("draft", [
    (
        "TSLA’s revenue in the last quarter was $28.2 billion "
        "($28,236,000,000) for Tesla, Inc.’s quarter ended June 30, 2026, "
        "as reported in its 10-Q filed July 23, 2026 "
        "(SEC frame CY2026Q2). [F1]"
    ),
    (
        "TSLA’s revenue for Tesla, Inc. for the quarter ended 2026-06-30 "
        "was $28.2 billion ($28,236,000,000) [F1]."
    ),
])
def test_verifier_accepts_production_shaped_tsla_revenue_drafts(draft):
    state = {
        "draft": draft,
        "facts_payload": _tesla_revenue_payload(),
        "blocks": [],
        "retries": 0,
        "analysis": {"latest": True},
    }

    result = graph.verify(state)

    assert result["answer"] == draft


def test_verifier_rejects_mixed_values_in_one_fact_bound_clause():
    state = {
        "draft": (
            "TSLA’s revenue for Tesla, Inc. for the quarter ended 2026-06-30 "
            "was $28.2 billion ($29,236,000,000) [F1]."
        ),
        "facts_payload": _tesla_revenue_payload(),
        "blocks": [],
        "retries": 0,
        "analysis": {"latest": True},
    }

    result = graph.verify(state)

    assert "$29,236,000,000) does not match [F1]" in result["feedback"]


def test_verifier_rejects_an_unrelated_company_between_metric_and_value():
    state = {
        "draft": (
            "TSLA’s revenue for Ford Motor Co. for the quarter ended 2026-06-30 "
            "was $28.2 billion ($28,236,000,000) [F1]."
        ),
        "facts_payload": _tesla_revenue_payload(),
        "blocks": [],
        "retries": 0,
        "analysis": {"latest": True},
    }

    result = graph.verify(state)

    assert "[F1] does not name revenue" in result["feedback"]


def test_verifier_rejects_a_numeric_answer_without_an_exact_fact_marker():
    state = {
        "draft": "AAPL revenue was $100 million in Q1 2026.",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "did not cite an exact fact marker" in result["feedback"]


def test_verifier_rejects_a_fact_from_the_wrong_requested_period():
    state = {
        "draft": "AAPL revenue was $100 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
        "analysis": {"period_end": "2026-06-30"},
    }

    result = graph.verify(state)

    assert "does not match the requested period" in result["feedback"]


def test_verifier_rejects_a_value_labeled_as_the_wrong_metric():
    state = {
        "draft": "AAPL net income was $100 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "does not name revenue" in result["feedback"]


def test_verifier_does_not_match_a_one_letter_ticker_inside_another_word():
    ford = {
        **_evidence("F1", "F", 37996, 100_000_000, "ford-accession"),
        "company": "Ford Motor Company",
    }
    state = {
        "draft": "GM revenue for Q1 2026 was $100 million [F1].",
        "facts_payload": {"per_company": [{
            "company": "Ford Motor Company", "ticker": "F", "cik": 37996,
            "results": [ford],
        }]},
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "does not name F" in result["feedback"]


def test_verifier_does_not_match_it_or_sales_inside_unrelated_words():
    gartner = {
        **_evidence("F1", "IT", 749251, 100_000_000, "gartner-accession"),
        "company": "Gartner, Inc.",
    }
    state = {
        "draft": "Apple digital Salesforce expense was $100 million in Q1 2026 [F1].",
        "facts_payload": {"per_company": [{
            "company": "Gartner, Inc.", "ticker": "IT", "cik": 749251,
            "results": [gartner],
        }]},
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "does not name IT" in result["feedback"]
    assert "does not name revenue" in result["feedback"]


def test_verifier_requires_a_cashtag_or_company_name_for_a_short_ticker():
    gartner = {
        **_evidence("F1", "IT", 749251, 100_000_000, "gartner-accession"),
        "company": "Gartner Inc.",
    }
    evidence = {"F1": gartner}

    ambiguous = graph.fact_answer_discrepancies(
        "Apple's IT revenue for Q1 2026 was $100 million [F1].",
        evidence,
    )
    cashtag = graph.fact_answer_discrepancies(
        "$IT revenue for Q1 2026 was $100 million [F1].",
        evidence,
    )
    company = graph.fact_answer_discrepancies(
        "Gartner revenue for Q1 2026 was $100 million [F1].",
        evidence,
    )

    assert "[F1] does not name IT" in ambiguous
    assert cashtag == []
    assert company == []


@pytest.mark.parametrize(
    ("ticker", "company", "claim"),
    [
        ("HAS", "Hasbro Inc.", "Apple has revenue"),
        ("NOW", "ServiceNow Inc.", "Apple now reports revenue"),
        ("ALL", "The Allstate Corporation", "Microsoft reported all revenue"),
    ],
)
def test_verifier_does_not_treat_three_letter_words_as_tickers(
    ticker, company, claim,
):
    fact = {
        **_evidence("F1", ticker, 42, 100_000_000, "accession"),
        "company": company,
    }

    discrepancies = graph.fact_answer_discrepancies(
        f"{claim} for Q1 2026 was $100 million [F1].",
        {"F1": fact},
    )

    assert f"[F1] does not name {ticker}" in discrepancies


@pytest.mark.parametrize("subject", [
    "deferred revenue liability",
    "revenue tax expense",
])
def test_verifier_rejects_compound_subjects_as_base_revenue(subject):
    fact = {
        **_evidence("F1", "IT", 749251, 100_000_000, "gartner-accession"),
        "company": "Gartner Inc.",
    }

    discrepancies = graph.fact_answer_discrepancies(
        f"Gartner {subject} for Q1 2026 was $100 million [F1].",
        {"F1": fact},
    )

    assert "[F1] does not name revenue" in discrepancies


@pytest.mark.parametrize("trailing_unit", ["per share", "shares"])
def test_verifier_checks_unit_words_after_the_numeric_token(trailing_unit):
    state = {
        "draft": (
            "AAPL revenue was $100 million "
            f"{trailing_unit} in Q1 2026 [F1]."
        ),
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "has the wrong unit for [F1]" in result["feedback"]


@pytest.mark.parametrize("trailing_unit", [
    "basis points", "bps", "percentage points",
])
def test_verifier_rejects_percent_units_attached_to_a_dollar_fact(trailing_unit):
    discrepancies = graph.fact_answer_discrepancies(
        "AAPL revenue was $100 million "
        f"{trailing_unit} in Q1 2026 [F1].",
        {"F1": _payload()["per_company"][0]["results"][0]},
    )

    assert "$100 million has the wrong unit for [F1]" in discrepancies


def test_verifier_rejects_cash_balance_as_operating_cash_flow():
    payload = _payload()
    payload["per_company"][0]["results"][0]["metric"] = "cash"
    state = {
        "draft": "AAPL operating cash flow was $100 million in Q1 2026 [F1].",
        "facts_payload": payload,
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "does not name cash" in result["feedback"]


def test_verifier_rejects_revenue_as_cost_of_sales():
    state = {
        "draft": "AAPL cost of sales was $100 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "does not name revenue" in result["feedback"]


@pytest.mark.parametrize("compound", [
    "sales commissions expense",
    "sales tax expense",
])
def test_verifier_rejects_revenue_aliases_inside_financial_compounds(compound):
    state = {
        "draft": f"AAPL {compound} was $100 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "does not name revenue" in result["feedback"]


def test_verifier_understands_parentheses_as_a_negative_value():
    payload = _payload()
    payload["per_company"][0]["results"][0]["value"] = -100_000_000
    state = {
        "draft": "AAPL revenue was $(100) million in Q1 2026 [F1].",
        "facts_payload": payload,
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == state["draft"]


def test_verifier_keeps_decimal_amounts_in_their_evidence_sentence():
    payload = _payload()
    payload["per_company"][0]["results"][0]["value"] = 100_500_000
    state = {
        "draft": "AAPL revenue was $100.5 million in Q1 2026 [F1].",
        "facts_payload": payload,
        "blocks": [],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == state["draft"]


def test_narrative_verifier_requires_a_source_on_each_factual_sentence():
    state = {
        "draft": "Apple described higher component costs [1]. Margins also changed.",
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "Apple described higher component costs."}],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "every factual sentence must include" in result["feedback"]


def test_narrative_verifier_rejects_a_number_missing_from_its_cited_block():
    state = {
        "draft": "Advertising impressions increased 14% [1].",
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "Advertising impressions increased 12%."}],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "14% is not present" in result["feedback"]


def test_narrative_verifier_accepts_source_bound_sentences_and_numbers():
    state = {
        "draft": "Advertising impressions increased 14% [1].",
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "Advertising impressions increased 14%."}],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == state["draft"]


def test_narrative_verifier_keeps_a_trailing_citation_with_a_company_suffix():
    draft = "Meta Platforms, Inc. expanded capacity. [1]"
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "Meta Platforms, Inc. expanded capacity."}],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == draft


def test_narrative_verifier_still_rejects_a_separate_unsupported_sentence():
    state = {
        "draft": (
            "The filer is Meta Platforms, Inc. [1] Margins also changed."
        ),
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "The filer is Meta Platforms, Inc."}],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "every factual sentence must include" in result["feedback"]


def test_narrative_verifier_cannot_hide_a_claim_behind_abstention_wording():
    state = {
        "draft": (
            "The company reported $999 billion in revenue. "
            "Additional detail is not available."
        ),
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "The filing does not disclose that figure."}],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "filing citation" in result["feedback"]


def test_narrative_verifier_rejects_a_value_bound_to_the_wrong_metric():
    state = {
        "draft": "Data Center revenue was $10.0 billion [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": "Research and development expense was $10.0 billion.",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


def test_narrative_verifier_rejects_a_same_subject_value_for_an_expense():
    state = {
        "draft": "Data Center revenue was $10.0 billion [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": "Data Center research expense was $10.0 billion.",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


def test_narrative_verifier_rejects_a_value_from_a_different_quarter():
    state = {
        "draft": "Data Center revenue was $10.0 billion in Q2 2026 [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": "Data Center revenue was $10.0 billion in Q1 2026.",
            "period_end": "2026-03-31",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


@pytest.mark.parametrize(
    ("claim_subject", "evidence_subject"),
    [
        ("Data Center backlog", "Data Center debt"),
        ("remaining performance obligations", "lease liabilities"),
    ],
)
def test_narrative_verifier_rejects_equal_values_for_different_subjects(
    claim_subject, evidence_subject,
):
    state = {
        "draft": f"{claim_subject} was $10.0 billion [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": f"{evidence_subject} was $10.0 billion.",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


@pytest.mark.parametrize(
    ("claim_period", "evidence_period"),
    [
        ("the second quarter of 2026", "the first quarter of 2026"),
        ("2Q26", "1Q26"),
        ("FY2026 Q2", "FY2026 Q1"),
    ],
)
def test_narrative_verifier_normalizes_common_quarter_formats(
    claim_period, evidence_period,
):
    state = {
        "draft": f"Data Center revenue was $10.0 billion in {claim_period} [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": (
                "Data Center revenue was $10.0 billion in "
                f"{evidence_period}."
            ),
            "period_end": "2026-03-31",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


@pytest.mark.parametrize(
    ("claim_period", "evidence_period"),
    [
        ("H2 2026", "H1 2026"),
        ("the second half of 2026", "the first half of 2026"),
        ("the six months of 2026", "the nine months of 2026"),
    ],
)
def test_narrative_verifier_rejects_mismatched_duration_periods(
    claim_period, evidence_period,
):
    state = {
        "draft": f"Data Center revenue was $10.0 billion in {claim_period} [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": (
                "Data Center revenue was $10.0 billion in "
                f"{evidence_period}."
            ),
            "period_end": "2026-12-31",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


@pytest.mark.parametrize(
    ("claim_subject", "evidence_subject"),
    [
        ("Data Center adjusted EBITDA", "Data Center EBITDA"),
        ("Data Center EBITDA", "Data Center adjusted EBITDA"),
        ("Data Center gross bookings", "Data Center net bookings"),
        ("Data Center net margin", "Data Center gross margin"),
        ("Data Center non-GAAP income", "Data Center GAAP income"),
    ],
)
def test_narrative_verifier_preserves_material_financial_modifiers(
    claim_subject, evidence_subject,
):
    state = {
        "draft": f"{claim_subject} was $10.0 billion in Q2 2026 [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": f"{evidence_subject} was $10.0 billion in Q2 2026.",
            "period_end": "2026-06-30",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


@pytest.mark.parametrize(
    ("claim_subject", "evidence_subject"),
    [
        (
            "Data Center gross bookings and net margin",
            "Data Center net bookings and gross margin",
        ),
        (
            "Data Center adjusted EBITDA and GAAP income",
            "Data Center GAAP EBITDA and adjusted income",
        ),
    ],
)
def test_narrative_verifier_rejects_multi_subject_modifier_swaps(
    claim_subject, evidence_subject,
):
    state = {
        "draft": f"{claim_subject} were $10.0 billion in Q2 2026 [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": f"{evidence_subject} were $10.0 billion in Q2 2026.",
            "period_end": "2026-06-30",
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "$10.0 billion is not present" in result["feedback"]


def test_narrative_verifier_fails_closed_after_the_correction_attempt():
    state = {
        "draft": "The company expanded capacity.",
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "The company expanded capacity."}],
        "retries": 1,
    }

    result = graph.verify(state)

    assert result["verification_failed"] is True


def test_finish_uses_each_facts_own_cik_accession_and_primary_document():
    state = {
        "answer": ("AAPL revenue was $100 million in Q1 2026 [F1]. "
                   "MSFT revenue was $200 million in Q1 2026 [F2]."),
        "facts_payload": _payload(),
        "blocks": [],
        "analysis": {"route": "comparison", "tickers": ["AAPL", "MSFT"]},
        "standalone_question": "Compare revenue",
        "verification_failed": False,
    }

    result = graph.finish(state)

    assert result["citations"][1]["url"] == (
        "https://www.sec.gov/Archives/edgar/data/789019/"
        "000078901926000002/msft-20260331.htm")


class _CompanyConnection:
    def execute(self, query, params=None):
        return [("AAPL", 320193, "Apple Inc."),
                ("MSFT", 789019, "Microsoft Corporation")]

    def close(self):
        return None


class _StructuredModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=[], route="narrative", search_queries=["risk factors"],
            latest=True)


def test_selected_ticker_is_context_only_when_question_names_no_company(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    contextual = graph.analyze({
        "standalone_question": "What are the latest risk factors?",
        "context_ticker": "AAPL",
    })
    explicit = graph.analyze({
        "standalone_question": "What are MSFT's latest risk factors?",
        "context_ticker": "AAPL",
    })

    assert (contextual["analysis"]["tickers"], explicit["analysis"]["tickers"]) == (
        ["AAPL"], ["MSFT"])


def test_company_name_in_the_question_beats_selected_ticker_context(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": "What are Apple's latest risk factors?",
        "context_ticker": "MSFT",
    })

    assert result["analysis"]["tickers"] == ["AAPL"]


def test_exact_period_end_is_extracted_without_relying_on_the_model(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": "What was AAPL revenue for the quarter ended June 30, 2026?",
        "context_ticker": None,
    })

    assert result["analysis"]["period_end"] == "2026-06-30"


class _ComparisonConnection:
    def execute(self, query, params=None):
        return [("AAPL", 320193, "Apple Inc."),
                ("MSFT", 789019, "Microsoft Corporation")]

    def close(self):
        return None


def test_comparison_uses_one_common_frame_and_preserves_company_identity(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _ComparisonConnection())
    monkeypatch.setattr(graph.facts, "latest_common_frame",
                        lambda conn, metric, ciks, period, **kwargs: "CY2026Q1")
    monkeypatch.setattr(graph.facts, "get_metric_for_frame", lambda *args: {
        320193: {"cik": 320193, "metric": "revenue", "concept": "Revenues",
                 "val": 100_000_000, "unit": "USD", "start_date": "2026-01-01",
                 "end_date": "2026-03-31", "frame": "CY2026Q1", "form": "10-Q",
                 "filed": "2026-04-20", "accession": "aapl-accession",
                 "primary_doc": "aapl.htm", "derived": False},
        789019: {"cik": 789019, "metric": "revenue", "concept": "Revenues",
                 "val": 200_000_000, "unit": "USD", "start_date": "2026-01-01",
                 "end_date": "2026-03-31", "frame": "CY2026Q1", "form": "10-Q",
                 "filed": "2026-04-20", "accession": "msft-accession",
                 "primary_doc": "msft.htm", "derived": False},
    })

    result = graph.facts_node({"analysis": {
        "route": "comparison", "metric": "revenue", "period_type": "quarter",
        "ciks": [320193, 789019], "tickers": ["AAPL", "MSFT"],
    }})

    evidence = [company["results"][0]
                for company in result["facts_payload"]["per_company"]]
    assert [(item["evidence_id"], item["cik"], item["accession"])
            for item in evidence] == [
                ("F1", 320193, "aapl-accession"),
                ("F2", 789019, "msft-accession"),
            ]


def test_numeric_route_uses_tier2_only_when_tier1_has_no_matching_fact(monkeypatch):
    class Connection:
        def close(self):
            pass

    provisional = {
        "cik": 320193, "ticker": "AAPL", "company": "Apple Inc.",
        "metric": "revenue", "concept": "press_release:revenue",
        "value": 101_000_000, "unit": "USD", "end": "2026-06-30",
        "period_label": "quarter ended June 30, 2026", "form": "8-K",
        "accession": "tier2-accession", "source_chunk_id": 9,
        "source_quote": "Revenue was $101 million.",
        "url": "https://sec.example/release", "tier": 2,
    }
    monkeypatch.setattr(graph.db, "connect", Connection)
    monkeypatch.setattr(
        graph.facts, "financial_metric_tool",
        lambda *args, **kwargs: {"company": "Apple Inc.", "results": []},
    )
    monkeypatch.setattr(
        graph.tier2, "get_tier2_metric", lambda *args, **kwargs: [provisional],
    )

    result = graph.facts_node({"analysis": {
        "route": "numeric", "metric": "revenue", "period_type": "quarter",
        "period_end": "2026-06-30", "ciks": [320193], "tickers": ["AAPL"],
    }})

    evidence = result["facts_payload"]["per_company"][0]["results"][0]
    assert (evidence["tier"], evidence["evidence_id"]) == (2, "F1")


def test_exact_period_scope_removes_plausible_but_wrong_periods():
    results = [
        {"end": "2026-06-30", "value": 2},
        {"end": "2026-03-31", "value": 1},
    ]

    scoped = graph._scope_fact_results(results, {"period_end": "2026-03-31"})

    assert scoped == [{"end": "2026-03-31", "value": 1}]


def test_finish_labels_tier2_citation_as_provisional():
    provisional = {
        **_evidence("F1", "AAPL", 320193, 101_000_000, "tier2-accession"),
        "tier": 2,
        "period_label": "quarter ended March 31, 2026",
        "source_chunk_id": 9,
        "source_quote": "Revenue was $101 million.",
        "url": "https://sec.example/release",
    }
    state = {
        "answer": "AAPL revenue was $101 million in Q1 2026 [F1].",
        "facts_payload": {"per_company": [{
            "company": "AAPL", "ticker": "AAPL", "cik": 320193,
            "results": [provisional],
        }]},
        "blocks": [],
        "analysis": {"route": "numeric", "tickers": ["AAPL"]},
        "standalone_question": "What was revenue?",
        "verification_failed": False,
    }

    result = graph.finish(state)

    assert result["tier"] == 2
    assert "provisional Tier 2" in result["citations"][0]["header"]


class _NarrativeIdentityConnection:
    def execute(self, query, params=None):
        assert "where ch.id = any(%s)" in query
        assert params == ([41, 42],)
        return self

    def fetchall(self):
        identity = (
            "0000320193-26-000010", 320193, "AAPL", "Apple Inc.", "10-Q",
            date(2026, 8, 1), date(2026, 6, 30), "1A",
            "https://www.sec.gov/Archives/edgar/data/320193/source.htm",
        )
        return [(41, *identity), (42, *identity)]

    def close(self):
        return None


def test_narrative_block_identity_comes_from_every_stored_chunk(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _NarrativeIdentityConnection)
    text = "Supply constraints could increase component costs."

    blocks = graph._enrich_narrative_blocks([{
        "n": 1,
        "accession": "0000320193-26-000010",
        "header": "Apple Inc. | 10-Q | Item 1A",
        "text": text,
        "chunk_ids": [41, 42],
        "url": "https://www.sec.gov/Archives/edgar/data/320193/source.htm",
    }])

    assert blocks[0] == {
        "n": 1,
        "accession": "0000320193-26-000010",
        "header": "Apple Inc. | 10-Q | Item 1A",
        "text": text,
        "chunk_ids": [41, 42],
        "url": "https://www.sec.gov/Archives/edgar/data/320193/source.htm",
        "cik": 320193,
        "ticker": "AAPL",
        "company": "Apple Inc.",
        "form": "10-Q",
        "filed_date": "2026-08-01",
        "period": "2026-06-30",
        "period_end": "2026-06-30",
        "section": "1A",
        "source_url": "https://www.sec.gov/Archives/edgar/data/320193/source.htm",
        "evidence_span": {
            "kind": "filing_text",
            "start": 0,
            "end": len(text),
            "text": text,
            "chunk_ids": [41, 42],
        },
    }


def test_narrative_citation_emits_full_identity_and_exact_span():
    text = "Supply constraints could increase component costs."
    state = {
        "answer": "Apple disclosed supply constraints [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "accession": "0000320193-26-000010",
            "header": "Apple Inc. | 10-Q | Item 1A",
            "text": text,
            "chunk_ids": [41, 42],
            "url": "https://www.sec.gov/Archives/edgar/data/320193/source.htm",
            "source_url": "https://www.sec.gov/Archives/edgar/data/320193/source.htm",
            "cik": 320193,
            "ticker": "AAPL",
            "company": "Apple Inc.",
            "form": "10-Q",
            "filed_date": "2026-08-01",
            "period": "2026-06-30",
            "period_end": "2026-06-30",
            "section": "1A",
            "evidence_span": {
                "kind": "filing_text", "start": 0, "end": len(text),
                "text": text, "chunk_ids": [41, 42],
            },
        }],
        "analysis": {"route": "narrative", "tickers": ["AAPL"]},
        "standalone_question": "What supply risks did Apple disclose?",
    }

    citation = graph.finish(state)["citations"][0]

    assert {
        "company": citation["company"],
        "ticker": citation["ticker"],
        "form": citation["form"],
        "filed_date": citation["filed_date"],
        "period_end": citation["period_end"],
        "accession": citation["accession"],
        "section": citation["section"],
        "source_url": citation["source_url"],
    } == {
        "company": "Apple Inc.",
        "ticker": "AAPL",
        "form": "10-Q",
        "filed_date": "2026-08-01",
        "period_end": "2026-06-30",
        "accession": "0000320193-26-000010",
        "section": "1A",
        "source_url": "https://www.sec.gov/Archives/edgar/data/320193/source.htm",
    }
    assert citation["evidence_span"]["text"] == text


def test_tier1_citation_keeps_filing_identity_without_claiming_a_text_span():
    state = {
        "answer": "AAPL revenue was $100 million in Q1 2026 [F1].",
        "facts_payload": _payload(),
        "blocks": [],
        "analysis": {"route": "numeric", "tickers": ["AAPL"]},
        "standalone_question": "What was revenue?",
        "verification_failed": False,
    }

    citation = graph.finish(state)["citations"][0]

    assert citation["source_url"].endswith("/aapl-20260331.htm")
    assert (citation["company"], citation["ticker"], citation["form"],
            citation["filed_date"], citation["period"], citation["period_end"],
            citation["accession"], citation["section"]) == (
                "AAPL", "AAPL", "10-Q", "2026-04-20", "2026-03-31",
                "2026-03-31", "0000320193-26-000001", None,
            )
    assert citation["evidence_span"] == {
        "kind": "structured_fact",
        "taxonomy": "us-gaap",
        "concept": "Revenues",
        "value": 100_000_000,
        "unit": "USD",
        "start_date": "2026-01-01",
        "period_end": "2026-03-31",
        "frame": "CY2026Q1",
    }


def test_structured_fact_without_primary_document_links_to_sec_filing_index():
    result = graph._sec_source_url(
        320193, "0000320193-26-000001", primary_doc=None
    )

    assert result == (
        "https://www.sec.gov/Archives/edgar/data/320193/"
        "000032019326000001/0000320193-26-000001-index.htm"
    )


def test_tier2_citation_preserves_exact_quote_offsets_when_available():
    provisional = {
        **_evidence("F1", "AAPL", 320193, 101_000_000, "tier2-accession"),
        "tier": 2,
        "period_label": "quarter ended March 31, 2026",
        "source_chunk_id": 9,
        "source_start": 17,
        "source_end": 42,
        "source_quote": "Revenue was $101 million.",
        "url": "https://www.sec.gov/Archives/edgar/data/320193/release.htm",
    }
    state = {
        "answer": "AAPL revenue was $101 million in Q1 2026 [F1].",
        "facts_payload": {"per_company": [{
            "company": "AAPL", "ticker": "AAPL", "cik": 320193,
            "results": [provisional],
        }]},
        "blocks": [],
        "analysis": {"route": "numeric", "tickers": ["AAPL"]},
        "standalone_question": "What was revenue?",
        "verification_failed": False,
    }

    citation = graph.finish(state)["citations"][0]

    assert citation["evidence_span"] == {
        "kind": "filing_text",
        "start": 17,
        "end": 42,
        "offset_basis": "source_chunk",
        "text": "Revenue was $101 million.",
        "chunk_ids": [9],
    }
