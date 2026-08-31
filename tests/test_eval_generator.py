"""Numeric golden generation is deterministic and cannot duplicate cases."""
from __future__ import annotations

import random
from datetime import date

from eval import build_numeric_golden


class _QueryResult:
    def fetchall(self):
        return [(320193, "AAPL", "Apple Inc.")]


class _Connection:
    def __init__(self):
        self.closed = False

    def execute(self, _query):
        return _QueryResult()

    def close(self):
        self.closed = True


def _fact(end_date: date, accession: str) -> dict:
    return {
        "start_date": date(end_date.year, max(1, end_date.month - 2), 1),
        "end_date": end_date,
        "accession": accession,
        "val": 100_000_000,
        "unit": "USD",
        "derived": False,
    }


def _install_fake_source(monkeypatch):
    latest = _fact(date(2026, 6, 30), "0000320193-26-000020")
    older = _fact(date(2026, 3, 31), "0000320193-26-000013")
    rows = [latest, dict(latest), older]
    periods = []

    monkeypatch.setattr(build_numeric_golden, "NAMES", {"revenue": "revenue"})
    monkeypatch.setattr(build_numeric_golden, "connect", _Connection)

    def fake_get_metric(_connection, _cik, _metric, *, period, n):
        periods.append((period, n))
        return rows

    monkeypatch.setattr(build_numeric_golden.facts, "get_metric", fake_get_metric)
    return periods


def test_generator_deduplicates_source_rows_and_emits_unique_cases(monkeypatch):
    periods = _install_fake_source(monkeypatch)

    rows = build_numeric_golden.build(seed=19)

    assert len(rows) == 2
    assert len({row["id"] for row in rows}) == 2
    assert len({row["question"].casefold() for row in rows}) == 2
    signatures = {
        (row["question"], row["expected_accession"], row["period_end"])
        for row in rows
    }
    assert len(signatures) == 2
    assert periods == [("quarter", 6)]


def test_generator_is_repeatable_without_mutating_global_random_state(monkeypatch):
    _install_fake_source(monkeypatch)
    random.seed(917)
    original_state = random.getstate()

    first = build_numeric_golden.build(seed=23)
    second = build_numeric_golden.build(seed=23)

    assert first == second
    assert random.getstate() == original_state
