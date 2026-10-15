//! `decimal.Decimal` under Python's default context (28 significant digits,
//! ROUND_HALF_EVEN, InvalidOperation trapped), on top of `rust_decimal`.
//!
//! `rust_decimal` holds a 96-bit coefficient with scale 0..=28, which covers
//! every XBRL `numeric` value in practice. Values outside that range (more than
//! ~28.9 digits, a positive exponent beyond the coefficient range, or more than
//! 28 fractional digits) return `Unsupported` instead of an approximation.

use std::cmp::Ordering;
use std::str::FromStr;

use rust_decimal::Decimal;

use crate::error::{PyError, PyErrorKind, PyResult};
use crate::pyfloat::shortest_digits;

/// Python's default context precision.
pub const PRECISION: u32 = 28;

/// A Python `Decimal`, including its special values.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum PyDecimal {
    Finite(Decimal),
    NaN { signaling: bool, negative: bool },
    Infinity { negative: bool },
}

fn invalid_operation(message: &str) -> PyError {
    PyError::new(PyErrorKind::InvalidOperation, message)
}

fn digit_count(mut value: u128) -> u32 {
    let mut count = 1;
    while value >= 10 {
        value /= 10;
        count += 1;
    }
    count
}

const POW10: [i128; 39] = {
    let mut table = [1i128; 39];
    let mut index = 1;
    while index < 39 {
        table[index] = table[index - 1] * 10;
        index += 1;
    }
    table
};

fn unsupported() -> PyError {
    PyError::unsupported("Decimal result outside rust_decimal's exact range")
}

/// Round an exact result `coefficient * 10^-scale` to the context precision
/// (28 significant digits, ROUND_HALF_EVEN) and store it exactly, or report
/// `Unsupported` when `rust_decimal` cannot hold the rounded value as Python
/// would (a positive exponent, more than 28 fractional digits, or a
/// coefficient beyond 96 bits). Never approximates.
fn context_result(coefficient: i128, scale: i64) -> PyResult<Decimal> {
    let (mut coefficient, mut scale) = (coefficient, scale);
    let digits = digit_count(coefficient.unsigned_abs());
    if digits > PRECISION {
        let drop = (digits - PRECISION) as usize;
        let divisor = POW10[drop];
        let quotient = coefficient / divisor;
        let remainder = (coefficient % divisor).abs();
        let half = divisor / 2;
        let round_up = remainder > half || (remainder == half && quotient % 2 != 0);
        coefficient = if round_up { quotient + coefficient.signum() } else { quotient };
        scale -= drop as i64;
        if coefficient.unsigned_abs() == POW10[PRECISION as usize] as u128 {
            coefficient /= 10;
            scale -= 1;
        }
    }
    if scale > i64::from(Decimal::MAX_SCALE) {
        let excess = (scale - i64::from(Decimal::MAX_SCALE)) as usize;
        if excess >= POW10.len() || coefficient % POW10[excess] != 0 {
            return Err(unsupported());
        }
        coefficient /= POW10[excess];
        scale = i64::from(Decimal::MAX_SCALE);
    }
    if scale < 0 {
        return Err(unsupported());
    }
    Decimal::try_from_i128_with_scale(coefficient, scale as u32).map_err(|_| unsupported())
}

/// Exact `a + b` (then context rounding).
fn exact_add(a: Decimal, b: Decimal) -> PyResult<Decimal> {
    let scale = a.scale().max(b.scale());
    let align = |d: Decimal| d.mantissa().checked_mul(POW10[(scale - d.scale()) as usize]);
    let sum = align(a).zip(align(b)).and_then(|(x, y)| x.checked_add(y)).ok_or_else(unsupported)?;
    context_result(sum, i64::from(scale))
}

/// Exact `a * b` (then context rounding).
fn exact_mul(a: Decimal, b: Decimal) -> PyResult<Decimal> {
    let product = a.mantissa().checked_mul(b.mantissa()).ok_or_else(unsupported)?;
    context_result(product, i64::from(a.scale()) + i64::from(b.scale()))
}

impl PyDecimal {
    pub fn zero() -> Self {
        PyDecimal::Finite(Decimal::ZERO)
    }

