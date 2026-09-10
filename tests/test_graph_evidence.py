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


def _tesla_delivery_block() -> dict:
    return {
        "n": 1,
        "text": (
            "Q2 2026 Vehicle Production & Deliveries\n"
            " | Model 3/Y | Other Models | Total\n"
            "Deliveries | 467,762 | 12,364 | 480,126"
        ),
        "company": "Tesla, Inc.",
        "ticker": "TSLA",
        "cik": 1318605,
        "accession": "0001628280-26-049213",
        "form": "8-K",
        "period_end": "2026-06-30",
    }


def _tesla_flattened_delivery_block() -> dict:
    return {
        "n": 1,
        "text": (
            "Q2-2025 Q3-2025 Q4-2025 Q1-2026 Q2-2026 YoY "
            "Model 3/Y production 396,835 435,826 422,652 394,611 442,936 "
            "12% Other models production 13,409 11,624 11,706 13,775 "
            "8,822 -34% Total production 410,244 447,450 434,358 408,386 "
            "451,758 10% Model 3/Y deliveries 373,728 481,166 406,585 "
            "341,893 467,762 25% Other models deliveries 10,394 15,933 "
            "11,642 16,130 12,364 19% Total deliveries 384,122 497,099 "
            "418,227 358,023 480,126 25% of which subject to operating "
            "lease accounting 6,670 10,230 10,996 3,430 7,580 14% "
            "Cumulative deliveries(1) (all-time; mil) 8.0 8.5 8.9 9.2 "
            "9.7 21% Active FSD Subscriptions(2) (mil) 0.95 1.04 1.10 "
            "1.28 1.48 56% Total end of quarter operating lease (new "
            "vehicle) count(3) 172,882 167,163 163,075 151,991 141,876 "
            "-18% Global vehicle inventory (days of supply)(4) 24 10 15 "
            "27 15 -38% Storage deployed (GWh)"
        ),
        "company": "Tesla, Inc.",
        "ticker": "TSLA",
        "cik": 1318605,
        "accession": "0001628280-26-049213",
        "form": "8-K",
        "period_end": "2026-06-30",
    }


def _latest_tesla_delivery_analysis() -> dict:
    return {
        "tickers": ["TSLA"],
        "ciks": [1318605],
        "company_names": ["Tesla, Inc."],
        "route": "narrative",
        "latest": True,
        "period_type": "quarter",
        "calendar_frame": "CY2026Q2",
        "forms": ["8-K"],
        "deterministic_delivery_breakdown": True,
    }


def test_narrative_verifier_accepts_an_exact_vehicle_count_and_subject():
    draft = "Tesla delivered 467,762 Model 3/Y vehicles [1]."
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_delivery_block()],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == draft


@pytest.mark.parametrize("count", ["999,999", "12,364"])
def test_narrative_verifier_rejects_a_fabricated_or_transposed_vehicle_count(
    count,
):
    state = {
        "draft": f"Tesla delivered {count} Model 3/Y vehicles [1].",
        "facts_payload": None,
        "blocks": [_tesla_delivery_block()],
        "retries": 0,
    }

    result = graph.verify(state)

    assert f"{count} is not present with the same subject" in result["feedback"]


@pytest.mark.parametrize(
    ("draft", "count"),
    [
        ("Tesla delivered 467,762 Model 3/Y vehicles [1].", "467,762"),
        ("Tesla delivered 12,364 Other Models vehicles [1].", "12,364"),
        ("Tesla delivered 480,126 vehicles in total [1].", "480,126"),
    ],
)
def test_narrative_verifier_binds_live_flattened_counts_to_their_labels(
    draft,
    count,
):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "analysis": _latest_tesla_delivery_analysis(),
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


@pytest.mark.parametrize(
    ("draft", "count"),
    [
        ("Tesla delivered 12,364 Model 3/Y vehicles [1].", "12,364"),
        ("Tesla delivered 480,126 Other Models vehicles [1].", "480,126"),
        ("Tesla delivered 467,762 vehicles in total [1].", "467,762"),
    ],
)
def test_narrative_verifier_rejects_swapped_live_flattened_count_labels(
    draft,
    count,
):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "analysis": _latest_tesla_delivery_analysis(),
    }

    result = graph.verify(state)

    assert f"{count} is not present with the same subject" in result["feedback"]


@pytest.mark.parametrize(
    "draft",
    [
        "In Q2 2026, Tesla delivered 467,762 Model 3/Y vehicles [1].",
        "In Q2 2025, Tesla delivered 373,728 Model 3/Y vehicles [1].",
    ],
)
def test_flattened_count_binding_accepts_the_value_for_its_header_quarter(draft):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


def test_flattened_count_binding_rejects_a_value_from_another_header_quarter():
    draft = "In Q2 2026, Tesla delivered 373,728 Model 3/Y vehicles [1]."
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "373,728 is not present with the same subject" in result["feedback"]


def test_latest_breakdown_rejects_an_unlabeled_older_flattened_count():
    draft = "Tesla delivered 373,728 Model 3/Y vehicles [1]."
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
    }

    result = graph.verify(state)

    assert "373,728 is not present with the same subject" in result["feedback"]


def test_latest_breakdown_accepts_a_possessive_current_flattened_count():
    draft = "Tesla’s Model 3/Y deliveries were 467,762 [1]."
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


def test_flattened_delivery_breakdown_accepts_three_counts_in_one_cited_sentence():
    draft = (
        "In Q2 2026, Tesla delivered 467,762 Model 3/Y vehicles, "
        "12,364 Other Models vehicles, and 480,126 vehicles in total [1]."
    )
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "analysis": {
            "tickers": ["TSLA"],
            "route": "narrative",
            "latest": False,
            "period_type": "quarter",
        },
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


def test_flattened_delivery_breakdown_accepts_the_live_generated_sentence():
    draft = (
        "Tesla, Inc. reported total vehicle deliveries of 480,126 in Q2 2026, "
        "broken down as 467,762 Model 3/Y deliveries and 12,364 Other models "
        "deliveries, according to Tesla, Inc.’s Q2 2026 operational summary "
        "in its 8-K press release dated 2026-07-22.[1]"
    )
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "analysis": _latest_tesla_delivery_analysis(),
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


