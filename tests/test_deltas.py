"""What changed between two filings: headings split from the section text,
set against each other by word overlap, and handed to the generator with
the blocks that carry them."""
from __future__ import annotations

from fa import deltas, graph

LATEST = [{"id": 11, "ordinal": 1, "header": "Apple Inc. | 10-K (period ended 2025-09-27, FY2025) | 1A", "url": "u1",
           "content": ("Apple Inc. | 2025 Form 10-K | 8\n\n"
                       "The Company's business depends significantly on global and regional economic conditions.\n\n"
                       "Adverse macroeconomic conditions can materially affect demand for the Company's products.\n\n"
                       "New tariffs and trade restrictions could increase the Company's costs and reduce demand.\n\n"
                       "Details of the tariff exposure follow in several paragraphs of explanation that run long.")},
          {"id": 12, "ordinal": 2, "header": "Apple Inc. | 10-K (period ended 2025-09-27, FY2025) | 1A", "url": "u1",
           "content": ("The Company's use of artificial intelligence could expose it to legal and reputational harm.\n\n"
                       "Some risk headings | are in tables | and skipped.")}]
PRIOR = [{"id": 21, "ordinal": 1, "header": "Apple Inc. | 10-K (period ended 2024-09-28, FY2024) | 1A", "url": "u0",
          "content": ("The Company's business depends significantly on global and regional economic conditions.\n\n"
                      "Adverse macroeconomic conditions can materially affect demand for the Company's products.\n\n"
                      "The Company is exposed to risks from tariffs, which could increase costs.\n\n"
                      "Item 1A. Risk Factors\n\n"
                      "The Company's retail stores may underperform expectations in some markets.")}]


def test_headings_are_single_sentence_paragraphs_without_tables_or_page_headers():
    found = deltas.headings_of(LATEST, "A")
    texts = [h.text for h in found]
    assert "The Company's business depends significantly on global and regional economic conditions." in texts
    assert not any("|" in text for text in texts)
    assert not any(text.startswith("Apple Inc.") for text in texts)
    assert all(h.chunk_id in (11, 12) for h in found)


def test_compare_finds_new_removed_reworded_and_kept():
    latest, prior = deltas.headings_of(LATEST, "A"), deltas.headings_of(PRIOR, "B")
    new, removed, reworded, kept = deltas.compare(latest, prior)
    assert kept == 2
    assert any("artificial intelligence" in h.text for h in new)
    assert any("retail stores" in h.text for h in removed)
    assert any("tariff" in old.text.lower() and "tariff" in now.text.lower() for old, now, _s in reworded) or any(
        "tariff" in h.text.lower() for h in new)


def test_the_summary_cites_the_blocks_that_carry_each_change(monkeypatch):
    class _Conn:
        def close(self):
            return None

    monkeypatch.setattr(deltas.db, "connect", lambda: _Conn())
    monkeypatch.setattr(deltas, "latest_filings", lambda conn, cik, form, count=2: [("A", "2025-09-27"), ("B", "2024-09-28")])
    monkeypatch.setattr(deltas, "section_chunks", lambda conn, accession, labels: LATEST if accession == "A" else PRIOR)
    found = deltas.detect(320193, ["1A"])
    assert found is not None and found.latest_accession == "A" and found.prior_accession == "B"
    summary = found.summary()
    assert summary.startswith("CHANGES DETECTED")
    assert 'NEW: "The Company\'s use of artificial intelligence' in summary
    assert "REMOVED:" in summary and "[" in summary
    assert all(block["chunk_ids"] for block in found.blocks)
    labels = {block["header"].split("|")[-1].strip() for block in found.blocks}
    assert "new in the latest filing" in labels and "present in the prior filing only" in labels


def test_change_questions_are_recognised_and_routed_to_prose():
    for question in ("What changed in Apple's risk factors this year?",
                     "Which new risks did Robinhood add to its latest 10-K compared with last year?",
                     "How has Tesla's MD&A language evolved since last year?"):
        assert deltas.is_change_question(question), question
        assert graph.question_type(question) == "filing_changes"
    assert not deltas.is_change_question("What are the main risk factors Robinhood lists in its latest 10-K?")
    assert deltas.sections_for("How has the MD&A changed?") == ["7"]
    assert deltas.sections_for("What changed in the risk factors?") == ["1A"]


def test_retrieve_uses_the_diff_blocks_and_generate_sees_the_changes(monkeypatch):
    blocks = [{"n": 1, "accession": "A", "header": "Apple Inc. | new in the latest filing", "text": "New risk text.",
               "chunk_ids": [11], "url": "u1", "truncated": False}]
    found = deltas.Deltas("A", "B", ["1A"], [deltas.Heading("New risk text.", "new risk text.", 11, "A")], [], [], 5, 6, 5, blocks)
    monkeypatch.setattr(graph.deltas, "detect", lambda cik, sections, form="10-K": found)
    monkeypatch.setattr(graph, "_resolve_filing_accessions", lambda analysis: None)
    monkeypatch.setattr(graph, "_enrich_narrative_blocks", lambda blocks: blocks)
    out = graph.retrieve({"analysis": {"ciks": [320193], "tickers": ["AAPL"], "compare_filings": {"form": "10-K", "sections": ["1A"]},
                                       "target_sections": ["1A"], "search_queries": []},
                         "standalone_question": "What changed in Apple's risk factors this year?"})
    assert out["blocks"][0]["header"].endswith("new in the latest filing")
    assert out["deltas"].startswith("CHANGES DETECTED") and out["selected_accessions"] == ["A", "B"]
    captured = {}

    class Model:
        def bind(self, **kwargs):
            return self

        def invoke(self, messages):
            captured["user"] = messages[1]["content"]
            return type("R", (), {"content": "Apple added a risk about artificial intelligence. [1]"})()

    monkeypatch.setattr(graph, "_model", lambda fast=False, output_tokens=None, timeout=None: Model())
    graph.generate({"analysis": {"route": "narrative", "tickers": ["AAPL"]}, "blocks": out["blocks"], "deltas": out["deltas"],
                    "standalone_question": "What changed in Apple's risk factors this year?", "history": [],
                    "retries": 0, "draft_quotes": {}, "draft_figures": {}})
    assert "CHANGES DETECTED" in captured["user"] and 'NEW: "New risk text."' in captured["user"]
