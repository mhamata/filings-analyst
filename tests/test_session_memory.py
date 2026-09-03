"""A session's earlier turns become a digest the writer hears: what was
cited, what was said, what the web card showed."""
from __future__ import annotations

from fa import session_memory as memory

ANSWER = ("Headline:\nRobinhood's balance sheet is solid but less cushioned. [D237]\n\n"
          "Can it meet near-term obligations?:\nThe current ratio was 1.22 times in Q2 2026. [D237] "
          "Management says its main liquidity sources are operating cash flow and cash balances. [1]\n\n"
          "What the filings flag:\n- Share repurchases can reduce liquidity. [2]\n- Rate swings could weaken cash flow. [4]")
BLOCKS = [{"n": 1, "accession": "A", "section": "7", "text": "liquidity sources are operating cash flow"},
          {"n": 2, "accession": "A", "section": "1A", "text": "repurchases reduce cash"},
          {"n": 4, "accession": "A", "section": "1A", "text": "interest rates"},
          {"n": 9, "accession": "B", "section": "7", "text": "not cited"}]
PAYLOAD = {"per_company": [{"results": [{"evidence_id": "F8", "metric": "revenue", "period_label": "Q2 2026"}]}],
           "derived": [{"evidence_id": "D237", "key": "current_ratio", "period_label": "Q2 2026"}]}
REPORT = {"frame": {"key": "balance_sheet"}, "findings": [{"key": "liquidity"}, {"key": "cash_generation"}]}


def test_a_digest_records_facts_passages_flags_headings_and_sentences():
    covered = memory.digest(ANSWER, BLOCKS, PAYLOAD, REPORT, {"tickers": ["HOOD"], "route": "analysis"})
    assert covered["facts"] == ["derived:current_ratio@Q2 2026"]
    assert len(covered["passages"]) == 3 and all(p.startswith("A#") for p in covered["passages"])
    assert len(covered["flags"]) == 2 and all("#1A#" in f for f in covered["flags"])
    assert covered["headings"] == ["Headline", "Can it meet near-term obligations?", "What the filings flag"]
    assert covered["frame"] == "balance_sheet" and covered["findings"] == ["liquidity", "cash_generation"]
    assert any("current ratio was 1.22 times" in s for s in covered["sentences"])
    assert covered["report"] is True and covered["tickers"] == ["HOOD"]


def test_merge_folds_turns_and_keeps_web_items():
    first = memory.digest(ANSWER, BLOCKS, PAYLOAD, REPORT, {"tickers": ["HOOD"], "route": "analysis"})
    web = memory.web_digest({"sources": [{"url": "https://www.finra.org/x", "title": "FINRA fines Robinhood"}]})
    history = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a", "covered": first},
               {"role": "web", "content": "", "covered": web}]
    merged = memory.merge(history)
    assert merged["turns"] == 1 and merged["report_tickers"] == ["HOOD"] and merged["frames"] == ["balance_sheet"]
    assert merged["urls"] == ["https://www.finra.org/x"] and merged["web_titles"] == ["FINRA fines Robinhood"]
    assert "derived:current_ratio@Q2 2026" in merged["facts"]


def test_repeated_finds_restated_sentences_and_ignores_new_ones():
    covered = memory.merge([{"role": "assistant", "content": "a",
                             "covered": memory.digest(ANSWER, BLOCKS, PAYLOAD, REPORT, {"tickers": ["HOOD"]})}])
    draft = ("Management says its main liquidity sources are operating cash flow and cash balances. [3] "
             "Operating cash flow fell because customer balances moved into segregated accounts. [5]")
    hits = memory.repeated(draft, covered)
    assert len(hits) == 1 and hits[0][0].startswith("management says its main liquidity sources")
    assert hits[0][1] >= 0.8


def test_the_already_said_block_lists_recent_sentences_and_web_titles():
    covered = memory.merge([
        {"role": "assistant", "content": "a",
         "covered": memory.digest(ANSWER, BLOCKS, PAYLOAD, REPORT, {"tickers": ["HOOD"]})},
        {"role": "web", "content": "", "covered": memory.web_digest(
            {"sources": [{"url": "https://sec.gov/x", "title": "SEC penalties"}]})}])
    block = memory.already_said_block(covered)
    assert block.startswith("ALREADY SAID IN THIS CONVERSATION")
    assert "current ratio was 1.22 times" in block and "SEC penalties" in block
    assert memory.already_said_block(memory.merge([])) == ""


def test_similarity_is_jaccard_over_content_words():
    assert memory.similarity("revenue grew 16.4% in q3 2026", "revenue grew 16.4% in q3 2026") == 1.0
    assert memory.similarity("revenue grew 16.4% in q3 2026", "net income fell in q3 2025") < 0.5