def test_delivery_retry_explicitly_rejects_a_scaled_duplicate_count():
    state = {
        "draft": (
            "Tesla reported 480,126 total vehicle deliveries in Q2 2026, "
            "which is 480.1 thousand vehicles [1]."
        ),
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "standalone_question": (
            "what were the vehcile delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
    }

    result = graph.verify(state)

    assert (
        "non-monetary delivery counts must use one exact as-filed integer"
        in result["feedback"]
    )


@pytest.mark.parametrize(
    "analysis",
    [
        _latest_tesla_delivery_analysis(),
        {
            "tickers": ["TSLA"],
            "ciks": [1318605],
            "company_names": ["Tesla, Inc."],
            "route": "narrative",
            "period_type": "quarter",
            "calendar_frame": "CY2026Q2",
            "forms": ["8-K"],
            "deterministic_delivery_breakdown": True,
        },
    ],
)
def test_generate_builds_the_exact_delivery_table_answer_without_a_model(
    monkeypatch, analysis,
):
    monkeypatch.setattr(
        graph,
        "_model",
        lambda fast=False: pytest.fail("exact table answer must not call a model"),
    )
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": analysis,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "selected_accessions": ["0001628280-26-049213"],
        "retries": 0,
    }

    generated = graph.generate(state)
    result = graph.verify(state | generated)

    assert (
        "467,762 Model 3/Y" in result["answer"],
        "12,364 Other models" in result["answer"],
        "480,126 total" in result["answer"],
    ) == (True, True, True)


def test_analyze_then_generate_uses_the_latest_hyphenated_delivery_column(
    monkeypatch,
):
    question = (
        "what were the vehcile delivery numbers and can you break them "
        "down by model"
    )
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _OutOfScopeDeliveryModel()
    )
    analyzed = graph.analyze({
        "standalone_question": question,
        "context_ticker": "TSLA",
    })
    assert (
        analyzed["analysis"]["calendar_frame"],
        analyzed["analysis"]["period_end"],
        analyzed["analysis"]["deterministic_delivery_breakdown"],
    ) == (None, None, True)

    monkeypatch.setattr(
        graph,
        "_model",
        lambda fast=False: pytest.fail("exact table answer must not call a model"),
    )
    state = analyzed | {
        "standalone_question": question,
        "blocks": [_tesla_flattened_delivery_block()],
        "selected_accessions": ["0001628280-26-049213"],
    }

    generated = graph.generate(state)
    result = graph.verify(state | generated)

    assert (
        "467,762 Model 3/Y" in result["answer"],
        "12,364 Other models" in result["answer"],
        "480,126 total" in result["answer"],
    ) == (True, True, True)


def test_deterministic_delivery_answer_rejects_a_different_company_block():
    block = _tesla_flattened_delivery_block() | {
        "company": "Ford Motor Company",
        "ticker": "F",
        "cik": 37996,
    }
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
        "blocks": [block],
        "selected_accessions": ["0001628280-26-049213"],
    }

    assert graph._deterministic_vehicle_delivery_draft(state) is None


def test_deterministic_delivery_answer_ignores_an_unrelated_quarter_prefix():
    block = _tesla_flattened_delivery_block()
    block["text"] = "Q3-2026 outlook " + block["text"]
    block["period_end"] = "2026-07-22"
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis() | {
            "calendar_frame": None,
        },
        "blocks": [block],
        "selected_accessions": ["0001628280-26-049213"],
    }

    draft = graph._deterministic_vehicle_delivery_draft(state)

    assert draft is not None
    assert "In Q2 2026" in draft
    assert "467,762 Model 3/Y" in draft
    assert "12,364 Other models" in draft
    assert "480,126 total" in draft
    assert "Q3 2026" not in draft


def test_deterministic_delivery_answer_rejects_a_misaligned_table_row():
    block = _tesla_flattened_delivery_block()
    block["text"] = block["text"].replace(
        "Model 3/Y deliveries 373,728 481,166",
        "Model 3/Y deliveries 481,166",
    )
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
        "blocks": [block],
        "selected_accessions": ["0001628280-26-049213"],
    }

    assert graph._deterministic_vehicle_delivery_draft(state) is None


@pytest.mark.parametrize("header_suffix", ["", " Forecast"])
@pytest.mark.parametrize("header_run", [
    "Q3-2025 Q4-2025 Q1-2026 Q2-2026 Q3-2026",
    "Q3 2025 Q4 2025 Q1 2026 Q2 2026 Q3 2026",
    "3Q25 4Q25 1Q26 2Q26 3Q26",
    "Q3'25 Q4'25 Q1'26 Q2'26 Q3'26",
    "FY2025Q3 FY2025Q4 FY2026Q1 FY2026Q2 FY2026Q3",
    (
        "third quarter 2025 fourth quarter 2025 first quarter 2026 "
        "second quarter 2026 third quarter 2026"
    ),
])
def test_deterministic_delivery_answer_rejects_multiple_flattened_tables(
    header_run,
    header_suffix,
):
    block = _tesla_flattened_delivery_block()
    block["text"] += (
        f" {header_run} YoY"
        f"{header_suffix} "
        "Model 3/Y deliveries 101,001 101,002 101,003 101,004 999,991 1% "
        "Other models deliveries 102,001 102,002 102,003 102,004 999,992 1% "
        "Total deliveries 103,001 103,002 103,003 103,004 999,993 1%"
    )
    block["period_end"] = "2026-07-22"
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis() | {
            "calendar_frame": None,
        },
        "blocks": [block],
        "selected_accessions": ["0001628280-26-049213"],
    }

    assert graph._deterministic_vehicle_delivery_draft(state) is None


