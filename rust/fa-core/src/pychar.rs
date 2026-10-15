//! Python `str` character predicates (`\d`, `\w`, `isspace`, `strip`, `int`).
//!
//! Rust's `char::is_numeric`/`is_alphanumeric`/`is_whitespace` use different
//! Unicode properties than CPython, so the tables are generated from Python
//! itself (`src/unicode_tables.rs`).

use crate::error::{PyError, PyResult};
use crate::unicode_tables::{CALENDAR_FOLDS, DECIMAL_ZEROS, WHITESPACE, WORD_RANGES};

/// The decimal value of a character Python's `\d` matches (`str.isdecimal()`).
pub fn decimal_value(c: char) -> Option<u32> {
    let code = c as u32;
    let index = DECIMAL_ZEROS.partition_point(|&zero| zero <= code);
    let zero = *DECIMAL_ZEROS.get(index.checked_sub(1)?)?;
    (code - zero < 10).then_some(code - zero)
}

/// `str.isspace()` for one character.
pub fn is_space(c: char) -> bool {
    WHITESPACE.binary_search(&(c as u32)).is_ok()
}

/// Python's `\w` in a `str` pattern (`str.isalnum()` or `_`).
pub fn is_word(c: char) -> bool {
    let code = c as u32;
    let index = WORD_RANGES.partition_point(|&(start, _)| start <= code);
    index > 0 && code <= WORD_RANGES[index - 1].1
}

/// `str.strip()` with no arguments.
pub fn strip(text: &str) -> &str {
    text.trim_matches(is_space)
}

/// Whether `re.IGNORECASE` lets pattern letter `letter` (one of "calendar")
/// match `c`.
pub(crate) fn calendar_letter_matches(letter: char, c: char) -> bool {
    CALENDAR_FOLDS
        .iter()
        .find(|(candidate, _)| *candidate == letter)
        .is_some_and(|(_, folds)| folds.contains(&(c as u32)))
}

/// Whitespace `int()` and `float()` skip: Unicode spaces are first mapped to
/// ASCII space, then only ASCII ` \t\n\v\f\r` are skipped. U+001C..U+001F
/// are whitespace to `str.strip()` but not to `int()`.
fn is_number_space(c: char) -> bool {
    if c.is_ascii() {
        matches!(c, ' ' | '\t' | '\n' | '\x0b' | '\x0c' | '\r')
    } else {
        is_space(c)
    }
}

/// Python `int(text)` (base 10): optional surrounding whitespace, an optional
/// sign, decimal digits of any script, single underscores between digits.
pub fn parse_int(text: &str) -> PyResult<i128> {
    let invalid = || PyError::value(format!("invalid literal for int() with base 10: {text:?}"));
    let body = text.trim_matches(is_number_space);
    let (negative, digits) = match body.chars().next() {
        Some('-') => (true, &body[1..]),
        Some('+') => (false, &body[1..]),
        _ => (false, body),
    };
    if digits.is_empty() {
        return Err(invalid());
    }
    let mut value: i128 = 0;
    let mut previous_underscore = true; // no leading underscore
    for c in digits.chars() {
        if c == '_' {
            if previous_underscore {
                return Err(invalid());
            }
            previous_underscore = true;
            continue;
        }
        let digit = decimal_value(c).ok_or_else(invalid)?;
        previous_underscore = false;
        value = value
            .checked_mul(10)
            .and_then(|v| v.checked_add(i128::from(digit)))
            .ok_or_else(|| PyError::unsupported("integer beyond i128"))?;
    }
    if previous_underscore {
        return Err(invalid());
    }
    Ok(if negative { -value } else { value })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unicode_digits_have_python_decimal_values() {
        assert_eq!(decimal_value('7'), Some(7));
        assert_eq!(decimal_value('\u{0669}'), Some(9)); // ARABIC-INDIC DIGIT NINE
        assert_eq!(decimal_value('\u{FF12}'), Some(2)); // FULLWIDTH DIGIT TWO
        assert_eq!(decimal_value('\u{00B2}'), None); // superscript two is not decimal
        assert_eq!(decimal_value('a'), None);
    }

    #[test]
    fn word_characters_follow_python_not_rust() {
        assert!(is_word('_') && is_word('é') && is_word('7'));
        assert!(!is_word('\u{0301}')); // combining acute: not alnum in Python
        assert!(!is_word('-'));
    }

    #[test]
    fn int_strips_unicode_whitespace_and_rejects_blank_text() {
        assert_eq!(parse_int(" 0").unwrap(), 0);
        assert_eq!(parse_int("26\u{3000}").unwrap(), 26);
        assert_eq!(parse_int("-1_000").unwrap(), -1000);
        assert_eq!(parse_int("  ").unwrap_err().class_name(), "ValueError");
        assert_eq!(parse_int("\u{1c}5").unwrap_err().class_name(), "ValueError");
        assert_eq!(parse_int("FY2025").unwrap_err().class_name(), "ValueError");
    }
}
