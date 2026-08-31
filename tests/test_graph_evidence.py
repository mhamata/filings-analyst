from datetime import date
from types import SimpleNamespace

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