@pytest.mark.parametrize("header_suffix", ["", " Forecast"])
@pytest.mark.parametrize("header_run", [
    "Q3-2025 Q4-2025 Q1-2026 Q2-2026 Q3-2026",
    "Q3 2025 Q4 2025 Q1 2026 Q2 2026 Q3 2026",
    "3Q25 4Q25 1Q26 2Q26 3Q26",
    "Q3'25 Q4'25 Q1'26 Q2'26 Q3'26",
    "FY2025Q3 FY2025Q4 FY2026Q1 FY2026Q2 FY2026Q3",
    (
        "third quarter 2025 fourth quarter 2025 first quarter 2026 "
        "second quarter 2026 third quarter 2026"
    ),
])
def test_flattened_count_verifier_does_not_cross_bind_multiple_tables(
    header_run,
    header_suffix,
):
    block = _tesla_flattened_delivery_block()
    block["text"] += (
        f" {header_run} YoY"
        f"{header_suffix} "
        "Model 3/Y deliveries 101,001 101,002 101,003 101,004 999,991 1% "
        "Other models deliveries 102,001 102,002 102,003 102,004 999,992 1% "
        "Total deliveries 103,001 103,002 103,003 103,004 999,993 1%"
    )
    state = {
        "draft": "In Q2 2026, Tesla delivered 999,991 Model 3/Y vehicles [1].",
        "facts_payload": None,
        "blocks": [block],
        "retries": 0,
        "analysis": _latest_tesla_delivery_analysis(),
    }

    result = graph.verify(state)

    assert "999,991 is not present with the same subject" in result["feedback"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("company", "Ford Motor Company"),
        ("ticker", "F"),
        ("cik", 37996),
        ("accession", "0000000000-26-000001"),
        ("form", "10-Q"),
    ],
)
def test_deterministic_delivery_answer_rejects_source_identity_mismatches(
    field,
    value,
):
    block = _tesla_flattened_delivery_block() | {field: value}
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
        "blocks": [block],
        "selected_accessions": ["0001628280-26-049213"],
    }

    assert graph._deterministic_vehicle_delivery_draft(state) is None


def test_deterministic_delivery_answer_requires_the_resolved_accession():
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
        "blocks": [_tesla_flattened_delivery_block()],
        "selected_accessions": ["0000000000-26-000001"],
    }

    assert graph._deterministic_vehicle_delivery_draft(state) is None


@pytest.mark.parametrize("missing_field", ["company", "ticker", "cik", "accession", "n"])
def test_deterministic_delivery_answer_requires_complete_block_identity(
    missing_field,
):
    block = _tesla_flattened_delivery_block()
    block.pop(missing_field)
    state = {
        "standalone_question": (
            "what were the vehicle delivery numbers and can you break them "
            "down by model"
        ),
        "analysis": _latest_tesla_delivery_analysis(),
        "blocks": [block],
        "selected_accessions": ["0001628280-26-049213"],
    }

    assert graph._deterministic_vehicle_delivery_draft(state) is None


def test_flattened_delivery_breakdown_rejects_a_swapped_count_in_one_sentence():
    draft = (
        "In Q2 2026, Tesla delivered 12,364 Model 3/Y vehicles, "
        "467,762 Other Models vehicles, and 480,126 vehicles in total [1]."
    )
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "analysis": {
            "tickers": ["TSLA"],
            "route": "narrative",
            "latest": False,
            "period_type": "quarter",
        },
    }

    result = graph.verify(state)

    assert "12,364 is not present with the same subject" in result["feedback"]


def test_count_clause_does_not_drop_a_conjoined_subject_without_another_count():
    state = {
        "draft": (
            "In Q2 2026, Tesla delivered 467,762 Model 3/Y and Other Models "
            "vehicles [1]."
        ),
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "analysis": {
            "tickers": ["TSLA"],
            "route": "narrative",
            "latest": False,
            "period_type": "quarter",
        },
    }

    result = graph.verify(state)

    assert "467,762 is not present with the same subject" in result["feedback"]


def test_explicit_period_heading_scopes_each_cited_delivery_bullet():
    draft = (
        "Tesla vehicle deliveries for Q2 2026 were:\n"
        "- Model 3/Y: 467,762 [1]\n"
        "- Other Models: 12,364 [1]\n"
        "- Total: 480,126 [1]"
    )
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [_tesla_flattened_delivery_block()],
        "retries": 0,
        "analysis": {
            "tickers": ["TSLA"],
            "route": "narrative",
            "latest": False,
            "period_type": "quarter",
        },
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


def test_plain_count_detection_excludes_filing_identifiers_dates_and_units():
    text = (
        "Tesla filed its 10-Q on July 23, 2026 under accession "
        "0001628280-26-049270; revenue rose 12% to $28.2 billion [1]."
    )

    counts = [match.group(0) for match in graph._plain_count_matches(text)]

    assert counts == []


def test_narrative_verifier_rejects_an_unsupported_named_person_attribution():
    state = {
        "draft": "Elon Musk said Cybertruck deliveries will accelerate [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": (
                "Tesla discussed Cybertruck production plans. "
                "Elon Musk is named in a separate legal proceeding."
            ),
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "Elon Musk attribution is not supported" in result["feedback"]


@pytest.mark.parametrize(
    "draft",
    [
        (
            "According to Elon Musk, Cybertruck deliveries will accelerate "
            "[1]."
        ),
        "Elon Musk expects Cybertruck deliveries to accelerate [1].",
    ],
)
def test_narrative_verifier_rejects_equivalent_unsupported_attributions(draft):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": (
                "Tesla discussed Cybertruck production plans. "
                "Elon Musk is named in a separate legal proceeding."
            ),
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert "Elon Musk attribution is not supported" in result["feedback"]


def test_narrative_verifier_accepts_an_attributable_local_source_sentence():
    draft = "Elon Musk said Cybertruck deliveries will accelerate [1]."
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": (
                "Elon Musk said Cybertruck deliveries will accelerate as "
                "production ramps."
            ),
        }],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == draft


def test_unsupported_latest_earnings_attribution_returns_evidence_gap():
    state = {
        "draft": "Elon Musk said Cybertruck deliveries will accelerate [1].",
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": "Tesla discussed Cybertruck production plans.",
        }],
        "retries": 1,
        "standalone_question": (
            "What did Elon Musk say about Cybertruck deliveries in the latest "
            "earnings?"
        ),
        "analysis": {"tickers": ["TSLA"], "route": "narrative"},
    }

    result = graph.verify(state)

    assert (
        result["evidence_unavailable"],
        result.get("outside_corpus_transcript", False),
        "no attributable SEC passage" in result["answer"],
        "call transcripts are not included" in result["answer"],
    ) == (True, False, True, True)


