"""Eval grading reads the graph's outcome codes and handles relative rows."""
from __future__ import annotations

import json
from types import SimpleNamespace

from eval import retrieval_eval, run_experiments


def test_relative_wording_marks_a_row_unpinned_unless_it_says_otherwise():
    assert run_experiments.is_pinned({"question": "What was Apple's revenue for the quarter ended June 28, 2025?"})
    assert not run_experiments.is_pinned({"question": "What is TSLA's most recent quarterly R&D expense?"})
    assert not run_experiments.is_pinned({"question": "Why did Services gross margin change in the latest quarter?"})
    assert run_experiments.is_pinned({"question": "latest quarter revenue?", "pinned": True})
    assert not run_experiments.is_pinned({"question": "revenue in Q3 2025?", "pinned": False})


def test_non_answer_kinds_come_from_outcome_codes():
    assert run_experiments.non_answer_kind({"route": "out_of_scope"}) == "policy"
    assert run_experiments.non_answer_kind({"route": "narrative", "error_code": "verification_failed"}) == "evidence"
    assert run_experiments.non_answer_kind({"route": "narrative", "outside_corpus_transcript": True}) == "evidence"
    assert run_experiments.non_answer_kind({"route": "error"}) == "error"
    assert run_experiments.non_answer_kind({"route": "numeric", "error_code": None,
                                            "answer": "The filing does not disclose it."}) is None


def test_mean_ignores_missing_judge_values():
    assert run_experiments._mean([0.5, None, 1.0]) == 0.75
    assert run_experiments._mean([None]) is None


def test_parent_window_metrics():
    blocks = [
        {"chunk_ids": [1, 2], "text": "word " * 100},
        {"chunk_ids": [7, 8], "text": "word " * 50},
    ]

    assert retrieval_eval.parent_window_hit(blocks, {8}) is True
    assert retrieval_eval.parent_window_hit(blocks, {99}) is False
    assert retrieval_eval.tokens_before_relevant(blocks, {1}) == 0
    assert retrieval_eval.tokens_before_relevant(blocks, {8}) > 0
    assert retrieval_eval.tokens_before_relevant(blocks, {99}) is None
    objects = [SimpleNamespace(chunk_ids=[3], text="x")]
    assert retrieval_eval.parent_window_hit(objects, {3}) is True


def test_analysis_fixtures_round_trip(tmp_path):
    path = tmp_path / "fixtures.jsonl"
    row = {"id": "nar-001", "question": "Why did margins change?", "tickers": ["AAPL"]}
    key = retrieval_eval.question_key(row)
    retrieval_eval.save_analysis_fixture(key, row["question"], {"route": "narrative"}, path)

    fixtures = retrieval_eval.load_analysis_fixtures(path)

    assert fixtures == {key: {"route": "narrative"}}
    assert retrieval_eval.analysis_for(row, fixtures, path=path) == {"route": "narrative"}
    assert retrieval_eval.question_key(dict(row, question="Why  did margins change?")) == key
    record = json.loads(path.read_text().splitlines()[0])
    assert record["question"] == row["question"]
