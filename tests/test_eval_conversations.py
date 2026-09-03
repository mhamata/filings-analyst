"""Multi-turn conversations are a golden set of their own, asked under one
session id and graded turn by turn on type, compact follow-ups, focus,
novelty against earlier answers, web-card novelty, and being answered."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval import run_experiments
from eval.conversation_grader import grade_conversation, grade_turn
from eval.datasets import DatasetValidationError, load_golden_sets, load_jsonl

REPORT_TURN = {"answer": "Headline:\nRobinhood holds more cash than debt. [D1]\n\nCan it cover its debt?:\n"
                         "Cash and investments were $5.4 billion at the end of Q2 2026. [D1] Management says liquidity "
                         "sources are sufficient for twelve months. [1]",
               "route": "analysis", "report": {"frame": {"key": "balance_sheet"}, "compact": False},
               "enrichment": {"sources": [{"url": "https://finra.org/a"}]}}
BRIDGE_TURN = {"answer": "Headline:\nOperating cash flow fell because customer balances moved. [D9]\n\nWhat moved it:\n"
                         "Operating cash flow fell $2.8 billion from Q2 2025 to Q2 2026. [D9] Securities borrowed took "
                         "$1.1 billion from the change. [D10]\n\nWhat the filing says:\nThe 10-Q attributes the move to "
                         "customer activity. [2]",
               "route": "analysis",
               "report": {"frame": {"key": "explain_change"}, "compact": True, "change": {"line": "operating_cash_flow"}},
               "enrichment": {"sources": [{"url": "https://reuters.com/b"}]}}
GOLDEN = {"id": "conv-x", "tickers": ["HOOD"], "turns": [
    {"question": "how strong is the balance sheet", "expected_type": "analysis", "expected_frame": "balance_sheet"},
    {"question": "why did operating cash flow drop", "expected_type": "explain_change", "focus_line": "operating_cash_flow"}]}


def test_the_conversation_set_loads_with_three_turn_conversations():
    golden = load_golden_sets()
    assert len(golden.conversations) == 6
    assert all(len(row["turns"]) == 3 for row in golden.conversations)
    assert {row["tickers"][0] for row in golden.conversations} == {"HOOD", "AAPL", "AMZN", "MSFT", "NVDA", "TSLA"}
    assert sum(1 for row in golden.conversations for t in row["turns"] if t["expected_type"] == "explain_change") == 6
    assert "golden_conversations.jsonl" in golden.hashes
    assert len(load_golden_sets(quick=True).conversations) == 3


def test_conversation_rows_fail_closed_on_bad_turns(tmp_path: Path):
    path = tmp_path / "golden_conversations.jsonl"
    bad = {"id": "c", "kind": "conversations", "tickers": ["AAPL"], "tags": ["x"], "difficulty": "easy",
           "turns": [{"question": "one", "expected_type": "narrative"}]}
    path.write_text(json.dumps(bad) + "\n")
    with pytest.raises(DatasetValidationError, match="at least two turns"):
        load_jsonl(path, kind="conversations")
    bad["turns"].append({"question": "two", "expected_type": "poetry"})
    path.write_text(json.dumps(bad) + "\n")
    with pytest.raises(DatasetValidationError, match="expected_type"):
        load_jsonl(path, kind="conversations")


def test_a_focused_novel_follow_up_passes_every_check():
    grade = grade_conversation([REPORT_TURN, BRIDGE_TURN], GOLDEN)
    assert grade["passed"] is True and grade["failed_turns"] == []
    assert [t["kind"] for t in grade["turns"]] == ["analysis", "explain_change"]
    assert grade["turns"][1]["repeat_share"] == 0.0


def test_restatement_full_report_and_repeated_web_items_are_named():
    restated = dict(BRIDGE_TURN, answer=REPORT_TURN["answer"] + "\nOperating cash flow fell. [D9]",
                    report={"frame": {"key": "balance_sheet"}, "compact": False},
                    enrichment={"sources": [{"url": "https://finra.org/a"}]})
    grade = grade_conversation([REPORT_TURN, restated], GOLDEN)
    assert grade["passed"] is False
    failed = set(grade["failed_turns"][0]["failed_checks"])
    assert {"type", "compact", "novelty", "web_novelty"} <= failed
    long_bridge = dict(BRIDGE_TURN, answer=BRIDGE_TURN["answer"] + " " + " ".join(["More words here."] * 200))
    grade = grade_conversation([REPORT_TURN, long_bridge], GOLDEN)
    assert "focused" in grade["failed_turns"][0]["failed_checks"]


def test_a_first_report_needs_no_compact_card_but_a_second_does():
    first = grade_turn(REPORT_TURN, GOLDEN["turns"][0], [], set(), 1, prior_report=False)
    assert first["compact"] is True
    second = grade_turn(dict(REPORT_TURN, enrichment=None), GOLDEN["turns"][0], [], set(), 2, prior_report=True)
    assert second["compact"] is False


def test_conversation_row_asks_turns_under_one_session_and_aggregates():
    sessions = []

    def answer(question, **kwargs):
        sessions.append(kwargs.get("session_id"))
        return dict(BRIDGE_TURN if "why" in question else REPORT_TURN, latency_ms=10, cost_usd=0.01)

    row = run_experiments.conversation_row("pipeline_graph", answer, [GOLDEN, dict(GOLDEN, id="conv-y")], run_tag="t")
    assert row["kind"] == "conversations" and row["n"] == 2 and row["turns"] == 4
    assert row["conversation_acc"] == "2/2" and row["type_ok"] == "4/4" and row["novelty_ok"] == "4/4"
    assert len(set(sessions[:2])) == 1 and len(set(sessions[2:])) == 1 and sessions[0] != sessions[2]
    assert row["total_cost_usd"] == 0.04 and row["conversation_failures"] == []