@pytest.mark.parametrize("draft", [
    "Musk said Cybertruck deliveries will accelerate [1].",
    "He said Cybertruck deliveries will accelerate [1].",
])
def test_question_named_person_cannot_be_bypassed_by_draft_pronouns(draft):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": (
                "Tesla discussed Cybertruck production plans. "
                "Elon Musk is named in a separate legal proceeding."
            ),
        }],
        "retries": 1,
        "standalone_question": (
            "What did Elon Musk say about Cybertruck deliveries in the latest "
            "earnings?"
        ),
        "analysis": {"tickers": ["TSLA"], "route": "narrative"},
    }

    result = graph.verify(state)

    assert (
        result["evidence_unavailable"],
        result["outside_corpus_transcript"],
        "no attributable SEC passage" in result["answer"],
    ) == (True, False, True)


def test_question_named_person_accepts_an_attributable_source_for_short_draft_name():
    draft = "Musk said Cybertruck deliveries will accelerate [1]."
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": "Elon Musk said Cybertruck deliveries will accelerate.",
        }],
        "retries": 0,
        "standalone_question": (
            "What did Elon Musk say about Cybertruck deliveries in the latest "
            "earnings?"
        ),
    }

    result = graph.verify(state)

    assert result["answer"] == draft


@pytest.mark.parametrize("draft", [
    "Musk said Cybertruck deliveries will accelerate [1].",
    "He said Cybertruck deliveries will accelerate [1].",
    "According to Musk, Cybertruck deliveries will accelerate [1].",
])
def test_exact_user_attribution_grammar_rejects_an_opposite_proposition(draft):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": "Elon Musk said Cybertruck deliveries will decline.",
        }],
        "retries": 1,
        "standalone_question": (
            "what Elon Musk said about Cybertruck deliveries in the latest "
            "earnings"
        ),
        "analysis": {"tickers": ["TSLA"], "route": "narrative"},
    }

    result = graph.verify(state)

    assert (
        result["evidence_unavailable"],
        "no attributable SEC passage" in result["answer"],
    ) == (True, True)


@pytest.mark.parametrize("question", [
    "what Elon Musk said about Cybertruck deliveries in the latest earnings",
    (
        "what did elon musk say about tsla deliveries for cyber truck in "
        "thelast earnings"
    ),
])
@pytest.mark.parametrize("draft", [
    "Musk said Cybertruck deliveries will accelerate [1].",
    "According to Musk, Cybertruck deliveries will accelerate [1].",
    "According to Elon Musk, Cybertruck deliveries will accelerate [1].",
])
def test_exact_user_attribution_grammar_accepts_the_same_proposition(
    question, draft,
):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{
            "n": 1,
            "text": "Elon Musk said Cybertruck deliveries will accelerate.",
        }],
        "retries": 0,
        "standalone_question": question,
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


@pytest.mark.parametrize("source", [
    (
        "Elon Musk attended the event, and Tesla said Cybertruck deliveries "
        "will accelerate."
    ),
    (
        "Tesla said Cybertruck deliveries will accelerate while Elon Musk "
        "attended the event."
    ),
    (
        "Elon Musk is Tesla’s CEO; management said Cybertruck deliveries "
        "will accelerate."
    ),
])
@pytest.mark.parametrize("draft", [
    "Musk said Cybertruck deliveries will accelerate [1].",
    "He said Cybertruck deliveries will accelerate [1].",
    "According to Musk, Cybertruck deliveries will accelerate [1].",
])
def test_question_attribution_binds_the_speaker_to_the_source_claim(
    source, draft,
):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{"n": 1, "text": source}],
        "retries": 1,
        "standalone_question": (
            "what Elon Musk said about Cybertruck deliveries in the latest "
            "earnings"
        ),
        "analysis": {"tickers": ["TSLA"], "route": "narrative"},
    }

    result = graph.verify(state)

    assert (
        result["evidence_unavailable"],
        "no attributable SEC passage" in result["answer"],
    ) == (True, True)


@pytest.mark.parametrize("source", [
    "“Cybertruck deliveries will accelerate,” said Elon Musk.",
    "“Cybertruck deliveries will accelerate,” Elon Musk said.",
    "Cybertruck deliveries will accelerate, according to Elon Musk.",
    "Elon Musk, Tesla’s CEO, said Cybertruck deliveries will accelerate.",
    (
        "“Cybertruck deliveries will accelerate. Production will ramp,” "
        "said Elon Musk."
    ),
    (
        "“Cybertruck deliveries will accelerate; production will ramp,” "
        "said Elon Musk."
    ),
])
@pytest.mark.parametrize("draft", [
    "Musk said Cybertruck deliveries will accelerate [1].",
    "He said Cybertruck deliveries will accelerate [1].",
    "According to Musk, Cybertruck deliveries will accelerate [1].",
])
def test_question_attribution_accepts_standard_release_quote_grammar(
    source, draft,
):
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{"n": 1, "text": source}],
        "retries": 0,
        "standalone_question": (
            "what Elon Musk said about Cybertruck deliveries in the latest "
            "earnings"
        ),
    }

    result = graph.verify(state)

    assert result.get("answer") == draft, result.get("feedback")


@pytest.mark.parametrize("source", [
    "Elon Musk said Cybertruck deliveries may accelerate.",
    "“Cybertruck deliveries could accelerate,” said Elon Musk.",
])
def test_question_attribution_does_not_upgrade_possibility_to_commitment(source):
    state = {
        "draft": "Musk said Cybertruck deliveries will accelerate [1].",
        "facts_payload": None,
        "blocks": [{"n": 1, "text": source}],
        "retries": 1,
        "standalone_question": (
            "what Elon Musk said about Cybertruck deliveries in the latest "
            "earnings"
        ),
        "analysis": {"tickers": ["TSLA"], "route": "narrative"},
    }

    result = graph.verify(state)

    assert (
        result["evidence_unavailable"],
        "no attributable SEC passage" in result["answer"],
    ) == (True, True)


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


