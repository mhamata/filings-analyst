//! Period labels from `fa/analytics.py`: `parse_label`, `year_ago_label`,
//! `prior_quarter_label`.
//!
//! Python's pattern is `^(?:Q(?P<q>[1-4]) (?P<qy>\d{4})|FY(?P<fy>\d{4}))$`
//! used with `re.match`. Two regex details are reproduced on purpose:
//! - `\d` matches any Unicode decimal digit and `int()` converts it, so
//!   `"FY２０２５"` (fullwidth digits) parses as 2025;
//! - `$` also matches before one final `"\n"`, so `"Q3 2026\n"` parses, while
//!   `"Q3 2026\n\n"` and `"Q3 2026\r\n"` do not.

use crate::error::{PyError, PyResult};
use crate::pychar::decimal_value;
use crate::value::PyValue;

fn year(digits: &str) -> Option<i64> {
    let mut chars = digits.chars();
    let mut value = 0i64;
    for _ in 0..4 {
        value = value * 10 + i64::from(decimal_value(chars.next()?)?);
    }
    chars.next().is_none().then_some(value)
}

fn full_match(text: &str) -> Option<(i64, Option<u8>)> {
    if let Some(rest) = text.strip_prefix("FY") {
        return year(rest).map(|y| (y, None));
    }
    let rest = text.strip_prefix('Q')?;
    let mut chars = rest.chars();
    let quarter = chars.next().filter(|c| ('1'..='4').contains(c))? as u8 - b'0';
    let rest = chars.as_str().strip_prefix(' ')?;
    year(rest).map(|y| (y, Some(quarter)))
}

/// `parse_label(label)`: `"Q3 2026"` -> `(2026, Some(3))`, `"FY2025"` ->
/// `(2025, None)`, anything else -> `None` (`label or ""` makes `None` empty).
pub fn parse_label(label: Option<&str>) -> Option<(i64, Option<u8>)> {
    let text = label.unwrap_or("");
    full_match(text).or_else(|| full_match(text.strip_suffix('\n')?))
}

/// `year_ago_label(label)`: `FY{y-1}` or `Q{q} {y-1}`.
pub fn year_ago_label(label: Option<&str>) -> Option<String> {
    let (year, quarter) = parse_label(label)?;
    Some(match quarter {
        None => format!("FY{}", year - 1),
        Some(q) => format!("Q{} {}", q, year - 1),
    })
}

/// `prior_quarter_label(label)`: `Q{q-1} {y}`, Q1 wraps to `Q4 {y-1}`; annual
/// labels have no prior quarter.
pub fn prior_quarter_label(label: Option<&str>) -> Option<String> {
    let (year, quarter) = parse_label(label)?;
    let quarter = quarter?;
    Some(if quarter > 1 { format!("Q{} {}", quarter - 1, year) } else { format!("Q4 {}", year - 1) })
}

/// `label or ""` then `re.match`: falsy values read as `""`; any other
/// non-string raises `TypeError` ("expected string or bytes-like object").
fn label_text(label: &PyValue) -> PyResult<Option<&str>> {
    match label {
        PyValue::Str(text) => Ok(Some(text)),
        other if !other.truthy() => Ok(None),
        other => Err(PyError::type_error(format!("expected string or bytes-like object, got '{}'", other.type_name()))),
    }
}

/// `parse_label(label)` for any Python object.
pub fn parse_label_py(label: &PyValue) -> PyResult<Option<(i64, Option<u8>)>> {
    Ok(parse_label(label_text(label)?))
}

/// `year_ago_label(label)` for any Python object.
pub fn year_ago_label_py(label: &PyValue) -> PyResult<Option<String>> {
    Ok(year_ago_label(label_text(label)?))
}

/// `prior_quarter_label(label)` for any Python object.
pub fn prior_quarter_label_py(label: &PyValue) -> PyResult<Option<String>> {
    Ok(prior_quarter_label(label_text(label)?))
}

#[cfg(test)]
mod tests {
    use super::*;

    // tests/test_analytics.py::test_period_label_helpers_walk_the_fiscal_calendar
    #[test]
    fn period_label_helpers_walk_the_fiscal_calendar() {
        assert_eq!(parse_label(Some("Q3 2026")), Some((2026, Some(3))));
        assert_eq!(parse_label(Some("FY2025")), Some((2025, None)));
        assert_eq!(parse_label(Some("nonsense")), None);
        assert_eq!(year_ago_label(Some("Q1 2026")).as_deref(), Some("Q1 2025"));
        assert_eq!(year_ago_label(Some("FY2025")).as_deref(), Some("FY2024"));
        assert_eq!(prior_quarter_label(Some("Q1 2026")).as_deref(), Some("Q4 2025"));
        assert_eq!(prior_quarter_label(Some("Q3 2026")).as_deref(), Some("Q2 2026"));
        assert_eq!(prior_quarter_label(Some("FY2025")), None);
    }

    #[test]
    fn python_regex_quirks_are_reproduced() {
        assert_eq!(parse_label(Some("Q3 2026\n")), Some((2026, Some(3))));
        assert_eq!(parse_label(Some("Q3 2026\n\n")), None);
        assert_eq!(parse_label(Some("Q3 2026\r\n")), None);
        assert_eq!(parse_label(Some("FY\u{FF12}\u{FF10}\u{FF12}\u{FF15}")), Some((2025, None)));
        assert_eq!(parse_label(Some("Q\u{0663} 2026")), None); // [1-4] is ASCII only
        assert_eq!(year_ago_label(Some("FY0000")).as_deref(), Some("FY-1"));
    }
}
