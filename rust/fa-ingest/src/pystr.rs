//! Python `str` semantics the section split and the chunker rely on:
//! `splitlines`, `strip(chars)`, code-point `len`, and the case predicates
//! `isupper` / `istitle` (CPython's UPPER, LOWER and TITLE character flags,
//! generated from the golden interpreter by tools/gen_pystr.py).
//!
//! Whitespace (`str.strip()` and `re` `\s`) and the `re` classes come from
//! [`crate::pychar`].

#[path = "pystr_tables.rs"]
mod tables;

use crate::pychar;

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

/// CPython `Py_UNICODE_ISUPPER` (the Unicode `Uppercase` property); also
/// one-character `str.isupper()`.
pub fn char_is_upper(ch: char) -> bool {
    if ch.is_ascii() {
        return ch.is_ascii_uppercase();
    }
    in_table(tables::UPPER, ch)
}

/// CPython `Py_UNICODE_ISLOWER` (the Unicode `Lowercase` property).
pub fn char_is_lower(ch: char) -> bool {
    if ch.is_ascii() {
        return ch.is_ascii_lowercase();
    }
    in_table(tables::LOWER, ch)
}

/// CPython `Py_UNICODE_ISTITLE` (general category `Lt`).
pub fn char_is_title(ch: char) -> bool {
    !ch.is_ascii() && in_table(tables::TITLE, ch)
}

/// `str.isupper()`: no lowercase or titlecase character, at least one uppercase one.
pub fn isupper(text: &str) -> bool {
    let mut cased = false;
    for ch in text.chars() {
        if char_is_lower(ch) || char_is_title(ch) {
            return false;
        }
        cased |= char_is_upper(ch);
    }
    cased
}

/// `str.istitle()`: uppercase and titlecase characters only after uncased
/// ones, lowercase ones only after cased ones, at least one cased character.
pub fn istitle(text: &str) -> bool {
    let mut cased = false;
    let mut previous_is_cased = false;
    for ch in text.chars() {
        if char_is_upper(ch) || char_is_title(ch) {
            if previous_is_cased {
                return false;
            }
            previous_is_cased = true;
            cased = true;
        } else if char_is_lower(ch) {
            if !previous_is_cased {
                return false;
            }
            previous_is_cased = true;
            cased = true;
        } else {
            previous_is_cased = false;
        }
    }
    cased
}

/// `len(text)`: code points.
pub fn char_len(text: &str) -> usize {
    text.bytes().filter(|&byte| (byte & 0xC0) != 0x80).count()
}

/// `str.strip()` with no arguments (Python whitespace).
pub fn strip(text: &str) -> &str {
    pychar::py_strip(text)
}

/// `str.strip(chars)`.
pub fn strip_chars<'a>(text: &'a str, chars: &str) -> &'a str {
    text.trim_matches(|ch: char| chars.contains(ch))
}

/// Byte length of a Python line terminator starting at `bytes[at]`, if any:
/// `\n`, `\r`, `\r\n`, `\x0b`, `\x0c`, `\x1c`, `\x1d`, `\x1e`, `\x85`,
/// ` `, ` ` (the `str.splitlines` set).
fn terminator_len(bytes: &[u8], at: usize) -> Option<usize> {
    match bytes[at] {
        b'\r' => Some(if bytes.get(at + 1) == Some(&b'\n') { 2 } else { 1 }),
        b'\n' | 0x0b | 0x0c | 0x1c | 0x1d | 0x1e => Some(1),
        0xC2 if bytes.get(at + 1) == Some(&0x85) => Some(2),
        0xE2 if bytes.get(at + 1) == Some(&0x80) && matches!(bytes.get(at + 2), Some(0xA8 | 0xA9)) => Some(3),
        _ => None,
    }
}

/// One line of [`splitlines`]: the byte range of its content and the byte
/// length of its terminator (0 for a final line without one).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Line {
    pub start: usize,
    pub end: usize,
    pub terminator: usize,
}

impl Line {
    /// The line without its terminator (`splitlines()`).
    pub fn text<'a>(&self, source: &'a str) -> &'a str {
        &source[self.start..self.end]
    }

    /// The line with its terminator (`splitlines(keepends=True)`).
    pub fn with_end<'a>(&self, source: &'a str) -> &'a str {
        &source[self.start..self.end + self.terminator]
    }
}

/// `str.splitlines()`: no empty line after a final terminator, none for "".
pub fn splitlines(text: &str) -> Vec<Line> {
    let bytes = text.as_bytes();
    let mut lines = Vec::new();
    let mut start = 0;
    let mut at = 0;
    while at < bytes.len() {
        // Every terminator starts with a byte below 0x20, 0xC2 or 0xE2.
        let byte = bytes[at];
        if byte < 0x20 || byte == 0xC2 || byte == 0xE2 {
            if let Some(length) = terminator_len(bytes, at) {
                lines.push(Line { start, end: at, terminator: length });
                at += length;
                start = at;
                continue;
            }
        }
        at += 1;
    }
    if start < bytes.len() {
        lines.push(Line { start, end: bytes.len(), terminator: 0 });
    }
    lines
}

/// Iterate `text.split("\n")` with each piece's byte offset.
pub fn split_newline(text: &str) -> impl Iterator<Item = (usize, &str)> {
    let mut offset = 0;
    text.split('\n').map(move |piece| {
        let start = offset;
        offset += piece.len() + 1;
        (start, piece)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitlines_matches_python() {
        let text = "a\nb\r\nc\rd\x0be\x0cf\x1cg\x1dh\x1ei\u{85}j\u{2028}k\u{2029}l\n";
        let lines: Vec<&str> = splitlines(text).iter().map(|line| line.text(text)).collect();
        assert_eq!(lines, ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l"]);
        assert!(splitlines("").is_empty());
        assert_eq!(splitlines("\n").len(), 1);
        let kept: Vec<&str> = splitlines("x\r\n\ny").iter().map(|line| line.with_end("x\r\n\ny")).collect();
        assert_eq!(kept, ["x\r\n", "\n", "y"]);
    }

    #[test]
    fn case_predicates_match_python() {
        assert!(isupper("RESULTS OF OPERATIONS 2025"));
        assert!(!isupper("2025"));
        assert!(istitle("Results Of Operations"));
        assert!(!istitle("Results of Operations"));
        assert!(istitle("Q3 2025 Highlights"));
        assert!(!istitle("iPhone Sales"));
        assert!(istitle("\u{01C5}ungla"));
        assert!(char_is_upper('\u{0130}') && char_is_lower('\u{0131}'));
    }

    #[test]
    fn strip_chars_and_len() {
        assert_eq!(strip_chars(" .Risk Factors.: ", " .:-"), "Risk Factors");
        assert_eq!(char_len("é—x"), 3);
    }
}