@pytest.mark.parametrize(("company", "alias"), [
    ("Meta Platforms, Inc.", "Meta"),
    ("Tesla, Inc.", "Tesla"),
])
def test_narrative_verifier_keeps_a_parenthetical_alias_with_its_sentence(
    company, alias,
):
    draft = f"{company} ({alias}) expanded capacity [1]."
    state = {
        "draft": draft,
        "facts_payload": None,
        "blocks": [{"n": 1, "text": draft.replace(" [1]", "")}],
        "retries": 0,
    }

    result = graph.verify(state)

    assert result["answer"] == draft


def test_narrative_verifier_still_rejects_a_separate_unsupported_sentence():
    state = {
        "draft": (
            "Meta Platforms, Inc. (Meta) expanded capacity [1]. "
            "Margins also changed."
        ),
        "facts_payload": None,
        "blocks": [{"n": 1, "text": "Meta expanded capacity."}],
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


class _TeslaCompanyConnection:
    def execute(self, query, params=None):
        return [("TSLA", 1318605, "Tesla, Inc.")]

    def close(self):
        return None


class _CollisionCompanyConnection:
    def execute(self, query, params=None):
        return [
            ("TSLA", 1318605, "Tesla, Inc."),
            ("HAS", 46080, "Hasbro, Inc."),
            ("NOW", 1373715, "ServiceNow, Inc."),
            ("COST", 909832, "Costco Wholesale Corporation"),
        ]

    def close(self):
        return None


class _LatestFalseNumericModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=[], route="numeric", metric="revenue",
            period_type=None, latest=False,
        )


class _LatestFalseNarrativeModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=["TSLA"], route="narrative", metric=None,
            period_type=None, latest=False,
        )


class _OutOfScopeDeliveryModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=[], route="out_of_scope", metric=None,
            period_type=None, latest=False,
        )


class _AllTickersNumericModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=[
                "AAPL", "AMZN", "GOOGL", "META",
                "MSFT", "MU", "NVDA", "TSLA",
            ],
            route="numeric", metric="revenue", period_type="quarter",
            latest=False,
        )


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

    assert contextual["analysis"]["tickers"] == ["AAPL"]
    # Trading-terminal scope: another company's question redirects to the
    # console instead of silently switching companies.
    assert explicit["analysis"]["route"] == "out_of_scope"
    assert explicit["analysis"]["console_redirect"] == ["MSFT"]


def test_selected_ticker_overrides_model_basket_for_company_free_question(
    monkeypatch,
):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _AllTickersNumericModel()
    )

    result = graph.analyze({
        "standalone_question": "what was the revenue last quarter",
        "context_ticker": "TSLA",
    })

    assert result["analysis"]["tickers"] == ["TSLA"]


@pytest.mark.parametrize("question", [
    "what has revenue done last quarter",
    "what is revenue now",
    "what was cost of revenue last quarter",
    "what was tsla cost of revenue last quarter",
])
def test_lowercase_words_that_are_short_tickers_do_not_replace_context(
    monkeypatch, question,
):
    monkeypatch.setattr(graph.db, "connect", _CollisionCompanyConnection)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": question,
        "context_ticker": "TSLA",
    })

    assert result["analysis"]["tickers"] == ["TSLA"]


@pytest.mark.parametrize(
    ("question", "expected"),
    [("$has revenue", ["HAS"]), ("NOW revenue", ["NOW"])],
)
def test_explicit_short_ticker_syntax_redirects_to_the_console(
    monkeypatch, question, expected,
):
    monkeypatch.setattr(graph.db, "connect", _CollisionCompanyConnection)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": question,
        "context_ticker": "TSLA",
    })

    assert result["analysis"]["route"] == "out_of_scope"
    assert result["analysis"]["console_redirect"] == expected


class _AppleTeslaConnection:
    def execute(self, query, params=None):
        return [("AAPL", 320193, "Apple Inc."), ("TSLA", 1318605, "Tesla, Inc.")]

    def close(self):
        return None


def test_another_companys_question_redirects_not_switches(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _AppleTeslaConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": "tsla revenue last quarter",
        "context_ticker": "AAPL",
    })

    assert result["analysis"]["route"] == "out_of_scope"
    assert result["analysis"]["console_ticker"] == "AAPL"
    assert result["analysis"]["console_redirect"] == ["TSLA"]


class _ComparisonModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=["AAPL", "TSLA"], route="comparison", metric="revenue",
            period_type="annual", latest=True,
        )


def test_comparison_including_the_console_symbol_is_an_overlay(monkeypatch):
    """Like a chart overlay: comparing against the active symbol is allowed;
    the console stays the anchor."""
    monkeypatch.setattr(graph.db, "connect", lambda: _AppleTeslaConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _ComparisonModel())

    result = graph.analyze({
        "standalone_question": "Compare Apple's revenue with Tesla, Inc.'s revenue",
        "context_ticker": "AAPL",
    })

    assert result["analysis"]["route"] == "comparison"
    assert sorted(result["analysis"]["tickers"]) == ["AAPL", "TSLA"]


def test_refusal_redirects_to_the_console_symbol(monkeypatch):
    monkeypatch.setattr(
        graph, "_ingested_tickers", lambda: {"AAPL": 1, "MSFT": 2})

    result = graph.refuse({
        "standalone_question": "what are apple's risk factors",
        "analysis": {"route": "out_of_scope", "console_ticker": "MSFT",
                     "console_redirect": ["AAPL"]},
    })

    assert "console is set to MSFT" in result["answer"]
    assert "AAPL" in result["answer"]
    assert result["route"] == "out_of_scope"


def test_company_name_for_another_symbol_redirects_to_the_console(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": "What are Apple's latest risk factors?",
        "context_ticker": "MSFT",
    })

    assert result["analysis"]["route"] == "out_of_scope"
    assert result["analysis"]["console_redirect"] == ["AAPL"]


def test_not_ingested_context_ticker_refuses_instead_of_model_basket(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _AllTickersNumericModel()
    )

    result = graph.analyze({
        "standalone_question": "what was the revenue for the aug 3rd 2026 10q filing",
        "context_ticker": "GS",
    })

    assert result["analysis"]["route"] == "out_of_scope"
    assert result["analysis"]["tickers"] == []
    assert result["analysis"]["not_ingested_ticker"] == "GS"


