"""Form 8-K item lists parse into item numbers without guessing."""
from __future__ import annotations

from fa.alerts.items import item_label, parse_items, valid_item


def test_submissions_item_text_becomes_a_list():
    assert parse_items("2.02,9.01") == ["2.02", "9.01"]


def test_feed_item_lines_become_a_list():
    assert parse_items(["Item 5.02: Departure of Directors", "Item 9.01: Financial Statements"]) == ["5.02", "9.01"]


def test_duplicates_keep_their_first_position():
    assert parse_items("7.01,2.02,7.01") == ["7.01", "2.02"]


def test_empty_and_missing_values_have_no_items():
    assert (parse_items(""), parse_items(None), parse_items([None])) == ([], [], [])


def test_a_number_inside_a_longer_number_is_not_an_item():
    assert parse_items("12.025 and 2026.10") == []


def test_spaces_around_commas_are_tolerated():
    assert parse_items(" 1.01 , 2.03 ") == ["1.01", "2.03"]


def test_known_items_are_valid():
    assert (valid_item("4.02"), valid_item("9.99")) == (True, False)


def test_labels_name_the_item():
    assert item_label("5.02") == "Item 5.02 Departure or Appointment of Directors or Officers"
