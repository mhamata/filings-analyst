"""Narrative anchor validation is offline and database-scoped."""
from __future__ import annotations

import os

import pytest

from eval.anchors import resolve_anchor, validate_narrative_anchors
from eval.datasets import load_golden_sets


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class _Connection:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, query, params):
        self.calls.append((query, params))
        return _Result(self.rows)


def _record(**overrides):
    row = {
        "id": "nar-101",
        "anchor": "narrow phrase",
        "anchor_ticker": "AAPL",
        "anchor_section": "PI-2",
        "anchor_accession": "0000320193-26-000020",
        "forms": ["10-Q"],
    }
    row.update(overrides)
    return row


def test_resolver_applies_ticker_form_section_and_accession_scope():
    connection = _Connection([
        (45, "0000320193-26-000020", "10-Q", "PI-2"),
    ])

    ids = resolve_anchor(
        "narrow phrase", "AAPL", "PI-2", forms=["10-Q"],
        accession="0000320193-26-000020", connection=connection)

    assert ids == [45]
    query, params = connection.calls[0]
    assert "k.form = any(%s)" in query
    assert "k.accession = %s" in query
    assert params == [
        "%narrow phrase%", "AAPL", "PI-2", ["10-Q"],
        "0000320193-26-000020",
    ]


def test_validation_reports_an_anchor_that_resolves_to_zero_chunks():
    results = validate_narrative_anchors(
        [_record()], connection=_Connection([]))

    assert results[0]["ok"] is False
    assert results[0]["issue"] == "anchor resolved to zero chunks"


def test_accession_scoped_anchor_must_remain_narrow():
    rows = [
        (identifier, "0000320193-26-000020", "10-Q", "PI-2")
        for identifier in range(1, 7)
    ]

    results = validate_narrative_anchors(
        [_record()], connection=_Connection(rows))

    assert results[0]["ok"] is False
    assert "hard maximum is 3" in results[0]["issue"]


def test_three_matches_fail_the_two_chunk_release_target():
    rows = [
        (identifier, "0000320193-26-000020", "10-Q", "PI-2")
        for identifier in range(1, 4)
    ]

    results = validate_narrative_anchors(
        [_record()], connection=_Connection(rows))

    assert results[0]["ok"] is False
    assert "release target is at most 2" in results[0]["issue"]


@pytest.mark.integration
@pytest.mark.skipif(
    os.environ.get("RUN_CORPUS_ANCHOR_TESTS") != "1",
    reason="set RUN_CORPUS_ANCHOR_TESTS=1 to validate the configured corpus",
)
def test_checked_in_narrative_anchors_resolve_against_configured_corpus():
    results = validate_narrative_anchors(load_golden_sets().narrative)

    assert all(result["ok"] for result in results)
