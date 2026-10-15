"""Calendar geometry for a nominal fiscal year-end month.

Companies label periods by their own fiscal calendar. Apple's "third quarter
of 2025" ended June 28, 2025 (the SEC frames it CY2025Q2); Microsoft's fiscal
2025 ended June 30, 2025; NVIDIA's fiscal 2026 ended late January 2026.
Reading "Q3 2025" as a calendar quarter answers the wrong period for every
filer whose year does not end in December.

These mathematical helpers use a year-ending convention, which is NOT proof
of the issuer's fiscal-year name. For example, lululemon's fiscal 2025 ended
in February 2026, whereas NVIDIA calls its January 2026 year-end fiscal 2026.
Use ``fa.fiscal_identity`` for source-backed live names and explicit fiscal
period selection. Geometry remains useful for legacy/synthetic fixtures and
nominal calendar calculations. The unchanged 52/53-week slack treats early
month ends as belonging to the previous month.
"""
from __future__ import annotations

import re
from datetime import date

from fa.core_backend import dispatch

# A period ending within this many days after a month end belongs to that
# month (Apple's fiscal 2020 fourth quarter ended September 26; Micron's fiscal
# 2020 ended September 3, which is an August year end in every other year).
MONTH_END_SLACK_DAYS = 20

_CALENDAR_WORD_RE = re.compile(r"\bcalendar\b", re.IGNORECASE)


@dispatch("fiscal.fiscal_year_end_month")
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


@dispatch("fiscal.nominal_year_month")
def nominal_year_month(period_end: date) -> tuple[int, int]:
    """The month a period end nominally closes, absorbing 52/53-week drift."""
    if period_end.day <= MONTH_END_SLACK_DAYS:
        if period_end.month == 1:
            return period_end.year - 1, 12
        return period_end.year, period_end.month - 1
    return period_end.year, period_end.month


@dispatch("fiscal.fiscal_label")
def fiscal_label(period_end: date, year_end_month: int) -> tuple[int, int]:
    """Year-ending convention (year, quarter), not a proven issuer FY label."""
    year, month = nominal_year_month(period_end)
    fiscal_year = year if month <= year_end_month else year + 1
    months_into_year = (month - year_end_month - 1) % 12
    return fiscal_year, months_into_year // 3 + 1


@dispatch("fiscal.in_fiscal_quarter")
def in_fiscal_quarter(period_end: date, year_end_month: int,
                      fiscal_year: int, quarter: int) -> bool:
    return fiscal_label(period_end, year_end_month) == (int(fiscal_year), int(quarter))


@dispatch("fiscal.in_fiscal_year")
def in_fiscal_year(period_end: date, year_end_month: int, fiscal_year: int) -> bool:
    return fiscal_label(period_end, year_end_month)[0] == int(fiscal_year)


@dispatch("fiscal.label_is_calendar")
def label_is_calendar(question: str) -> bool:
    """The user explicitly asked for a calendar period ("calendar Q3 2025")."""
    return bool(_CALENDAR_WORD_RE.search(question or ""))


@dispatch("fiscal.fiscal_year_bounds")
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