    /// `Decimal(int)`.
    pub fn from_int(value: i128) -> PyResult<Self> {
        Decimal::try_from_i128_with_scale(value, 0)
            .map(PyDecimal::Finite)
            .map_err(|_| PyError::unsupported("integer beyond Decimal's 96-bit coefficient"))
    }

    /// `Decimal(str(x))` for a float `x` (the repr's digits, exactly).
    pub fn from_float_repr(value: f64) -> PyResult<Self> {
        if value.is_nan() {
            return Ok(PyDecimal::NaN { signaling: false, negative: false });
        }
        if value.is_infinite() {
            return Ok(PyDecimal::Infinity { negative: value < 0.0 });
        }
        let (digits, exponent) = shortest_digits(value);
        let coefficient: i128 = digits.parse().expect("digits");
        let coefficient = if value.is_sign_negative() { -coefficient } else { coefficient };
        let exponent10 = exponent - (digits.len() as i32 - 1);
        Self::from_parts(coefficient, exponent10)
    }

    fn from_parts(coefficient: i128, exponent10: i32) -> PyResult<Self> {
        let unsupported = || PyError::unsupported("Decimal outside rust_decimal's range");
        if exponent10 >= 0 {
            let factor = 10i128.checked_pow(exponent10 as u32).ok_or_else(unsupported)?;
            let value = coefficient.checked_mul(factor).ok_or_else(unsupported)?;
            Decimal::try_from_i128_with_scale(value, 0).map(PyDecimal::Finite).map_err(|_| unsupported())
        } else {
            // More than 28 fractional digits: only exact trailing zeros may go
            // (value preserved; Python's printed exponent is not).
            let (mut coefficient, mut scale) = (coefficient, (-exponent10) as u32);
            while scale > Decimal::MAX_SCALE && coefficient % 10 == 0 {
                coefficient /= 10;
                scale -= 1;
            }
            if scale > Decimal::MAX_SCALE {
                return Err(unsupported());
            }
            Decimal::try_from_i128_with_scale(coefficient, scale).map(PyDecimal::Finite).map_err(|_| unsupported())
        }
    }

    /// `Decimal(text)` for the forms `str(Decimal)` produces (plain or
    /// scientific notation, `NaN`, `sNaN`, `Infinity`, optional sign).
    pub fn parse(text: &str) -> PyResult<Self> {
        let invalid = || PyError::new(PyErrorKind::InvalidOperation, format!("[<class 'decimal.ConversionSyntax'>] {text:?}"));
        let trimmed = text.trim();
        let (negative, body) = match trimmed.as_bytes().first() {
            Some(b'-') => (true, &trimmed[1..]),
            Some(b'+') => (false, &trimmed[1..]),
            _ => (false, trimmed),
        };
        let lower = body.to_ascii_lowercase();
        match lower.as_str() {
            "inf" | "infinity" => return Ok(PyDecimal::Infinity { negative }),
            "nan" => return Ok(PyDecimal::NaN { signaling: false, negative }),
            "snan" => return Ok(PyDecimal::NaN { signaling: true, negative }),
            _ => {}
        }
        let (mantissa, exponent) = match lower.split_once('e') {
            Some((mantissa, exponent)) => (mantissa, exponent.parse::<i32>().map_err(|_| invalid())?),
            None => (lower.as_str(), 0),
        };
        let (integer, fraction) = mantissa.split_once('.').unwrap_or((mantissa, ""));
        if integer.is_empty() && fraction.is_empty()
            || !integer.bytes().chain(fraction.bytes()).all(|b| b.is_ascii_digit())
        {
            return Err(invalid());
        }
        let digits = format!("{integer}{fraction}");
        let significant = digits.trim_start_matches('0');
        if significant.len() > 38 {
            return Err(PyError::unsupported("Decimal coefficient beyond 38 digits"));
        }
        let coefficient: i128 = if significant.is_empty() { 0 } else { significant.parse().map_err(|_| invalid())? };
        let exponent10 = exponent - fraction.len() as i32;
        let mut value = Self::from_parts(coefficient, exponent10)?;
        if negative {
            if let PyDecimal::Finite(ref mut d) = value {
                d.set_sign_negative(true);
            }
        }
        Ok(value)
    }

