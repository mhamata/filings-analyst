//! `fa.edgar_client.parse_acceptance_datetime`, including the C
//! `datetime.fromisoformat` it calls (CPython 3.14 `_datetimemodule.c`, which
//! reads the string's UTF-8 bytes as a NUL-terminated C string).
//!
//! ```python
//! def parse_acceptance_datetime(value):
//!     if not isinstance(value, str) or not value.strip():
//!         return None
//!     normalized = value.strip()
//!     if normalized.endswith("Z"):
//!         normalized = f"{normalized[:-1]}+00:00"
//!     try:
//!         parsed = datetime.fromisoformat(normalized)
//!     except ValueError:
//!         return None
//!     if parsed.tzinfo is None:
//!         return None
//!     return parsed.astimezone(timezone.utc)
//! ```
//! Interpreter note: CPython 3.12 rejects hour 24, 3.13+ turns `24:00` into
//! the next midnight; this port follows 3.14 (the golden interpreter).

use crate::error::Error;
use crate::pychar;
use crate::pyjson::Value;

/// An aware datetime in UTC (what `astimezone(timezone.utc)` returns).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct UtcDateTime {
    pub year: i32,
    pub month: u32,
    pub day: u32,
    pub hour: u32,
    pub minute: u32,
    pub second: u32,
    pub microsecond: u32,
}

impl UtcDateTime {
    /// `datetime.isoformat()` of the UTC value.
    pub fn isoformat(&self) -> String {
        let mut out = format!(
            "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}",
            self.year, self.month, self.day, self.hour, self.minute, self.second
        );
        if self.microsecond != 0 {
            out.push_str(&format!(".{:06}", self.microsecond));
        }
        out.push_str("+00:00");
        out
    }
}

/// `parse_acceptance_datetime(value)` for a parsed JSON value.
pub fn parse_acceptance_datetime(value: &Value<'_>) -> Result<Option<UtcDateTime>, Error> {
    match value {
        Value::Str(raw) => parse_acceptance_text(&raw.decode()?),
        _ => Ok(None),
    }
}

/// `parse_acceptance_datetime(text)` for a str.
pub fn parse_acceptance_text(text: &str) -> Result<Option<UtcDateTime>, Error> {
    let stripped = pychar::py_strip(text);
    if stripped.is_empty() {
        return Ok(None);
    }
    let normalized;
    let candidate = match stripped.strip_suffix('Z') {
        Some(head) => {
            normalized = format!("{head}+00:00");
            normalized.as_str()
        }
        None => stripped,
    };
    let Some(parsed) = fromisoformat(candidate) else {
        return Ok(None);
    };
    let Some(offset_us) = parsed.offset_us else {
        return Ok(None);
    };
    to_utc(&parsed, offset_us).map(Some)
}

/// A successful `datetime.fromisoformat`: fields plus the UTC offset in µs (None = naive).
#[derive(Clone, Copy, Debug)]
struct Parsed {
    year: i64,
    month: i64,
    day: i64,
    hour: i64,
    minute: i64,
    second: i64,
    microsecond: i64,
    offset_us: Option<i64>,
}

const MINYEAR: i64 = 1;
const MAXYEAR: i64 = 9999;
const DAY_US: i64 = 86_400_000_000;

/// Byte `i` of the NUL-terminated buffer (0 past the end, as C reads the terminator).
#[inline]
fn at(bytes: &[u8], index: usize) -> u8 {
    bytes.get(index).copied().unwrap_or(0)
}

fn is_digit(byte: u8) -> bool {
    byte.is_ascii_digit()
}

/// `parse_digits`: `count` ASCII digits at `pos` into `var`; None on a non-digit.
fn parse_digits(bytes: &[u8], pos: usize, var: &mut i64, count: usize) -> Option<usize> {
    for offset in 0..count {
        let byte = at(bytes, pos + offset);
        if !is_digit(byte) {
            return None;
        }
        *var = *var * 10 + i64::from(byte - b'0');
    }
    Some(pos + count)
}

fn is_leap(year: i64) -> bool {
    year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)
}

fn days_in_month(year: i64, month: i64) -> i64 {
    const DAYS: [i64; 13] = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if month == 2 && is_leap(year) {
        29
    } else {
        DAYS.get(month as usize).copied().unwrap_or(0)
    }
}

fn days_before_year(year: i64) -> i64 {
    let y = year - 1;
    y * 365 + y.div_euclid(4) - y.div_euclid(100) + y.div_euclid(400)
}

fn days_before_month(year: i64, month: i64) -> i64 {
    (1..month).map(|m| days_in_month(year, m)).sum()
}

