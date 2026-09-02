"""Fiscal calendars: quarter and year labels resolve on the filer's calendar."""
from __future__ import annotations

from datetime import date

import pytest

from fa import fiscal


@pytest.mark.parametrize("mmdd, month", [
    ("0926", 9),    # Apple: last Saturday of September
    ("0927", 9),
    ("0630", 6),    # Microsoft
    ("1231", 12),
    ("0131", 1),    # NVIDIA: late January
    ("0903", 8),    # Micron: Thursday closest to August 31 can land in September
    ("0102", 12),   # a 52/53-week December year that spilled into January
])
def test_year_end_month_absorbs_week_based_calendars(mmdd, month):
    assert fiscal.fiscal_year_end_month(mmdd) == month


@pytest.mark.parametrize("mmdd", [None, "", "abcd", "1332", "13", "0000"])
def test_unusable_year_end_fields_are_none(mmdd):
    assert fiscal.fiscal_year_end_month(mmdd) is None


@pytest.mark.parametrize("period_end, year_end_month, label", [
    (date(2025, 6, 28), 9, (2025, 3)),    # Apple Q3 FY2025
    (date(2024, 12, 28), 9, (2025, 1)),   # Apple Q1 FY2025
    (date(2025, 9, 27), 9, (2025, 4)),    # Apple Q4 FY2025
    (date(2025, 9, 30), 6, (2026, 1)),    # Microsoft Q1 FY2026
    (date(2025, 6, 30), 6, (2025, 4)),    # Microsoft Q4 FY2025
    (date(2025, 7, 27), 1, (2026, 2)),    # NVIDIA Q2 FY2026
    (date(2026, 1, 25), 1, (2026, 4)),    # NVIDIA Q4 FY2026
    (date(2025, 5, 29), 8, (2025, 3)),    # Micron Q3 FY2025
    (date(2025, 9, 30), 12, (2025, 3)),   # December filers match the calendar
    (date(2026, 1, 3), 12, (2025, 4)),    # 53-week December year ending in January
])
def test_fiscal_labels_follow_the_filers_calendar(period_end, year_end_month, label):
    assert fiscal.fiscal_label(period_end, year_end_month) == label


def test_quarter_and_year_membership():
    assert fiscal.in_fiscal_quarter(date(2025, 6, 28), 9, 2025, 3)
    assert not fiscal.in_fiscal_quarter(date(2025, 6, 28), 9, 2025, 2)
    assert fiscal.in_fiscal_year(date(2025, 6, 30), 6, 2025)
    assert not fiscal.in_fiscal_year(date(2025, 9, 30), 6, 2025)


def test_only_the_word_calendar_forces_a_calendar_reading():
    assert fiscal.label_is_calendar("Apple revenue in calendar Q3 2025")
    assert not fiscal.label_is_calendar("Apple revenue in Q3 2025")
