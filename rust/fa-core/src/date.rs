//! `datetime.date` with Python's range, arithmetic and parsing rules.
//!
//! Two parsers exist on purpose. Python call sites differ: some guard
//! `date.fromisoformat` with an `isoformat()` round trip (strict
//! `YYYY-MM-DD`), others accept everything `fromisoformat` accepts on 3.11+
//! (compact `YYYYMMDD`, ISO week dates, and even trailing bytes after a
//! compact date of length 10). See `docs/rust/CANDIDATE-FIXES.md`.

use std::fmt;

use crate::error::{PyError, PyResult};

const DAYS_IN_MONTH: [u32; 13] = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
const DAYS_BEFORE_MONTH: [u32; 13] = [0, 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
/// `date.max.toordinal()`.
const MAX_ORDINAL: i64 = 3_652_059;

/// A proleptic Gregorian date in Python's range 0001-01-01 ..= 9999-12-31.
/// Field order makes the derived ordering chronological.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Date {
    year: u16,
    month: u8,
    day: u8,
}

/// Python's `calendar.isleap`.
pub fn is_leap(year: i64) -> bool {
    year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)
}

/// Days in a month (`calendar.monthrange(year, month)[1]`); month must be 1..=12.
pub fn days_in_month(year: i64, month: u32) -> u32 {
    if month == 2 && is_leap(year) {
        29
    } else {
        DAYS_IN_MONTH[month as usize]
    }
}

impl Date {
    /// `date.min`.
    pub const MIN: Date = Date { year: 1, month: 1, day: 1 };
    /// `date.max`.
    pub const MAX: Date = Date { year: 9999, month: 12, day: 31 };

    /// `date(year, month, day)`: `ValueError` outside Python's range;
    /// `OverflowError` when a component does not fit a C `int`.
    pub fn new(year: i64, month: i64, day: i64) -> PyResult<Date> {
        for component in [year, month, day] {
            if i32::try_from(component).is_err() {
                return Err(PyError::overflow("signed integer is greater than maximum"));
            }
        }
        if !(1..=9999).contains(&year) {
            return Err(PyError::value(format!("year {year} is out of range")));
        }
        if !(1..=12).contains(&month) {
            return Err(PyError::value("month must be in 1..12"));
        }
        if day < 1 || day > i64::from(days_in_month(year, month as u32)) {
            return Err(PyError::value("day is out of range for month"));
        }
        Ok(Date { year: year as u16, month: month as u8, day: day as u8 })
    }

    pub fn year(self) -> i64 {
        i64::from(self.year)
    }

    pub fn month(self) -> u32 {
        u32::from(self.month)
    }

    pub fn day(self) -> u32 {
        u32::from(self.day)
    }

    /// `date.toordinal()` (0001-01-01 is 1).
    pub fn toordinal(self) -> i64 {
        let y = self.year() - 1;
        let before_year = y * 365 + y / 4 - y / 100 + y / 400;
        let mut before_month = i64::from(DAYS_BEFORE_MONTH[self.month as usize]);
        if self.month > 2 && is_leap(self.year()) {
            before_month += 1;
        }
        before_year + before_month + i64::from(self.day)
    }

    /// `date.fromordinal(n)` (CPython `_ord2ymd`); `ValueError` out of range.
    pub fn fromordinal(ordinal: i64) -> PyResult<Date> {
        if !(1..=MAX_ORDINAL).contains(&ordinal) {
            return Err(PyError::value(format!("ordinal must be >= 1 and <= {MAX_ORDINAL}")));
        }
        let mut n = ordinal - 1;
        let n400 = n.div_euclid(146_097);
        n = n.rem_euclid(146_097);
        let mut year = n400 * 400 + 1;
        let n100 = n / 36_524;
        n %= 36_524;
        let n4 = n / 1_461;
        n %= 1_461;
        let n1 = n / 365;
        n %= 365;
        year += n100 * 100 + n4 * 4 + n1;
        if n1 == 4 || n100 == 4 {
            return Ok(Date { year: (year - 1) as u16, month: 12, day: 31 });
        }
        let leap = n1 == 3 && (n4 != 24 || n100 == 3);
        let mut month = ((n + 50) >> 5) as usize;
        let mut preceding = i64::from(DAYS_BEFORE_MONTH[month]) + i64::from(month > 2 && leap);
        if preceding > n {
            month -= 1;
            preceding -= i64::from(DAYS_IN_MONTH[month]) + i64::from(month == 2 && leap);
        }
        n -= preceding;
        Ok(Date { year: year as u16, month: month as u8, day: (n + 1) as u8 })
    }