def test_a_not_ingested_console_symbol_redirects_even_for_other_names(monkeypatch):
    """The console is the operating context: with a not-ingested symbol
    loaded, the answer is to ingest or switch, never to silently answer
    about a different company."""
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": "What are Apple's latest risk factors?",
        "context_ticker": "GS",
    })

    assert result["analysis"]["route"] == "out_of_scope"
    assert result["analysis"]["not_ingested_ticker"] == "GS"


def test_refusal_names_the_not_ingested_context_company(monkeypatch):
    monkeypatch.setattr(
        graph, "_ingested_tickers",
        lambda: {"AAPL": 320193, "MSFT": 789019},
    )

    result = graph.refuse({
        "standalone_question": "what was the revenue for the aug 3rd 2026 10q filing",
        "analysis": {"route": "out_of_scope", "not_ingested_ticker": "GS"},
    })

    assert "GS is not ingested yet" in result["answer"]
    assert "AAPL, MSFT" in result["answer"]
    assert result["route"] == "out_of_scope"
    assert result["citations"] == []


class _UnknownMetricNumericModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=["TSLA"], route="numeric", metric="income",
            period_type="quarter", latest=True,
        )


def test_unrecognized_analyzer_metric_is_dropped_not_aliased(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _UnknownMetricNumericModel()
    )

    result = graph.analyze({
        "standalone_question": "what was tsla income last quarter",
        "context_ticker": "TSLA",
    })

    assert result["analysis"]["metric"] is None
    assert result["analysis"]["tickers"] == ["TSLA"]


def test_facts_node_never_defaults_an_unknown_metric_to_revenue():
    # No database stub on purpose: the node must return before any lookup.
    result = graph.facts_node({"analysis": {
        "route": "numeric", "tickers": ["TSLA"], "metric": None,
    }})

    assert result["facts_payload"] is None


def test_comparison_without_a_known_metric_reports_no_alignment():
    result = graph.facts_node({"analysis": {
        "route": "comparison", "tickers": ["AAPL", "MSFT"], "metric": "growth",
    }})

    payload = result["facts_payload"]
    assert payload["per_company"] == []
    assert "not compared" in payload["alignment_error"]


_FORD_NET_INCOME_FACT = {
    "company": "Ford Motor Co", "ticker": "F", "cik": 37996,
    "metric": "net_income", "value": 2551000000, "unit": "USD",
    "end": "2026-03-31", "form": "10-Q",
    "accession": "0000037996-26-000086",
}


def test_faithful_rounding_with_exact_parenthetical_verifies():
    """The generator is instructed to render one-decimal billions plus the
    exact value; the verifier must accept its own house format."""
    draft = ("Ford Motor Co's net income in its latest 10-Q was $2.6 billion "
             "($2,551,000,000) for the quarter ended March 31, 2026. [F1]")

    assert graph.fact_answer_discrepancies(
        draft, {"F1": dict(_FORD_NET_INCOME_FACT)}) == []


def test_an_unfaithful_rounding_still_fails_verification():
    draft = ("Ford Motor Co's net income in its latest 10-Q was $2.7 billion "
             "($2,551,000,000) for the quarter ended March 31, 2026. [F1]")

    unsupported = graph.fact_answer_discrepancies(
        draft, {"F1": dict(_FORD_NET_INCOME_FACT)})
    assert any("does not match" in item for item in unsupported)


def test_two_metrics_with_their_own_markers_both_verify():
    evidence = {
        "F1": {
            "company": "Ford Motor Co", "ticker": "F", "cik": 37996,
            "metric": "revenue", "value": 43253000000, "unit": "USD",
            "end": "2026-03-31", "form": "10-Q",
            "accession": "0000037996-26-000086",
        },
        "F2": dict(_FORD_NET_INCOME_FACT),
    }
    draft = (
        "Ford Motor Co's revenue for the quarter ended March 31, 2026 was "
        "$43.3 billion ($43,253,000,000). [F1] Ford Motor Co's net income "
        "for the quarter ended March 31, 2026 was $2.6 billion "
        "($2,551,000,000). [F2]"
    )

    assert graph.fact_answer_discrepancies(draft, evidence) == []


class _TwoMetricNumericModel:
    def with_structured_output(self, output_type):
        return self

    def invoke(self, messages):
        return graph.Analysis(
            tickers=["TSLA"], route="numeric", metric=None,
            metrics=["revenue", "net_income", "bogus"],
            period_type="quarter", latest=True,
        )


def test_analyzer_metric_list_is_normalized_and_primary_filled(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _TwoMetricNumericModel()
    )

    result = graph.analyze({
        "standalone_question": "what were the revenue and net income figures",
        "context_ticker": "TSLA",
    })

    assert result["analysis"]["metrics"] == ["revenue", "net_income"]
    assert result["analysis"]["metric"] == "revenue"


def test_empty_web_background_is_visible_not_silent(monkeypatch):
    """When the toggle is on but nothing credible survives, the result says
    so; otherwise the user cannot tell empty from off."""
    import fa.web_enrich

    monkeypatch.setattr(
        fa.web_enrich, "enrich",
        lambda question, answer, company=None, api_key=None,
        movements="", tickers=None, company_names=None: None)
    token = graph.ENRICH_ENABLED.set(True)
    try:
        result = graph.enrich_node({
            "analysis": {"route": "narrative", "tickers": ["GOLD"]},
            "answer": "The filing lists tariff risks. [1]",
            "standalone_question": "what are the risks",
        })
    finally:
        graph.ENRICH_ENABLED.reset(token)

    assert result == {"enrichment": {"text": "", "sources": [], "empty": True}}


