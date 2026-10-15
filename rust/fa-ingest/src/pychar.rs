//! CPython character classes used by `re` (str patterns) and `str` methods,
//! from tables generated out of the golden interpreter (tools/gen_pychar.py).

#[path = "pychar_tables.rs"]
mod tables;

fn in_table(table: &[(u32, u32)], ch: char) -> bool {
    let code = ch as u32;
    table
        .binary_search_by(|&(lo, hi)| {
            if hi < code {
                std::cmp::Ordering::Less
            } else if lo > code {
                std::cmp::Ordering::Greater
            } else {
                std::cmp::Ordering::Equal
            }
        })
        .is_ok()
}

/// `re` `\w` for str patterns (`str.isalnum()` or `_`).
pub fn is_word(ch: char) -> bool {
    if ch.is_ascii() {
        return ch.is_ascii_alphanumeric() || ch == '_';
    }
    in_table(tables::WORD, ch)
}

/// `re` `\s` and `str.isspace()` (the generator checks they agree).
pub fn is_space(ch: char) -> bool {
    in_table(tables::SPACE, ch)
}

/// `re` `\d` for str patterns (Unicode decimal digits).
pub fn is_digit(ch: char) -> bool {
    if ch.is_ascii() {
        return ch.is_ascii_digit();
    }
    in_table(tables::DIGIT, ch)
}

/// `str.isprintable()`.
pub fn is_printable(ch: char) -> bool {
    !in_table(tables::NONPRINTABLE, ch)
}

/// Does `ch` match the ASCII letter `letter` (lowercase) under `re.IGNORECASE`?
pub fn letter_ignorecase(letter: u8, ch: char) -> bool {
    debug_assert!(letter.is_ascii_lowercase());
    if ch.is_ascii() {
        return ch.to_ascii_lowercase() as u8 == letter;
    }
    tables::ignorecase_extra(letter, ch)
}

/// `str.strip()` with no arguments.
pub fn py_strip(text: &str) -> &str {
    text.trim_matches(is_space)
}