fn ymd_to_ord(year: i64, month: i64, day: i64) -> i64 {
    days_before_year(year) + days_before_month(year, month) + day
}

/// Proleptic Gregorian ordinal (1 = 0001-01-01) to (year, month, day); any year.
fn ord_to_ymd(ordinal: i64) -> (i64, i64, i64) {
    // days since 0001-01-01, then the 400-year cycle (146,097 days).
    let n = ordinal - 1;
    let n400 = n.div_euclid(146_097);
    let mut rest = n.rem_euclid(146_097);
    let mut year = n400 * 400 + 1;
    let n100 = (rest / 36_524).min(3);
    rest -= n100 * 36_524;
    let n4 = rest / 1_461;
    rest -= n4 * 1_461;
    let n1 = (rest / 365).min(3);
    rest -= n1 * 365;
    year += n100 * 100 + n4 * 4 + n1;
    let mut month = 1;
    while rest >= days_in_month(year, month) {
        rest -= days_in_month(year, month);
        month += 1;
    }
    (year, month, rest + 1)
}

fn iso_week1_monday(year: i64) -> i64 {
    let first_day = ymd_to_ord(year, 1, 1);
    let first_weekday = (first_day + 6).rem_euclid(7);
    let mut monday = first_day - first_weekday;
    if first_weekday > 3 {
        monday += 7;
    }
    monday
}

/// `iso_to_ymd`; Err on an out-of-range week, day or year.
fn iso_to_ymd(iso_year: i64, iso_week: i64, iso_day: i64) -> Option<(i64, i64, i64)> {
    if !(MINYEAR..=MAXYEAR).contains(&iso_year) {
        return None;
    }
    if iso_week <= 0 || iso_week >= 53 {
        let mut out_of_range = true;
        if iso_week == 53 {
            let first_weekday = (ymd_to_ord(iso_year, 1, 1) + 6).rem_euclid(7);
            if first_weekday == 3 || (first_weekday == 2 && is_leap(iso_year)) {
                out_of_range = false;
            }
        }
        if out_of_range {
            return None;
        }
    }
    if iso_day <= 0 || iso_day >= 8 {
        return None;
    }
    let day_1 = iso_week1_monday(iso_year);
    Some(ord_to_ymd(day_1 + (iso_week - 1) * 7 + iso_day - 1))
}

/// `_find_isoformat_datetime_separator` (len >= 7 bytes guaranteed by the caller).
fn find_separator(bytes: &[u8]) -> usize {
    let len = bytes.len();
    if len == 7 {
        return 7;
    }
    if bytes[4] == b'-' {
        if bytes[5] == b'W' {
            if len > 8 && bytes[8] == b'-' {
                if len == 9 {
                    return usize::MAX; // invalid; the date parse then fails
                }
                if len > 10 && is_digit(bytes[10]) {
                    return 8;
                }
                return 10;
            }
            return 8;
        }
        return 10;
    }
    if bytes[4] == b'W' {
        let mut idx = 7;
        while idx < len && is_digit(bytes[idx]) {
            idx += 1;
        }
        if idx < 9 {
            return idx;
        }
        return if idx % 2 == 0 { 7 } else { 8 };
    }
    8
}

/// `parse_isoformat_date`: Some((y, m, d)) or None.
fn parse_date(bytes: &[u8], len: usize) -> Option<(i64, i64, i64)> {
    let mut year = 0;
    let mut pos = parse_digits(bytes, 0, &mut year, 4)?;
    let uses_separator = at(bytes, pos) == b'-';
    if uses_separator {
        pos += 1;
    }
    if at(bytes, pos) == b'W' {
        pos += 1;
        let mut week = 0;
        pos = parse_digits(bytes, pos, &mut week, 2)?;
        let mut day = 0;
        if pos < len {
            if uses_separator {
                let byte = at(bytes, pos);
                pos += 1;
                if byte != b'-' {
                    return None;
                }
            }
            parse_digits(bytes, pos, &mut day, 1)?;
        } else {
            day = 1;
        }
        return iso_to_ymd(year, week, day);
    }
    let mut month = 0;
    pos = parse_digits(bytes, pos, &mut month, 2)?;
    if uses_separator {
        let byte = at(bytes, pos);
        pos += 1;
        if byte != b'-' {
            return None;
        }
    }
    let mut day = 0;
    parse_digits(bytes, pos, &mut day, 2)?;
    Some((year, month, day))
}

