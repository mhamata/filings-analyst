//! `repr(float)`: CPython's `_Py_dg_dtoa` mode 0 digits (shortest round-trip,
//! nearest, ties to even), laid out the way CPython's
//! `float_repr_style = 'short'` does: exponent form when the decimal point
//! position is below -3 or above 16, otherwise fixed with a trailing `.0`.

/// Python's `repr(x)` for any float.
pub fn repr(value: f64) -> String {
    if value.is_nan() {
        return "nan".to_string();
    }
    if value.is_infinite() {
        return if value > 0.0 { "inf".to_string() } else { "-inf".to_string() };
    }
    if value == 0.0 {
        return if value.is_sign_negative() { "-0.0".to_string() } else { "0.0".to_string() };
    }
    let mut scientific = format!("{value:e}");
    // Python's dtoa (mode 0) returns, among the shortest strings that round-trip,
    // the one nearest the exact value, breaking exact ties to even. Rust's
    // shortest search can return the other candidate of a tie (2**-25 prints
    // ...313e-8, Python ...312e-08). The correctly rounded string of the same
    // length (Rust's exact formatting rounds half to even) is Python's answer
    // whenever it still round-trips.
    let shortest_digits = scientific.split_once('e').map_or(0, |(mantissa, _)| {
        mantissa.chars().filter(char::is_ascii_digit).count()
    });
    if shortest_digits > 1 {
        let nearest = format!("{value:.precision$e}", precision = shortest_digits - 1);
        if nearest != scientific && nearest.parse::<f64>() == Ok(value) {
            scientific = nearest;
        }
    }
    let (mantissa, exponent) = scientific.split_once('e').expect("LowerExp has an exponent");
    let exponent: i32 = exponent.parse().expect("exponent");
    let negative = mantissa.starts_with('-');
    let digits: String = mantissa.chars().filter(char::is_ascii_digit).collect();
    // value = 0.d1d2... * 10^decpt
    let decpt = exponent + 1;
    let mut out = String::with_capacity(digits.len() + 8);
    if negative {
        out.push('-');
    }
    if decpt <= -4 || decpt > 16 {
        out.push_str(&digits[..1]);
        if digits.len() > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        out.push('e');
        let shown = decpt - 1;
        out.push(if shown < 0 { '-' } else { '+' });
        let magnitude = shown.unsigned_abs();
        if magnitude < 10 {
            out.push('0');
        }
        out.push_str(&magnitude.to_string());
    } else if decpt <= 0 {
        out.push_str("0.");
        for _ in 0..(-decpt) {
            out.push('0');
        }
        out.push_str(&digits);
    } else {
        let point = decpt as usize;
        if point >= digits.len() {
            out.push_str(&digits);
            for _ in 0..(point - digits.len()) {
                out.push('0');
            }
            out.push_str(".0");
        } else {
            out.push_str(&digits[..point]);
            out.push('.');
            out.push_str(&digits[point..]);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::repr;

    #[test]
    fn matches_cpython_layout() {
        let cases = [
            (15000000.0, "15000000.0"),
            (-0.0, "-0.0"),
            (0.1, "0.1"),
            (1.0000000000000002, "1.0000000000000002"),
            (-4.2e-05, "-4.2e-05"),
            (1e16, "1e+16"),
            (1234567890123456.0, "1234567890123456.0"),
            (0.0001, "0.0001"),
            (1.5e-5, "1.5e-05"),
            (1e100, "1e+100"),
            (5e-324, "5e-324"),
            (1.7976931348623157e308, "1.7976931348623157e+308"),
            (123.456, "123.456"),
            (2.98023223876953125e-08, "2.9802322387695312e-08"),
            (2039926101260506.3, "2039926101260506.2"),
        ];
        for (value, expected) in cases {
            assert_eq!(repr(value), expected, "{value:?}");
        }
    }
}