def test_web_background_now_serves_numeric_answers(monkeypatch):
    """A verified figure's intent (\"why did it move\") deserves the same
    web context a narrative answer gets."""
    import fa.web_enrich

    monkeypatch.setattr(
        fa.web_enrich, "enrich",
        lambda question, answer, company=None, api_key=None,
        movements="", tickers=None, company_names=None, **kwargs: {
            "text": "context", "sources": []})
    token = graph.ENRICH_ENABLED.set(True)
    try:
        result = graph.enrich_node({
            "analysis": {"route": "numeric", "tickers": ["F"]},
            "answer": "Revenue was $43.3 billion. [F1]",
            "standalone_question": "ford revenue",
        })
    finally:
        graph.ENRICH_ENABLED.reset(token)

    assert result["enrichment"] == {"text": "context", "sources": []}
    # The items shown join the session's memory as a non-spoken history entry.
    assert result["history"] == [{"role": "web", "content": "", "covered": {"urls": [], "web_titles": []}}]


def test_a_closing_offer_does_not_discard_a_verified_answer():
    """Production case: every risk bullet verified; the model's uncited
    follow-up offer must cost itself, not the whole answer."""
    blocks = [{"n": 1, "header": "Item 1A", "text": (
        "Tariffs could increase costs for our products. "
        "Inflation may raise operating expenses.")}]
    draft = (
        "The filing lists these risks:\n\n"
        "- Tariffs could increase costs for our products. [1]\n"
        "- Inflation may raise operating expenses. [1]\n\n"
        "If you want, I can turn these into a shorter plain-English summary."
    )

    result = graph._verify_narrative({
        "draft": draft, "blocks": blocks, "retries": 1,
        "standalone_question": "what are the risks", "analysis": {}})

    assert result["verification_failed"] is False
    assert "Tariffs could increase costs" in result["answer"]
    assert "If you want" not in result["answer"]


def test_nothing_verifiable_still_refuses():
    blocks = [{"n": 1, "header": "Item 1A", "text": "Tariffs could increase costs."}]
    draft = "Everything is going wonderfully with no problems in sight."

    result = graph._verify_narrative({
        "draft": draft, "blocks": blocks, "retries": 1,
        "standalone_question": "what are the risks", "analysis": {}})

    assert result["verification_failed"] is True
    assert result["evidence_unavailable"] is True


def test_an_unsupported_number_sentence_is_dropped_not_fatal():
    blocks = [{"n": 1, "header": "Results",
               "text": "Revenue was $5.0 billion in the quarter."}]
    draft = ("Revenue was $5.0 billion in the quarter. [1]\n\n"
             "Margins reached 99% in the quarter. [1]")

    result = graph._verify_narrative({
        "draft": draft, "blocks": blocks, "retries": 1,
        "standalone_question": "how was the quarter", "analysis": {}})

    assert result["verification_failed"] is False
    assert "$5.0 billion" in result["answer"]
    assert "99%" not in result["answer"]


def test_finance_vocabulary_is_not_investment_advice():
    """This product's users are analysts, traders, and accountants; their
    ordinary filing questions must never trip the advice refusal."""
    for question in [
        "Did Ford sell its stake in Rivian?",
        "What did management forecast for capital expenditures?",
        "How much did GS invest in its platform business?",
        "Which holdings did the filing disclose?",
        "Did margins go up last quarter?",
    ]:
        assert not graph._INVESTMENT_ADVICE_RE.search(question), question


def test_advice_intent_still_refuses():
    for question in [
        "Should I buy Apple before earnings?",
        "Is Tesla worth buying right now?",
        "What's your price target for GS?",
        "Will the stock go up after this filing?",
    ]:
        assert graph._INVESTMENT_ADVICE_RE.search(question), question


def test_management_questions_are_not_person_attribution_requests():
    """MD&A prose IS management's statement; only a named person routes to
    the transcript-attribution refusal."""
    assert not graph._question_requests_person_attribution(
        "What did F's management say about net income?")
    assert graph._question_requests_person_attribution(
        "What did Elon Musk say about Cybertruck deliveries?")


def test_collective_subjects_are_not_named_attribution_claims():
    assert list(_named_attributions_for_test(
        "Management stated that costs declined.")) == []


def _named_attributions_for_test(sentence):
    return graph._named_attributions(sentence)


def test_facts_node_fetches_every_requested_metric(monkeypatch):
    calls = []

    def fake_tool(conn, ticker, metric, period="quarter", n=20):
        calls.append((ticker, metric, n))
        return {"company": "Tesla, Inc.", "ticker": ticker, "cik": 1318605,
                "results": [{"metric": metric, "value": 1, "unit": "USD",
                             "end": "2026-06-30", "cik": 1318605}]}

    monkeypatch.setattr(graph.facts, "financial_metric_tool", fake_tool)
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(
        graph.tier2, "get_tier2_metric", lambda *args, **kwargs: [])

    result = graph.facts_node({"analysis": {
        "route": "numeric", "tickers": ["TSLA"], "metric": "revenue",
        "metrics": ["revenue", "net_income"], "period_type": "quarter",
    }})

    payload = result["facts_payload"]
    assert [call[1] for call in calls] == ["revenue", "net_income"]
    rows = payload["per_company"][0]["results"]
    assert [row["metric"] for row in rows] == ["revenue", "net_income"]
    assert [row["evidence_id"] for row in rows] == ["F1", "F2"]


def test_exact_period_end_is_extracted_without_relying_on_the_model(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _CompanyConnection())
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": "What was AAPL revenue for the quarter ended June 30, 2026?",
        "context_ticker": None,
    })

    assert result["analysis"]["period_end"] == "2026-06-30"


def test_last_quarter_is_deterministic_in_analysis_and_fact_scoping(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _LatestFalseNumericModel()
    )

    result = graph.analyze({
        "standalone_question": "what was the revenue last quarter",
        "context_ticker": "TSLA",
    })
    scoped = graph._scope_fact_results([
        {"end": "2026-06-30", "value": 28_236_000_000},
        {"end": "2026-03-31", "value": 22_496_000_000},
    ], result["analysis"])

    assert (
        result["analysis"]["tickers"],
        result["analysis"]["period_type"],
        result["analysis"]["latest"],
        scoped,
    ) == (
        ["TSLA"],
        "quarter",
        True,
        [{"end": "2026-06-30", "value": 28_236_000_000,
          "fiscal_identities": {}, "fiscal_identity": None,
          "period_label": "Quarter ended 2026-06-30"}],
    )