    pub fn is_finite(self) -> bool {
        matches!(self, PyDecimal::Finite(_))
    }

    pub fn finite(self) -> Option<Decimal> {
        match self {
            PyDecimal::Finite(d) => Some(d),
            _ => None,
        }
    }

    /// Python truthiness: zero is false, specials are true.
    pub fn truthy(self) -> bool {
        match self {
            PyDecimal::Finite(d) => !d.is_zero(),
            _ => true,
        }
    }

    pub fn negate(self) -> Self {
        match self {
            PyDecimal::Finite(d) => PyDecimal::Finite(-d),
            PyDecimal::NaN { signaling, negative } => PyDecimal::NaN { signaling, negative: !negative },
            PyDecimal::Infinity { negative } => PyDecimal::Infinity { negative: !negative },
        }
    }

    pub fn abs(self) -> Self {
        match self {
            PyDecimal::Finite(d) => PyDecimal::Finite(d.abs()),
            PyDecimal::NaN { signaling, .. } => PyDecimal::NaN { signaling, negative: false },
            PyDecimal::Infinity { .. } => PyDecimal::Infinity { negative: false },
        }
    }

    fn nan_operand(self, other: Self) -> PyResult<Option<Self>> {
        for value in [self, other] {
            if let PyDecimal::NaN { signaling: true, .. } = value {
                return Err(invalid_operation("sNaN operand"));
            }
        }
        for value in [self, other] {
            if let PyDecimal::NaN { negative, .. } = value {
                return Ok(Some(PyDecimal::NaN { signaling: false, negative }));
            }
        }
        Ok(None)
    }

    /// `self + other` in the default context (`+` raises in Python, so this returns a `PyResult`).
    pub fn plus(self, other: Self) -> PyResult<Self> {
        if let Some(nan) = self.nan_operand(other)? {
            return Ok(nan);
        }
        match (self, other) {
            (PyDecimal::Infinity { negative: a }, PyDecimal::Infinity { negative: b }) => {
                if a == b {
                    Ok(self)
                } else {
                    Err(invalid_operation("-INF + INF"))
                }
            }
            (PyDecimal::Infinity { .. }, _) => Ok(self),
            (_, PyDecimal::Infinity { .. }) => Ok(other),
            (PyDecimal::Finite(a), PyDecimal::Finite(b)) => Ok(PyDecimal::Finite(exact_add(a, b)?)),
            _ => unreachable!("NaN handled above"),
        }
    }

    /// `self - other` in the default context.
    pub fn minus(self, other: Self) -> PyResult<Self> {
        if let Some(nan) = self.nan_operand(other)? {
            return Ok(nan);
        }
        self.plus(other.negate())
    }

    /// `self * other` in the default context.
    pub fn times(self, other: Self) -> PyResult<Self> {
        if let Some(nan) = self.nan_operand(other)? {
            return Ok(nan);
        }
        match (self, other) {
            (PyDecimal::Finite(a), PyDecimal::Finite(b)) => Ok(PyDecimal::Finite(exact_mul(a, b)?)),
            (PyDecimal::Infinity { negative: a }, PyDecimal::Infinity { negative: b }) => {
                Ok(PyDecimal::Infinity { negative: a != b })
            }
            (PyDecimal::Infinity { negative }, PyDecimal::Finite(d)) | (PyDecimal::Finite(d), PyDecimal::Infinity { negative }) => {
                if d.is_zero() {
                    Err(invalid_operation("0 * INF"))
                } else {
                    Ok(PyDecimal::Infinity { negative: negative != d.is_sign_negative() })
                }
            }
            _ => unreachable!("NaN handled above"),
        }
    }

