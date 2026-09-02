"""Structured drafting: JSON sentences render to cited prose, and verbatim
quotes are a second, checkable path to support a figure."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

from fa import graph

BLOCK = {
    "n": 2, "accession": "0000320193-25-000073", "cik": 320193,
    "ticker": "AAPL", "company": "Apple Inc.", "form": "10-Q",
    "period_end": "2025-06-28", "fiscal_year_end_month": 9,
    "header": "Apple Inc. | 10-Q (period ended 2025-06-28) | Item 2: MD&A",
    "text": (
        "Services net sales were $27.4 billion and Products net sales were "
        "$66.6 billion in the third quarter of 2025.\n"
        "Services | 27,421 | 24,213 | 13%\n"
        "The Company had approximately 164,000 full-time equivalent employees "
        "as of September 27, 2025."
    ),
}


# --------------------------------------------------------------- rendering --

def test_json_sentences_render_to_cited_prose_and_keep_their_quotes():
    content = json.dumps({"sentences": [
        {"text": "Services net sales were $27.4 billion in the third quarter of 2025.",
         "citations": [2],
         "quotes": [{"block": 2, "span": "Services | 27,421 | 24,213"}]},
        {"text": "Risks the filing lists:", "citations": []},
        {"text": "- Tariffs could raise costs. [2]", "citations": [2]},
        {"text": "- Demand may soften.", "citations": ["[2]"]},
    ]})

    prose, quotes = graph._parse_structured_draft(content)

    assert prose == (
        "Services net sales were $27.4 billion in the third quarter of 2025. [2]\n\n"
        "Risks the filing lists:\n"
        "- Tariffs could raise costs. [2]\n"
        "- Demand may soften. [2]")
    assert list(quotes.values()) == [[{"block": 2, "span": "Services | 27,421 | 24,213"}]]


def test_fenced_json_and_fact_citations_are_handled():
    content = "```json\n" + json.dumps({"sentences": [
        {"text": "Apple's revenue for the quarter ended June 28, 2025 was $94.0 billion.",
         "citations": ["F1"]}]}) + "\n```"

    prose, quotes = graph._parse_structured_draft(content)

    assert prose.endswith("$94.0 billion. [F1]")
    assert quotes == {}


def test_non_json_content_falls_back_to_prose():
    assert graph._parse_structured_draft("Revenue was $94.0 billion. [F1]") is None
    assert graph._parse_structured_draft('{"sentences": []}') is None
    assert graph._parse_structured_draft('{"answer": "x"}') is None


class _JsonModel:
    def __init__(self, content):
        self.content = content
        self.bound = None

    def bind(self, **kwargs):
        self.bound = kwargs
        return self

    def invoke(self, messages):
        self.messages = messages
        return SimpleNamespace(content=self.content)


def test_generate_asks_for_json_and_returns_prose_with_quotes(monkeypatch):
    model = _JsonModel(json.dumps({"sentences": [
        {"text": "Services net sales were $27.4 billion. [2]", "citations": [2],
         "quotes": [{"block": 2, "span": "Services | 27,421"}]}]}))
    monkeypatch.setattr(graph, "_model", lambda fast=False: model)
    monkeypatch.setattr(graph, "settings", replace(graph.settings, structured_generation=True))

    result = graph.generate({
        "standalone_question": "Services revenue?", "analysis": {},
        "facts_payload": None, "blocks": [BLOCK]})

    assert model.bound == {"response_format": {"type": "json_object"}}
    assert "JSON" in model.messages[0]["content"]
    assert "Verification contract" in model.messages[0]["content"]
    assert result["draft"] == "Services net sales were $27.4 billion. [2]"
    assert result["draft_quotes"]


def test_generate_without_structured_mode_returns_plain_prose(monkeypatch):
    model = _JsonModel("Services net sales were $27.4 billion. [2]")
    monkeypatch.setattr(graph, "_model", lambda fast=False: model)
    monkeypatch.setattr(graph, "settings", replace(graph.settings, structured_generation=False))

    result = graph.generate({
        "standalone_question": "Services revenue?", "analysis": {},
        "facts_payload": None, "blocks": [BLOCK]})

    assert model.bound is None
    assert "JSON" not in model.messages[0]["content"]
    assert result == {"draft": "Services net sales were $27.4 billion. [2]", "draft_quotes": {}, "draft_figures": {}}


def test_prompt_facts_drop_plumbing_fields():
    payload = {"metric": "revenue", "period": "quarter", "frame": None, "per_company": [{
        "company": "Apple Inc.", "ticker": "AAPL", "cik": 320193, "results": [{
            "evidence_id": "F1", "metric": "revenue", "value": 94036000000, "unit": "USD",
            "end": "2025-06-28", "accession": "0000320193-25-000073", "form": "10-Q",
            "source": {"cik": 320193}, "derivation_sources": [], "primary_doc": "aapl.htm",
            "taxonomy": "us-gaap", "cik": 320193, "ticker": "AAPL", "company": "Apple Inc.",
            "tier": 1, "derived": False}]}]}

    slim = graph._facts_for_prompt(payload)
    result = slim["per_company"][0]["results"][0]

    assert result["evidence_id"] == "F1" and result["value"] == 94036000000
    for field in ("source", "derivation_sources", "primary_doc", "taxonomy", "cik"):
        assert field not in result


# ------------------------------------------------------------ quote support --

def _verify(draft: str, quotes: dict, blocks=None):
    return graph._verify_narrative({
        "draft": draft, "draft_quotes": quotes, "blocks": blocks or [BLOCK],
        "retries": 1, "standalone_question": "How did Services do?", "analysis": {},
    })


def test_a_verbatim_quote_supports_a_figure_the_clause_split_cannot():
    """The passage states two different metrics in one clause, which the
    automatic clause check skips as ambiguous; the model's verbatim sub-span
    carries one metric and supports the figure."""
    block = dict(BLOCK, text=(
        "Revenue was $94.0 billion and operating income was $28.2 billion in the "
        "third quarter of 2025."))
    draft = "Apple's revenue was $94.0 billion in the third quarter of 2025. [2]"

    without = _verify(draft, {}, [block])
    with_quote = _verify(draft, {graph._sentence_key(draft): [
        {"block": 2, "span": "Revenue was $94.0 billion"}]}, [block])

    assert "$94.0 billion" not in without["answer"]
    assert with_quote["verification_failed"] is False
    assert "$94.0 billion" in with_quote["answer"]


def test_one_metric_named_twice_in_a_clause_is_supported_directly():
    draft = "Services net sales were $27.4 billion in the third quarter of 2025. [2]"

    result = _verify(draft, {})

    assert result["verification_failed"] is False
    assert "$27.4 billion" in result["answer"]


def test_a_quote_cannot_relabel_the_figure_it_contains():
    draft = "Products net sales were $27.4 billion in the third quarter of 2025. [2]"

    result = _verify(draft, {graph._sentence_key(draft): [
        {"block": 2, "span": "Services net sales were $27.4 billion"}]})

    assert "$27.4 billion" not in result["answer"]


def test_a_fabricated_quote_fails_the_sentence():
    draft = "Apple has about 164,000 employees. [2]"

    result = _verify(draft, {graph._sentence_key(draft): [
        {"block": 2, "span": "Apple employs 164,000 people worldwide"}]})

    assert "164,000" not in result["answer"]


def test_quotes_apply_to_counts_too():
    draft = "Apple has about 164,000 employees. [2]"

    result = _verify(draft, {graph._sentence_key(draft): [
        {"block": 2, "span": "approximately 164,000 full-time equivalent employees"}]})

    assert result["verification_failed"] is False
    assert "164,000" in result["answer"]


def test_quote_must_come_from_the_cited_block():
    """A quote declared for a block the sentence does not cite is a marker
    mistake. When the quoted block supports the whole sentence, the sentence
    is re-cited to it; when no block does, the sentence is removed."""
    other = dict(BLOCK, n=3)
    draft = "Services net sales were $27.4 billion in the third quarter of 2025. [3]"

    result = _verify(draft, {graph._sentence_key(draft): [
        {"block": 2, "span": "Services | 27,421 | 24,213 | 13%"}]}, [BLOCK, other])

    assert result["answer"].endswith("[2]") and result.get("citations_repaired") == 1

    unrelated = dict(BLOCK, n=3, text="Nothing about Services here.")
    result = _verify(draft, {graph._sentence_key(draft): [
        {"block": 4, "span": "Services | 27,421 | 24,213 | 13%"}]}, [unrelated])

    assert "$27.4 billion" not in result["answer"]
