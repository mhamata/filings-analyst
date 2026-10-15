//! Python `float` behaviour: `repr`, `format(x, "g")`, `float(str)` and `**`.
//!
//! Rust's shortest round-trip digits (`{:e}`) and correctly rounded fixed
//! precision (`{:.Ne}`) agree with CPython's `dtoa`; only the layout differs.
//! The probe vectors in `tests/data/py_probe.json` check both against Python.

use crate::error::{PyError, PyErrorKind, PyResult};
use crate::pychar::{decimal_value, is_space};

/// Sign, decimal digits (no leading zeros except for zero itself) and the
/// decimal exponent of the first digit, from Rust's scientific formatting.
fn scientific_parts(text: &str) -> (String, i32) {
    let (mantissa, exponent) = text.split_once('e').expect("scientific notation");
    let digits: String = mantissa.chars().filter(|c| *c != '.').collect();
    (digits, exponent.parse().expect("exponent"))
}

/// Shortest digits that round-trip and the exponent of the first digit.
pub(crate) fn shortest_digits(value: f64) -> (String, i32) {
    scientific_parts(&format!("{:e}", value.abs()))
}

fn exponent_suffix(exponent: i32) -> String {
    format!("e{exponent:+03}")
}

fn layout(negative: bool, digits: &str, exponent: i32, use_exp: bool, add_dot_zero: bool) -> String {
    let mut out = String::new();
    if negative {
        out.push('-');
    }
    let decpt = exponent + 1;
    let count = digits.len() as i32;
    if use_exp {
        out.push_str(&digits[..1]);
        if digits.len() > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        out.push_str(&exponent_suffix(exponent));
    } else if decpt <= 0 {
        out.push_str("0.");
        out.push_str(&"0".repeat((-decpt) as usize));
        out.push_str(digits);
    } else if decpt < count {
        out.push_str(&digits[..decpt as usize]);
        out.push('.');
        out.push_str(&digits[decpt as usize..]);
    } else {
        out.push_str(digits);
        out.push_str(&"0".repeat((decpt - count) as usize));
        if add_dot_zero {
            out.push_str(".0");
        }
    }
    out
}

/// `repr(x)` / `str(x)` for a Python float.
pub fn repr(value: f64) -> String {
    if value.is_nan() {
        return "nan".into();
    }
    if value.is_infinite() {
        return if value > 0.0 { "inf".into() } else { "-inf".into() };
    }
    let (digits, exponent) = shortest_digits(value);
    let decpt = exponent + 1;
    layout(value.is_sign_negative(), &digits, exponent, decpt <= -4 || decpt > 16, true)
}

/// `format(x, ".{precision}g")`; `format(x, "g")` is precision 6.
pub fn format_g_precision(value: f64, precision: usize) -> String {
    if value.is_nan() {
        return "nan".into();
    }
    if value.is_infinite() {
        return if value > 0.0 { "inf".into() } else { "-inf".into() };
    }
    let precision = precision.max(1);
    let negative = value.is_sign_negative();
    if value == 0.0 {
        return if negative { "-0".into() } else { "0".into() };
    }
    let (digits, exponent) = scientific_parts(&format!("{:.*e}", precision - 1, value.abs()));
    let trimmed = digits.trim_end_matches('0');
    let trimmed = if trimmed.is_empty() { "0" } else { trimmed };
    let decpt = exponent + 1;
    layout(negative, trimmed, exponent, decpt <= -4 || decpt > precision as i32, false)
}

/// `format(x, "g")`, as in `f"{days:g}"`.
pub fn format_g(value: f64) -> String {
    format_g_precision(value, 6)
}

