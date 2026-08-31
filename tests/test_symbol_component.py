"""The typeahead component's data file and its mirrored ranking rules."""
import json
import os
import re
from pathlib import Path

from ui import search
from ui.data import write_symbol_file

COMPONENT = Path(__file__).parent.parent / "ui" / "symsearch_component" / "index.html"


def test_writes_compact_ticker_rows(tmp_path):
    target = tmp_path / "tickers.json"
    write_symbol_file(target, {"AAPL": {"name": "Apple Inc.", "cik": 320193},
                               "NVDA": {"name": "NVIDIA CORP", "cik": 1045810}})
    rows = json.loads(target.read_text(encoding="utf-8"))
    assert rows == [["AAPL", "Apple Inc."], ["NVDA", "NVIDIA CORP"]]


def test_write_replaces_previous_file(tmp_path):
    target = tmp_path / "tickers.json"
    write_symbol_file(target, {"AAPL": {"name": "Apple Inc."}})
    write_symbol_file(target, {"NVDA": {"name": "NVIDIA CORP"}})
    assert json.loads(target.read_text(encoding="utf-8")) == [["NVDA", "NVIDIA CORP"]]
    assert [entry.name for entry in tmp_path.iterdir()] == ["tickers.json"]


def test_interleaved_refreshes_both_replace_without_losing_a_file(
    tmp_path, monkeypatch,
):
    """Two sessions refresh an expired file at once: the second finishes its
    whole write between the first's temp write and rename. A shared .tmp name
    let the second rename steal the first's file (FileNotFoundError, seen in
    server logs); per-writer names keep both renames valid, last writer wins."""
    target = tmp_path / "tickers.json"
    original_replace = os.replace
    overlapped = []

    def replace_with_overlap(source, destination):
        if not overlapped:
            overlapped.append(source)
            write_symbol_file(target, {"NVDA": {"name": "NVIDIA CORP"}})
        return original_replace(source, destination)

    monkeypatch.setattr(os, "replace", replace_with_overlap)
    write_symbol_file(target, {"AAPL": {"name": "Apple Inc."}})

    assert json.loads(target.read_text(encoding="utf-8")) == [["AAPL", "Apple Inc."]]
    assert [entry.name for entry in tmp_path.iterdir()] == ["tickers.json"]


def test_javascript_mirror_uses_the_same_scores():
    """The component ranks client-side with a JS copy of ui/search.py; this
    pins the two scoring tables together so they cannot drift silently."""
    source = COMPONENT.read_text(encoding="utf-8")
    for constant in ["SCORE_EXACT_TICKER", "SCORE_TICKER_PREFIX", "SCORE_NAME_PREFIX",
                     "SCORE_WORD_PREFIX", "SCORE_TICKER_CONTAINS", "SCORE_NAME_CONTAINS",
                     "INGESTED_BOOST"]:
        value = getattr(search, constant)
        pattern = rf"{constant}\s*=\s*{value}\b"
        assert re.search(pattern, source), f"{constant}={value} missing from component"


def test_component_keeps_short_query_guard():
    """Name-substring matches need 3+ characters in both implementations."""
    source = COMPONENT.read_text(encoding="utf-8")
    assert "q.length >= 3" in source


def test_component_exposes_complete_combobox_semantics():
    source = COMPONENT.read_text(encoding="utf-8")

    for expected in [
        '<label id="query-label"', 'role="combobox"',
        'aria-autocomplete="list"', 'aria-expanded="false"',
        'aria-controls="ticker-options"', 'aria-activedescendant',
        'role="listbox"', 'role", "option"', 'aria-selected',
        'role="status"', 'aria-live="polite"',
    ]:
        assert expected in source


def test_component_supports_standard_listbox_keyboard_navigation():
    source = COMPONENT.read_text(encoding="utf-8")

    for key in ["ArrowDown", "ArrowUp", "Home", "End", "Enter", "Escape"]:
        assert f'ev.key === "{key}"' in source