/// `parse_hh_mm_ss_ff` over `bytes[start..end]` (reads may run to the terminator).
/// Ok(0) end of string, Ok(1) more follows, Err on malformed.
fn parse_hh_mm_ss_ff(bytes: &[u8], start: usize, end: usize, comps: &mut [i64; 4]) -> Result<u8, ()> {
    *comps = [0; 4];
    let mut pos = start;
    let mut has_separator = true;
    let mut index = 0;
    while index < 3 {
        let mut value = 0;
        pos = parse_digits(bytes, pos, &mut value, 2).ok_or(())?;
        comps[index] = value;
        let byte = at(bytes, pos);
        pos += 1;
        if index == 0 {
            has_separator = byte == b':';
        }
        if pos >= end {
            return Ok(u8::from(byte != 0));
        } else if has_separator && byte == b':' {
            if index == 2 {
                return Err(());
            }
            index += 1;
            continue;
        } else if byte == b'.' || byte == b',' {
            if index < 2 {
                return Err(());
            }
            break;
        } else if !has_separator {
            pos -= 1;
        } else {
            return Err(());
        }
        index += 1;
    }
    let remains = end.saturating_sub(pos);
    let to_parse = remains.min(6);
    let mut micro = 0;
    pos = parse_digits(bytes, pos, &mut micro, to_parse).ok_or(())?;
    const CORRECTION: [i64; 5] = [100_000, 10_000, 1_000, 100, 10];
    if (1..6).contains(&to_parse) {
        micro *= CORRECTION[to_parse - 1];
    }
    comps[3] = micro;
    while is_digit(at(bytes, pos)) {
        pos += 1;
    }
    Ok(u8::from(at(bytes, pos) != 0))
}

/// Parsed time fields and, when a zone was given, its (seconds, microseconds) offset.
type TimeParts = ([i64; 4], Option<(i64, i64)>);

/// `parse_isoformat_time` over `bytes[start..end]`.
fn parse_time(bytes: &[u8], start: usize, end: usize) -> Option<TimeParts> {
    let mut tz_pos = start;
    loop {
        let byte = at(bytes, tz_pos);
        if byte == b'Z' || byte == b'+' || byte == b'-' {
            break;
        }
        tz_pos += 1;
        if tz_pos >= end {
            break;
        }
    }
    let mut comps = [0i64; 4];
    let rv = parse_hh_mm_ss_ff(bytes, start, tz_pos, &mut comps).ok()?;
    if tz_pos == end {
        return if rv == 1 { None } else { Some((comps, None)) };
    }
    if at(bytes, tz_pos) == b'Z' {
        return if at(bytes, tz_pos + 1) != 0 { None } else { Some((comps, Some((0, 0)))) };
    }
    let sign = if at(bytes, tz_pos) == b'-' { -1 } else { 1 };
    let mut tz = [0i64; 4];
    let tz_rv = parse_hh_mm_ss_ff(bytes, tz_pos + 1, end, &mut tz);
    let seconds = sign * (tz[0] * 3600 + tz[1] * 60 + tz[2]);
    let micros = tz[3] * sign;
    match tz_rv {
        Ok(0) => Some((comps, Some((seconds, micros)))),
        _ => None,
    }
}

/// `_sanitize_isoformat_str`: the separator may be any single character. The
/// first non-ASCII character at code point 7, 8 or 10 (the only separator
/// positions) becomes `T`, so the byte parser below sees ASCII there.
/// (Measured on CPython 3.12.10 and 3.14.6: `2024-01-01é12:00` parses.)
fn sanitize_separator(text: &str) -> std::borrow::Cow<'_, str> {
    let count = text.chars().count();
    for position in [7usize, 8, 10] {
        if position > count {
            break;
        }
        if let Some((offset, ch)) = text.char_indices().nth(position) {
            if !ch.is_ascii() {
                let mut out = String::with_capacity(text.len());
                out.push_str(&text[..offset]);
                out.push('T');
                out.push_str(&text[offset + ch.len_utf8()..]);
                return std::borrow::Cow::Owned(out);
            }
        }
    }
    std::borrow::Cow::Borrowed(text)
}

/// `datetime.fromisoformat(text)` returns instead of raising ValueError
/// (the `fetched_at` check of `EdgarClient._read_cache`).
pub fn fromisoformat_accepts(text: &str) -> bool {
    fromisoformat(text).is_some()
}

/// The same for a string whose separator `_sanitize_isoformat_str` already
/// replaced (callers holding lone surrogates sanitize code points themselves;
/// sanitizing twice could replace a second character).
pub fn fromisoformat_accepts_sanitized(text: &str) -> bool {
    fromisoformat_sanitized(text.as_bytes()).is_some()
}

/// C `datetime.fromisoformat`; None where it raises ValueError.
fn fromisoformat(text: &str) -> Option<Parsed> {
    if text.chars().count() < 7 {
        return None;
    }
    let sanitized = sanitize_separator(text);
    fromisoformat_sanitized(sanitized.as_bytes())
}