/// Python `float(text)`: Unicode digits and spaces are first mapped to ASCII,
/// ASCII whitespace is stripped, underscores are allowed only between
/// digits, and the rest must be a decimal literal, `inf`/`infinity` or `nan`
/// (case-insensitive, optional sign). Overflow gives an infinity.
pub fn parse_float(text: &str) -> PyResult<f64> {
    let invalid = || PyError::value(format!("could not convert string to float: {text:?}"));
    let ascii: String = text
        .chars()
        .map(|c| {
            if c.is_ascii() {
                c
            } else if is_space(c) {
                ' '
            } else {
                decimal_value(c).map_or('?', |digit| char::from(b'0' + digit as u8))
            }
        })
        .collect();
    let body = ascii.trim_matches(|c: char| matches!(c, ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c'));
    let body = if body.contains('_') {
        let chars: Vec<char> = body.chars().collect();
        for (index, c) in chars.iter().enumerate() {
            if *c == '_' {
                let before = index.checked_sub(1).and_then(|i| chars.get(i));
                let after = chars.get(index + 1);
                if !before.is_some_and(char::is_ascii_digit) || !after.is_some_and(char::is_ascii_digit) {
                    return Err(invalid());
                }
            }
        }
        body.replace('_', "")
    } else {
        body.to_string()
    };
    let (negative, unsigned) = match body.as_bytes().first() {
        Some(b'-') => (true, &body[1..]),
        Some(b'+') => (false, &body[1..]),
        _ => (false, &body[..]),
    };
    let lower = unsigned.to_ascii_lowercase();
    let magnitude = match lower.as_str() {
        "inf" | "infinity" => f64::INFINITY,
        "nan" => f64::NAN,
        _ => {
            let valid = !unsigned.is_empty()
                && unsigned.bytes().all(|b| b.is_ascii_digit() || matches!(b, b'.' | b'e' | b'E' | b'+' | b'-'))
                && unsigned.bytes().next().is_some_and(|b| b.is_ascii_digit() || b == b'.');
            if !valid {
                return Err(invalid());
            }
            unsigned.parse::<f64>().map_err(|_| invalid())?
        }
    };
    Ok(if negative { -magnitude } else { magnitude })
}

fn is_odd_integer(value: f64) -> bool {
    value.abs() % 2.0 == 1.0
}

/// CPython `float_pow` for two floats (`base ** exponent`).
///
/// A negative finite base with a non-integer exponent yields a complex number
/// in Python; every caller here immediately applies `float()`, which raises
/// `TypeError`, so that case returns `TypeError`. Zero to a negative power is
/// `ZeroDivisionError`; a finite overflow is `OverflowError`. The platform
/// `pow` is the one documented source of a possible 1-ulp difference.
pub fn pow(base: f64, exponent: f64) -> PyResult<f64> {
    let (mut base, exponent) = (base, exponent);
    if exponent == 0.0 {
        return Ok(1.0);
    }
    if base.is_nan() {
        return Ok(base);
    }
    if exponent.is_nan() {
        return Ok(if base == 1.0 { 1.0 } else { exponent });
    }
    if exponent.is_infinite() {
        let magnitude = base.abs();
        return Ok(if magnitude == 1.0 {
            1.0
        } else if (exponent > 0.0) == (magnitude > 1.0) {
            exponent.abs()
        } else {
            0.0
        });
    }
    if base.is_infinite() {
        let odd = is_odd_integer(exponent);
        return Ok(if exponent > 0.0 {
            if odd { base } else { base.abs() }
        } else if odd {
            0.0f64.copysign(base)
        } else {
            0.0
        });
    }
    if base == 0.0 {
        if exponent < 0.0 {
            return Err(PyError::zero_division("zero to a negative power"));
        }
        return Ok(if is_odd_integer(exponent) { base } else { 0.0 });
    }
    let mut negate = false;
    if base < 0.0 {
        if exponent != exponent.floor() {
            return Err(PyError::new(PyErrorKind::TypeError, "complex result of a float power"));
        }
        base = -base;
        negate = is_odd_integer(exponent);
    }
    if base == 1.0 {
        return Ok(if negate { -1.0 } else { 1.0 });
    }
    let mut result = base.powf(exponent);
    if result.is_infinite() {
        return Err(PyError::overflow("(34, 'Numerical result out of range')"));
    }
    if negate {
        result = -result;
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repr_switches_to_exponent_form_like_python() {
        assert_eq!(repr(1e16), "1e+16");
        assert_eq!(repr(9999999999999998.0), "9999999999999998.0");
        assert_eq!(repr(0.0001), "0.0001");
        assert_eq!(repr(1.5e-5), "1.5e-05");
        assert_eq!(repr(-0.0), "-0.0");
        assert_eq!(repr(64115000000.0), "64115000000.0");
    }

    #[test]
    fn g_formats_the_review_day_counts() {
        // fa/review.py: f"... × {days:g} days"
        assert_eq!(format_g(91.25), "91.25");
        assert_eq!(format_g(365.0), "365");
        assert_eq!(format_g(1e6), "1e+06");
        assert_eq!(format_g(123456.5), "123456");
    }

    #[test]
    fn pow_mirrors_cpython_special_cases() {
        assert_eq!(pow(0.0, -1.0).unwrap_err().class_name(), "ZeroDivisionError");
        assert_eq!(pow(-8.0, 1.0 / 3.0).unwrap_err().class_name(), "TypeError");
        assert_eq!(pow(1e300, 2.0).unwrap_err().class_name(), "OverflowError");
        assert_eq!(pow(-2.0, 3.0).unwrap(), -8.0);
        assert_eq!(pow(f64::NAN, 0.0).unwrap(), 1.0);
    }
}