def test_simple_latest_revenue_overrides_an_out_of_scope_model(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _OutOfScopeDeliveryModel()
    )

    result = graph.analyze({
        "standalone_question": "what was the revenue last quarter",
        "context_ticker": "TSLA",
    })

    assert (
        result["analysis"]["tickers"],
        result["analysis"]["route"],
        result["analysis"]["metric"],
        result["analysis"]["period_type"],
        result["analysis"]["latest"],
    ) == (["TSLA"], "numeric", "revenue", "quarter", True)


def test_vehicle_delivery_breakdown_defaults_to_the_latest_quarter(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _OutOfScopeDeliveryModel()
    )

    result = graph.analyze({
        "standalone_question": (
            "what were the vehcile delivery numbers and can you break them "
            "down by model"
        ),
        "context_ticker": "TSLA",
    })

    assert (
        result["analysis"]["tickers"],
        result["analysis"]["period_type"],
        result["analysis"]["latest"],
        result["analysis"]["forms"],
        result["analysis"]["route"],
        result["analysis"]["search_queries"],
        result["analysis"]["deterministic_delivery_breakdown"],
    ) == (
        ["TSLA"],
        "quarter",
        True,
        ["8-K"],
        "narrative",
        [
            "vehicle deliveries by model",
            "Model 3/Y Other models total deliveries",
        ],
        True,
    )


@pytest.mark.parametrize("question", [
    "Should I buy TSLA based on its vehicle delivery numbers broken down by model?",
    "Will TSLA stock go up based on vehicle deliveries broken down by model?",
    "Ford vehicle delivery numbers broken down by model",
    "What will TSLA vehicle delivery numbers be next quarter, broken down by model?",
    "Estimate TSLA vehicle delivery numbers next quarter by model.",
    "Project TSLA vehicle delivery numbers by model.",
    "What are TSLA vehicle delivery projections by model?",
    "Give TSLA vehicle delivery numbers for Q1 2027 by model.",
    "What are TSLA vehicle delivery numbers next year broken down by model?",
    "Give TSLA vehicle delivery numbers next month by model.",
    "Show TSLA vehicle delivery numbers later this year by model.",
])
def test_delivery_defaults_do_not_revive_out_of_scope_questions(
    monkeypatch, question,
):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _OutOfScopeDeliveryModel()
    )

    result = graph.analyze({
        "standalone_question": question,
        "context_ticker": "TSLA",
    })

    assert (
        result["analysis"]["route"],
        result["analysis"]["deterministic_delivery_breakdown"],
    ) == ("out_of_scope", False)


def test_explicit_earnings_call_question_abstains_before_retrieval(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())
    analyzed = graph.analyze({
        "standalone_question": (
            "Which analyst asked Tesla the toughest question on its latest "
            "earnings call, and how did management respond?"
        ),
        "context_ticker": None,
    })

    result = graph.refuse(analyzed | {
        "standalone_question": (
            "Which analyst asked Tesla the toughest question on its latest "
            "earnings call, and how did management respond?"
        ),
    })

    assert (
        graph._route_after_analyze(analyzed),
        result["outside_corpus_transcript"],
        "call transcripts and Q&A are not included" in result["answer"],
    ) == ("refuse", True, True)


@pytest.mark.parametrize("question", [
    "What did Elon Musk say on the latest call?",
    "What did Elon Musk say during the call?",
    "What was said on Tesla’s investor call?",
    "Summarize Tesla's latest call.",
    "What happened during Tesla's latest call?",
    "Give me the highlights from the recent call.",
])
def test_explicit_call_wording_abstains_before_retrieval(monkeypatch, question):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": question,
        "context_ticker": "TSLA",
    })

    assert (
        result["outside_corpus_transcript"],
        graph._route_after_analyze(result),
    ) == (True, "refuse")


@pytest.mark.parametrize("question", [
    "What did Elon Musk say in the latest earnings?",
    "What does Tesla disclose about its latest margin call?",
    "What are the latest call provisions on Tesla's convertible notes?",
    "What recent call-option risks does Tesla disclose?",
    "Summarize the latest call provisions on Tesla's notes.",
    "Give me highlights of recent call-option risks.",
])
def test_non_transcript_call_language_stays_in_filing_scope(question):
    assert graph._question_requests_call_transcript(question) is False


def test_ambiguous_latest_earnings_question_still_retrieves_sec_materials(
    monkeypatch,
):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(graph, "_model", lambda fast=False: _StructuredModel())

    result = graph.analyze({
        "standalone_question": (
            "What did Elon Musk say about Cybertruck deliveries in the latest "
            "earnings?"
        ),
        "context_ticker": "TSLA",
        "outside_corpus_transcript": True,
        "evidence_unavailable": True,
    })

    assert (
        result["outside_corpus_transcript"],
        result["evidence_unavailable"],
        result["analysis"]["forms"],
        graph._route_after_analyze(result),
    ) == (False, False, ["8-K"], "retrieve")


@pytest.mark.parametrize(
    ("question", "expected_latest", "expected_forms"),
    [
        (
            "what did elon musk say about tsla deliveries for cyber truck in "
            "thelast earnings",
            True,
            ["8-K"],
        ),
        (
            "what did Elon Musk say about Cybertruck deliveries in earnings",
            False,
            [],
        ),
    ],
)
def test_latest_earnings_wording_deterministically_controls_latest_scope(
    monkeypatch,
    question,
    expected_latest,
    expected_forms,
):
    monkeypatch.setattr(graph.db, "connect", _TeslaCompanyConnection)
    monkeypatch.setattr(
        graph, "_model", lambda fast=False: _LatestFalseNarrativeModel()
    )

    result = graph.analyze({
        "standalone_question": question,
        "context_ticker": "TSLA",
    })

    assert (
        result["analysis"]["latest"],
        result["analysis"]["forms"],
    ) == (expected_latest, expected_forms)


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
    monkeypatch.setattr(graph.fiscal_identity, "load_identities", lambda conn, cik: {})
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
        "fiscal_year_end_month": None,
        "fiscal_identities": {},
        "fiscal_identity": None,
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
        # The public link now deep-links to the passage with a text fragment.
        "source_url": "https://www.sec.gov/Archives/edgar/data/320193/source.htm"
                      "#:~:text=Supply%20constraints%20could%20increase%20component%20costs.",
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
