//! Port of `fa/fiscal.py`: calendar geometry for a nominal fiscal year-end month.
//!
//! These helpers use a year-ending convention, which is not proof of an
//! issuer's fiscal-year name (see [`crate::fiscal_identity`]). Integer
//! arguments are Python `int`s; the binding applies Python's `int(...)`
//! coercion before calling `in_fiscal_quarter`/`in_fiscal_year`.

use crate::date::{days_in_month, Date};
use crate::error::{PyError, PyErrorKind, PyResult};
use crate::pychar::{calendar_letter_matches, decimal_value, is_word, parse_int, strip};
use crate::value::{py_compare, py_int, CompareOp, PyValue};

/// A period ending within this many days after a month end belongs to that month.
pub const MONTH_END_SLACK_DAYS: i64 = 20;

/// `fiscal_year_end_month(mmdd)`: SEC `MMDD` to the nominal year-end month.
///
/// Python quirks reproduced: the `\d{4}` test runs on the stripped text but
/// the month/day slices come from the unstripped text, so one leading space
/// shifts the slices (`" 1015"` is month 1, day 15 -> 12) and two leading
/// spaces make `int("  ")` raise `ValueError`. Any Unicode decimal digit counts.
pub fn fiscal_year_end_month(mmdd: Option<&str>) -> PyResult<Option<u32>> {
    let Some(text) = mmdd.filter(|text| !text.is_empty()) else {
        return Ok(None);
    };
    let stripped = strip(text);
    if stripped.chars().count() != 4 || !stripped.chars().all(|c| decimal_value(c).is_some()) {
        return Ok(None);
    }
    let split = text.char_indices().nth(2).map_or(text.len(), |(index, _)| index);
    let month = parse_int(&text[..split])?;
    let day = parse_int(&text[split..])?;
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) {
        return Ok(None);
    }
    let month = if day <= i128::from(MONTH_END_SLACK_DAYS) { if month == 1 { 12 } else { month - 1 } } else { month };
    Ok(Some(month as u32))
}

/// `fiscal_year_end_month(mmdd)` for any Python object: falsy is `None`,
/// anything else goes through `str(mmdd)` (so the int `1231` reads as "1231").
pub fn fiscal_year_end_month_py(mmdd: &PyValue) -> PyResult<Option<u32>> {
    if !mmdd.truthy() {
        return Ok(None);
    }
    fiscal_year_end_month(Some(&mmdd.py_str()))
}

/// `nominal_year_month(period_end)`: the month a period end nominally closes.
pub fn nominal_year_month(period_end: Date) -> (i64, i64) {
    if i64::from(period_end.day()) <= MONTH_END_SLACK_DAYS {
        if period_end.month() == 1 {
            return (period_end.year() - 1, 12);
        }
        return (period_end.year(), i64::from(period_end.month()) - 1);
    }
    (period_end.year(), i64::from(period_end.month()))
}

/// `fiscal_label(period_end, year_end_month)`: `(fiscal_year, quarter)` under
/// the year-ending convention. Python's `%` and `//` floor, as here.
pub fn fiscal_label(period_end: Date, year_end_month: i64) -> (i64, i64) {
    let (year, month) = nominal_year_month(period_end);
    let fiscal_year = if month <= year_end_month { year } else { year + 1 };
    let months_into_year = (i128::from(month) - i128::from(year_end_month) - 1).rem_euclid(12) as i64;
    (fiscal_year, months_into_year / 3 + 1)
}

/// `in_fiscal_quarter(period_end, year_end_month, fiscal_year, quarter)`.
pub fn in_fiscal_quarter(period_end: Date, year_end_month: i64, fiscal_year: i64, quarter: i64) -> bool {
    fiscal_label(period_end, year_end_month) == (fiscal_year, quarter)
}

/// `in_fiscal_year(period_end, year_end_month, fiscal_year)`.
pub fn in_fiscal_year(period_end: Date, year_end_month: i64, fiscal_year: i64) -> bool {
    fiscal_label(period_end, year_end_month).0 == fiscal_year
}

