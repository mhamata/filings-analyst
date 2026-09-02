"""Fiscal calendars: which fiscal quarter or year a period end belongs to.

Companies label periods by their own fiscal calendar. Apple's "third quarter
of 2025" ended June 28, 2025 (the SEC frames it CY2025Q2); Microsoft's fiscal
2025 ended June 30, 2025; NVIDIA's fiscal 2026 ended late January 2026.
Reading "Q3 2025" as a calendar quarter answers the wrong period for every
filer whose year does not end in December.

Convention used throughout, matching how filers label their own reports: a
fiscal year is named for the calendar year in which it ends, and quarter n
ends (4 - n) quarters before the year end. 52/53-week calendars end within a
few weeks of a month end, so a period ending on the first days of a month is
read as belonging to the previous month.
"""
from __future__ import annotations

import re
from datetime import date

# A period ending within this many days after a month end belongs to that
# month (Apple's fiscal 2020 fourth quarter ended September 26; Micron's fiscal
# 2020 ended September 3, which is an August year end in every other year).
MONTH_END_SLACK_DAYS = 20

_CALENDAR_WORD_RE = re.compile(r"\bcalendar\b", re.IGNORECASE)


def fiscal_year_end_month(mmdd: str | None) -> int | None:
    """Fiscal year-end month from SEC's MMDD field, or None when unusable."""
    if not mmdd or not re.fullmatch(r"\d{4}", str(mmdd).strip()):
        return None
    month, day = int(str(mmdd)[:2]), int(str(mmdd)[2:])
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        return None
    if day <= MONTH_END_SLACK_DAYS:
        month = 12 if month == 1 else month - 1
    return month


def nominal_year_month(period_end: date) -> tuple[int, int]:
    """The month a period end nominally closes, absorbing 52/53-week drift."""
    if period_end.day <= MONTH_END_SLACK_DAYS:
        if period_end.month == 1:
            return period_end.year - 1, 12
        return period_end.year, period_end.month - 1
    return period_end.year, period_end.month


def fiscal_label(period_end: date, year_end_month: int) -> tuple[int, int]:
    """(fiscal year, fiscal quarter) of the period ending on period_end."""
    year, month = nominal_year_month(period_end)
    fiscal_year = year if month <= year_end_month else year + 1
    months_into_year = (month - year_end_month - 1) % 12
    return fiscal_year, months_into_year // 3 + 1


def in_fiscal_quarter(period_end: date, year_end_month: int,
                      fiscal_year: int, quarter: int) -> bool:
    return fiscal_label(period_end, year_end_month) == (int(fiscal_year), int(quarter))


def in_fiscal_year(period_end: date, year_end_month: int, fiscal_year: int) -> bool:
    return fiscal_label(period_end, year_end_month)[0] == int(fiscal_year)


def label_is_calendar(question: str) -> bool:
    """The user explicitly asked for a calendar period ("calendar Q3 2025")."""
    return bool(_CALENDAR_WORD_RE.search(question or ""))


def fiscal_year_bounds(year_end_month: int, fiscal_year: int) -> tuple[date, date]:
    """Inclusive date window of period ends belonging to a fiscal year, with
    the month-end slack that 52/53-week calendars need."""
    import calendar
    from datetime import timedelta

    end = date(fiscal_year, year_end_month,
               calendar.monthrange(fiscal_year, year_end_month)[1])
    previous_end = date(fiscal_year - 1, year_end_month,
                        calendar.monthrange(fiscal_year - 1, year_end_month)[1])
    slack = timedelta(days=MONTH_END_SLACK_DAYS)
    return previous_end + timedelta(days=1) - slack, end + slack