/// `datetime_fromisoformat` after `_sanitize_isoformat_str`, over the UTF-8 bytes.
fn fromisoformat_sanitized(bytes: &[u8]) -> Option<Parsed> {
    let separator = find_separator(bytes);
    let (mut year, mut month, mut day) = parse_date(bytes, separator)?;
    let mut time = [0i64; 4];
    let mut offset: Option<(i64, i64)> = None;
    if separator != usize::MAX && bytes.len() > separator {
        let (comps, tz) = parse_time(bytes, separator + 1, bytes.len())?;
        time = comps;
        offset = tz;
    }
    // tzinfo_from_isoformat_results: offset seconds 0 is UTC (microseconds ignored);
    // otherwise timezone(timedelta) must be strictly within one day.
    let offset_us = match offset {
        None => None,
        Some((0, _)) => Some(0),
        Some((seconds, micros)) => {
            let total = seconds * 1_000_000 + micros;
            if total <= -DAY_US || total >= DAY_US {
                return None;
            }
            Some(total)
        }
    };
    let [mut hour, minute, second, microsecond] = time;
    if hour == 24 && month <= 12 {
        let in_month = days_in_month(year, month);
        if day <= in_month {
            if minute == 0 && second == 0 && microsecond == 0 {
                hour = 0;
                day += 1;
                if day > in_month {
                    day = 1;
                    month += 1;
                    if month > 12 {
                        month = 1;
                        year += 1;
                    }
                }
            } else {
                return None;
            }
        }
    }
    let valid = (MINYEAR..=MAXYEAR).contains(&year)
        && (1..=12).contains(&month)
        && day >= 1
        && day <= days_in_month(year, month)
        && (0..=23).contains(&hour)
        && (0..=59).contains(&minute)
        && (0..=59).contains(&second)
        && (0..=999_999).contains(&microsecond);
    valid.then_some(Parsed { year, month, day, hour, minute, second, microsecond, offset_us })
}

/// `astimezone(timezone.utc)`: subtract the offset; OverflowError outside years 1..9999.
fn to_utc(parsed: &Parsed, offset_us: i64) -> Result<UtcDateTime, Error> {
    let ordinal = ymd_to_ord(parsed.year, parsed.month, parsed.day);
    let local_us = ((parsed.hour * 60 + parsed.minute) * 60 + parsed.second) * 1_000_000 + parsed.microsecond;
    let total = ordinal * DAY_US + local_us - offset_us;
    let utc_ordinal = total.div_euclid(DAY_US);
    let mut rest = total.rem_euclid(DAY_US);
    if utc_ordinal < 1 {
        return Err(Error::py("OverflowError", "date value out of range".to_string()));
    }
    let (year, month, day) = ord_to_ymd(utc_ordinal);
    if !(MINYEAR..=MAXYEAR).contains(&year) {
        return Err(Error::py("OverflowError", "date value out of range".to_string()));
    }
    let microsecond = rest % 1_000_000;
    rest /= 1_000_000;
    let second = rest % 60;
    rest /= 60;
    Ok(UtcDateTime {
        year: year as i32,
        month: month as u32,
        day: day as u32,
        hour: (rest / 60) as u32,
        minute: (rest % 60) as u32,
        second: second as u32,
        microsecond: microsecond as u32,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn iso(text: &str) -> Option<String> {
        parse_acceptance_text(text).unwrap().map(|value| value.isoformat())
    }

    #[test]
    fn sec_spelling_converts_to_utc() {
        assert_eq!(iso("2024-10-30T16:05:23.000Z").as_deref(), Some("2024-10-30T16:05:23+00:00"));
        assert_eq!(iso(" 2024-10-30T16:05:23-04:00 ").as_deref(), Some("2024-10-30T20:05:23+00:00"));
        assert_eq!(iso("2024-01-01T00:00:00.5+01:00").as_deref(), Some("2023-12-31T23:00:00.500000+00:00"));
    }

    #[test]
    fn naive_or_invalid_is_none() {
        assert_eq!(iso("2024-10-30T16:05:23"), None);
        assert_eq!(iso("not a date"), None);
        assert_eq!(iso("   "), None);
    }

    #[test]
    fn ordinal_round_trip() {
        for ordinal in [1, 59, 60, 365, 366, 730_120, 3_652_059] {
            let (y, m, d) = ord_to_ymd(ordinal);
            assert_eq!(ymd_to_ord(y, m, d), ordinal);
        }
        assert_eq!(ord_to_ymd(3_652_059), (9999, 12, 31));
    }
}