/// `in_fiscal_quarter` with Python's `int(fiscal_year)`, `int(quarter)`
/// coercion (`ValueError` for "FY2025", `TypeError` for `None`).
pub fn in_fiscal_quarter_py(period_end: Date, year_end_month: i64, fiscal_year: &PyValue, quarter: &PyValue) -> PyResult<bool> {
    let label = fiscal_label(period_end, year_end_month);
    let year = py_int(fiscal_year)?;
    let quarter = py_int(quarter)?;
    Ok((i128::from(label.0), i128::from(label.1)) == (year, quarter))
}

/// `in_fiscal_year` with Python's `int(fiscal_year)` coercion.
pub fn in_fiscal_year_py(period_end: Date, year_end_month: i64, fiscal_year: &PyValue) -> PyResult<bool> {
    let label = fiscal_label(period_end, year_end_month);
    Ok(i128::from(label.0) == py_int(fiscal_year)?)
}

/// `label_is_calendar(question)`: `re.search(r"\bcalendar\b", question or "", re.I)`
/// with Python's Unicode word characters and case folding.
pub fn label_is_calendar(question: Option<&str>) -> bool {
    const WORD: [char; 8] = ['c', 'a', 'l', 'e', 'n', 'd', 'a', 'r'];
    let chars: Vec<char> = question.unwrap_or("").chars().collect();
    if chars.len() < WORD.len() {
        return false;
    }
    (0..=chars.len() - WORD.len()).any(|start| {
        let end = start + WORD.len();
        WORD.iter().zip(&chars[start..end]).all(|(letter, c)| calendar_letter_matches(*letter, *c))
            && (start == 0 || !is_word(chars[start - 1]))
            && (end == chars.len() || !is_word(chars[end]))
    })
}

/// `fiscal_year_bounds(year_end_month, fiscal_year)`: the inclusive window of
/// period ends belonging to a fiscal year, with the 20-day slack.
///
/// Errors as Python raises them: `IllegalMonthError` for a month outside
/// 1..=12 (from `calendar.monthrange`), `ValueError` for a year outside
/// 1..=9999 (from `date()`), `OverflowError` when the upper bound passes
/// 9999-12-31 or a year does not fit a C `int`.
pub fn fiscal_year_bounds(year_end_month: i64, fiscal_year: i64) -> PyResult<(Date, Date)> {
    let month_end = |year: i64| -> PyResult<Date> {
        if !(1..=12).contains(&year_end_month) {
            return Err(PyError::new(PyErrorKind::IllegalMonthError, format!("bad month number {year_end_month}; must be 1-12")));
        }
        let day = days_in_month(year.rem_euclid(400) + 2000, year_end_month as u32);
        Date::new(year, year_end_month, i64::from(day))
    };
    let end = month_end(fiscal_year)?;
    let previous_end = month_end(fiscal_year.checked_sub(1).ok_or_else(|| PyError::overflow("year"))?)?;
    let lower = previous_end.add_days(1)?.add_days(-MONTH_END_SLACK_DAYS)?;
    let upper = end.add_days(MONTH_END_SLACK_DAYS)?;
    Ok((lower, upper))
}