    /// Ordering comparison (`<`, `>`, ...): NaN operands raise InvalidOperation.
    pub fn compare(self, other: Self) -> PyResult<Ordering> {
        let rank = |value: Self| -> PyResult<(i8, Decimal)> {
            match value {
                PyDecimal::NaN { .. } => Err(invalid_operation("comparison involving NaN")),
                PyDecimal::Infinity { negative: true } => Ok((-1, Decimal::ZERO)),
                PyDecimal::Infinity { negative: false } => Ok((1, Decimal::ZERO)),
                PyDecimal::Finite(d) => Ok((0, d)),
            }
        };
        let (a, b) = (rank(self)?, rank(other)?);
        Ok(a.0.cmp(&b.0).then(a.1.cmp(&b.1)))
    }

    /// `==` (never raises; NaN is unequal to everything).
    pub fn equals(self, other: Self) -> bool {
        match (self, other) {
            (PyDecimal::Finite(a), PyDecimal::Finite(b)) => a == b,
            (PyDecimal::Infinity { negative: a }, PyDecimal::Infinity { negative: b }) => a == b,
            _ => false,
        }
    }

    /// `float(d)`: correctly rounded; signaling NaN raises ValueError.
    pub fn to_f64(self) -> PyResult<f64> {
        match self {
            PyDecimal::Finite(d) => Ok(d.to_string().parse::<f64>().expect("decimal text parses as f64")),
            PyDecimal::Infinity { negative } => Ok(if negative { f64::NEG_INFINITY } else { f64::INFINITY }),
            PyDecimal::NaN { signaling: true, .. } => Err(PyError::value("cannot convert signaling NaN to float")),
            PyDecimal::NaN { negative, .. } => Ok(if negative { -f64::NAN } else { f64::NAN }),
        }
    }

    /// `str(d)` exactly as Python prints it.
    pub fn to_py_string(self) -> String {
        match self {
            PyDecimal::NaN { signaling, negative } => {
                format!("{}{}", if negative { "-" } else { "" }, if signaling { "sNaN" } else { "NaN" })
            }
            PyDecimal::Infinity { negative } => format!("{}Infinity", if negative { "-" } else { "" }),
            PyDecimal::Finite(d) => {
                let digits = d.mantissa().unsigned_abs().to_string();
                let exponent = -(d.scale() as i64);
                let leftdigits = exponent + digits.len() as i64;
                let dotplace = if exponent <= 0 && leftdigits > -6 { leftdigits } else { 1 };
                let mut out = String::new();
                if d.is_sign_negative() {
                    out.push('-');
                }
                if dotplace <= 0 {
                    out.push_str("0.");
                    out.push_str(&"0".repeat((-dotplace) as usize));
                    out.push_str(&digits);
                } else if dotplace >= digits.len() as i64 {
                    out.push_str(&digits);
                    out.push_str(&"0".repeat((dotplace - digits.len() as i64) as usize));
                } else {
                    out.push_str(&digits[..dotplace as usize]);
                    out.push('.');
                    out.push_str(&digits[dotplace as usize..]);
                }
                if leftdigits != dotplace {
                    out.push_str(&format!("E{:+}", leftdigits - dotplace));
                }
                out
            }
        }
    }
}

impl FromStr for PyDecimal {
    type Err = PyError;

    fn from_str(text: &str) -> PyResult<Self> {
        PyDecimal::parse(text)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn d(text: &str) -> PyDecimal {
        PyDecimal::parse(text).unwrap()
    }

    #[test]
    fn str_matches_python_for_plain_and_scientific_forms() {
        assert_eq!(d("130.0").to_py_string(), "130.0");
        assert_eq!(d("0.0000001").to_py_string(), "1E-7");
        assert_eq!(d("0.000001").to_py_string(), "0.000001");
        assert_eq!(d("-0.00").to_py_string(), "-0.00");
        assert_eq!(d("1E-7").to_py_string(), "1E-7");
        assert_eq!(d("sNaN").to_py_string(), "sNaN");
    }

    #[test]
    fn infinities_and_signaling_nans_follow_the_default_context_traps() {
        let inf = d("Infinity");
        assert_eq!(inf.minus(inf).unwrap_err().class_name(), "InvalidOperation");
        assert_eq!(d("sNaN").plus(d("1")).unwrap_err().class_name(), "InvalidOperation");
        assert!(matches!(d("NaN").plus(d("1")).unwrap(), PyDecimal::NaN { .. }));
    }
}