    /// `self + timedelta(days=days)`: `OverflowError` outside the date range.
    pub fn add_days(self, days: i64) -> PyResult<Date> {
        let ordinal = self.toordinal().checked_add(days).unwrap_or(i64::MAX);
        if !(1..=MAX_ORDINAL).contains(&ordinal) {
            return Err(PyError::overflow("date value out of range"));
        }
        Date::fromordinal(ordinal)
    }

    /// `(self - other).days`.
    pub fn days_since(self, other: Date) -> i64 {
        self.toordinal() - other.toordinal()
    }

    /// `date.isoformat()`.
    pub fn isoformat(self) -> String {
        format!("{:04}-{:02}-{:02}", self.year, self.month, self.day)
    }

    /// `date.fromisoformat(text)` *plus* the `isoformat() == text` guard that
    /// several Python call sites add: exactly `YYYY-MM-DD` with ASCII digits.
    pub fn parse_iso_strict(text: &str) -> Option<Date> {
        let bytes = text.as_bytes();
        if bytes.len() != 10 || bytes[4] != b'-' || bytes[7] != b'-' {
            return None;
        }
        let year = digits(&bytes[0..4])?;
        let month = digits(&bytes[5..7])?;
        let day = digits(&bytes[8..10])?;
        Date::new(year, month, day).ok()
    }

    /// Python 3.11+ `date.fromisoformat(text)`, byte for byte (CPython
    /// `date_fromisoformat` + `parse_isoformat_date`). Accepts `YYYY-MM-DD`,
    /// `YYYYMMDD`, `YYYY-Www[-D]` and `YYYYWww[D]`; the UTF-8 length must be
    /// 7, 8 or 10, and the parser does not require consuming every byte
    /// (`"20250331ab"` parses as 2025-03-31, as in Python).
    pub fn fromisoformat(text: &str) -> PyResult<Date> {
        let invalid = || PyError::value(format!("Invalid isoformat string: {text:?}"));
        let bytes = text.as_bytes();
        if !matches!(bytes.len(), 7 | 8 | 10) {
            return Err(invalid());
        }
        // CPython reads a NUL terminator past the end; model it as 0.
        let at = |index: usize| bytes.get(index).copied().unwrap_or(0);
        let parse = |start: usize, count: usize| -> Option<i64> {
            let mut value = 0i64;
            for index in start..start + count {
                let byte = at(index);
                if !byte.is_ascii_digit() {
                    return None;
                }
                value = value * 10 + i64::from(byte - b'0');
            }
            Some(value)
        };
        let year = parse(0, 4).ok_or_else(invalid)?;
        let mut position = 4;
        let separator = at(position) == b'-';
        if separator {
            position += 1;
        }
        if at(position) == b'W' {
            position += 1;
            let week = parse(position, 2).ok_or_else(invalid)?;
            position += 2;
            let weekday = if position < bytes.len() {
                if separator {
                    if at(position) != b'-' {
                        return Err(invalid());
                    }
                    position += 1;
                }
                parse(position, 1).ok_or_else(invalid)?
            } else {
                1
            };
            return iso_week_to_date(year, week, weekday).ok_or_else(invalid);
        }
        let month = parse(position, 2).ok_or_else(invalid)?;
        position += 2;
        if separator {
            if at(position) != b'-' {
                return Err(invalid());
            }
            position += 1;
        }
        let day = parse(position, 2).ok_or_else(invalid)?;
        Date::new(year, month, day).map_err(|_| invalid())
    }
}