/// `fiscal_year_bounds` for any Python objects, with `calendar.monthrange`'s
/// checks: the month is compared with 1 and 12 first (`TypeError` for a
/// string, `IllegalMonthError` outside the range), then `date()` rejects a
/// non-integer month or year with `TypeError`.
pub fn fiscal_year_bounds_py(year_end_month: &PyValue, fiscal_year: &PyValue) -> PyResult<(Date, Date)> {
    let in_range = py_compare(&PyValue::Int(1), year_end_month, CompareOp::Le)?
        && py_compare(year_end_month, &PyValue::Int(12), CompareOp::Le)?;
    if !in_range {
        return Err(PyError::new(PyErrorKind::IllegalMonthError, format!("bad month number {}; must be 1-12", year_end_month.py_repr())));
    }
    let integer = |value: &PyValue| -> PyResult<i64> {
        match value {
            PyValue::Int(i) => i64::try_from(*i).map_err(|_| PyError::overflow("Python int too large to convert to C int")),
            PyValue::Bool(b) => Ok(i64::from(*b)),
            PyValue::Float(_) | PyValue::Decimal(_) => Err(PyError::type_error(format!("'{}' object cannot be interpreted as an integer", value.type_name()))),
            other => {
                // calendar.weekday compares the year with MINYEAR/MAXYEAR first.
                py_compare(&PyValue::Int(1), other, CompareOp::Le)?;
                Err(PyError::type_error(format!("'{}' object cannot be interpreted as an integer", other.type_name())))
            }
        }
    };
    let month = integer(year_end_month)?;
    let year = integer(fiscal_year)?;
    fiscal_year_bounds(month, year)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn date(y: i64, m: i64, d: i64) -> Date {
        Date::new(y, m, d).unwrap()
    }

    // tests/test_fiscal.py::test_year_end_month_absorbs_week_based_calendars
    #[test]
    fn year_end_month_absorbs_week_based_calendars() {
        for (mmdd, month) in [("0926", 9), ("0927", 9), ("0630", 6), ("1231", 12), ("0131", 1), ("0903", 8), ("0102", 12)] {
            assert_eq!(fiscal_year_end_month(Some(mmdd)).unwrap(), Some(month), "{mmdd}");
        }
    }

    // tests/test_fiscal.py::test_unusable_year_end_fields_are_none
    #[test]
    fn unusable_year_end_fields_are_none() {
        assert_eq!(fiscal_year_end_month(None).unwrap(), None);
        for mmdd in ["", "abcd", "1332", "13", "0000"] {
            assert_eq!(fiscal_year_end_month(Some(mmdd)).unwrap(), None, "{mmdd}");
        }
    }

    // tests/test_fiscal.py::test_fiscal_labels_follow_the_filers_calendar
    #[test]
    fn fiscal_labels_follow_the_filers_calendar() {
        let cases = [
            (date(2025, 6, 28), 9, (2025, 3)),
            (date(2024, 12, 28), 9, (2025, 1)),
            (date(2025, 9, 27), 9, (2025, 4)),
            (date(2025, 9, 30), 6, (2026, 1)),
            (date(2025, 6, 30), 6, (2025, 4)),
            (date(2025, 7, 27), 1, (2026, 2)),
            (date(2026, 1, 25), 1, (2026, 4)),
            (date(2025, 5, 29), 8, (2025, 3)),
            (date(2025, 9, 30), 12, (2025, 3)),
            (date(2026, 1, 3), 12, (2025, 4)),
        ];
        for (end, year_end_month, label) in cases {
            assert_eq!(fiscal_label(end, year_end_month), label, "{end}");
        }
    }

    // tests/test_fiscal.py::test_quarter_and_year_membership
    #[test]
    fn quarter_and_year_membership() {
        assert!(in_fiscal_quarter(date(2025, 6, 28), 9, 2025, 3));
        assert!(!in_fiscal_quarter(date(2025, 6, 28), 9, 2025, 2));
        assert!(in_fiscal_year(date(2025, 6, 30), 6, 2025));
        assert!(!in_fiscal_year(date(2025, 9, 30), 6, 2025));
    }

    // tests/test_fiscal.py::test_only_the_word_calendar_forces_a_calendar_reading
    #[test]
    fn only_the_word_calendar_forces_a_calendar_reading() {
        assert!(label_is_calendar(Some("Apple revenue in calendar Q3 2025")));
        assert!(!label_is_calendar(Some("Apple revenue in Q3 2025")));
    }

    #[test]
    fn fiscal_year_bounds_add_the_slack_on_both_sides() {
        assert_eq!(fiscal_year_bounds(9, 2025).unwrap(), (date(2024, 9, 11), date(2025, 10, 20)));
        assert_eq!(fiscal_year_bounds(13, 2025).unwrap_err().class_name(), "IllegalMonthError");
        assert_eq!(fiscal_year_bounds(12, 9999).unwrap_err().class_name(), "OverflowError");
        assert_eq!(fiscal_year_bounds(9, 1).unwrap_err().class_name(), "ValueError");
    }
}