fn digits(bytes: &[u8]) -> Option<i64> {
    bytes.iter().try_fold(0i64, |value, byte| {
        byte.is_ascii_digit().then(|| value * 10 + i64::from(byte - b'0'))
    })
}

/// CPython `iso_to_ymd` followed by the `date()` range check.
fn iso_week_to_date(year: i64, week: i64, weekday: i64) -> Option<Date> {
    if !(1..=9999).contains(&year) {
        return None;
    }
    let first = Date::new(year, 1, 1).ok()?.toordinal();
    if week <= 0 || week >= 53 {
        let first_weekday = first % 7;
        let long_year = first_weekday == 4 || (first_weekday == 3 && is_leap(year));
        if !(week == 53 && long_year) {
            return None;
        }
    }
    if !(1..=7).contains(&weekday) {
        return None;
    }
    let first_weekday = (first + 6) % 7;
    let mut week1_monday = first - first_weekday;
    if first_weekday > 3 {
        week1_monday += 7;
    }
    Date::fromordinal(week1_monday + (week - 1) * 7 + weekday - 1).ok()
}

impl fmt::Display for Date {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.isoformat())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordinals_round_trip_across_the_whole_range() {
        for ordinal in (1..=MAX_ORDINAL).step_by(97).chain([1, MAX_ORDINAL]) {
            assert_eq!(Date::fromordinal(ordinal).unwrap().toordinal(), ordinal);
        }
        assert_eq!(Date::MIN.toordinal(), 1);
        assert_eq!(Date::MAX.toordinal(), MAX_ORDINAL);
    }

    #[test]
    fn adding_past_the_maximum_date_overflows() {
        assert_eq!(Date::MAX.add_days(1).unwrap_err().class_name(), "OverflowError");
        assert_eq!(Date::MIN.add_days(-1).unwrap_err().class_name(), "OverflowError");
    }

    #[test]
    fn strict_parsing_requires_the_canonical_form() {
        assert!(Date::parse_iso_strict("2025-03-31").is_some());
        assert!(Date::parse_iso_strict("20250331").is_none());
        assert!(Date::parse_iso_strict("2025-W13-1").is_none());
        assert!(Date::parse_iso_strict("2025-02-29").is_none());
    }

    // trailing_window_dicts relies on this: strict parsing accepts exactly
    // the texts that `fromisoformat` accepts and `isoformat` reproduces.
    #[test]
    fn strict_parsing_is_fromisoformat_plus_the_isoformat_guard() {
        let mut texts: Vec<String> = [
            "0999-01-01", "0000-01-01", "9999-12-31", "2025-13-01", "2025-00-10", "2025-1-01", "2025-01-1",
            "+025-01-01", "2025-03-31\n", "2025-03-3a", "2025-03-31x", "2025/03/31", "20250331", "2025W131",
            "2025-W13", "2025-W13-1", "2024-02-29", "2023-02-29", "", "2025-03-3", "\u{ff12}025-03-31",
        ]
        .iter()
        .map(|text| text.to_string())
        .collect();
        for year in [1, 999, 1900, 2000, 2023, 2024, 2100, 9999] {
            for month in 0..=13 {
                for day in [0, 1, 28, 29, 30, 31, 32] {
                    texts.push(format!("{year:04}-{month:02}-{day:02}"));
                    texts.push(format!("{year:04}{month:02}{day:02}"));
                }
            }
        }
        for text in &texts {
            let python = Date::fromisoformat(text).ok().filter(|date| date.isoformat() == *text);
            assert_eq!(Date::parse_iso_strict(text), python, "{text:?}");
        }
    }
}
