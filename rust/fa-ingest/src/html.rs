//! `fa.parse.html_to_text`: filing HTML to the normalized text the section
//! split and the chunker read.
//!
//! The Python, step by step, on BeautifulSoup's lxml tree ([`crate::html_tree`]):
//!
//! 1. decompose every `script`, `style`, `ix:header` and `head`, then every
//!    element whose `style` matches `display\s*:\s*none` (IGNORECASE);
//! 2. replace each `table` with `"\n" + _table_to_text(table) + "\n"` (the
//!    outermost table wins; a nested table is replaced inside the detached
//!    outer one, so only the outer text survives);
//! 3. insert `"\n"` before and after every remaining `p`, `div`, `br`, `li`,
//!    `h1`–`h4` and `tr`;
//! 4. `soup.get_text()`, then: `\xa0` to space; per `splitlines()` line,
//!    `[ \t\xa0]+` to one space and `strip()`; `\n{3,}` to `\n\n`; remove
//!    `(?im)^\s*table of contents\s*$` and `(?im)^\s*\d{1,3}\s*$` matches;
//!    `strip()`.
//!
//! Removal and replacement become skips over the pre-order arena, so steps
//! 1–4 are one walk. The regexes are hand-written matchers with CPython `re`
//! semantics (Unicode `\s`, `\d`, `\w`; IGNORECASE letter equivalents such as
//! `ſ` for `s`; `^`/`$` only at `\n`), each with the backtracking argument in
//! its comment.

use crate::html_tree::{self, Name, Node, Soup};
use crate::pychar::{is_digit, is_space, is_word, letter_ignorecase, py_strip};
use crate::pystr::splitlines;

/// `fa.parse.html_to_text(html)`.
pub fn html_to_text(html: &str) -> String {
    let soup = html_tree::parse(html);
    normalize(&soup_text(&soup))
}

/// Steps 1–4 on an already built tree (see [`html_tree::Soup::new`]).
pub fn soup_to_text(soup: &Soup) -> String {
    normalize(&soup_text(soup))
}

/// Step 1: is this element decomposed (with its subtree)?
fn removed(name: Name, style: Option<&str>) -> bool {
    matches!(name, Name::Script | Name::Style | Name::IxHeader | Name::Head) || style.is_some_and(display_none)
}

/// Indices of in-tree elements in `lo..hi` that `want` accepts, in document order.
fn find_all(soup: &Soup, lo: usize, hi: usize, want: impl Fn(Name) -> bool) -> Vec<usize> {
    let mut found = Vec::new();
    let mut at = lo;
    while at < hi {
        match &soup.nodes[at] {
            Node::Element { name, style, end, .. } => {
                if removed(*name, style.as_deref()) {
                    at = *end as usize;
                    continue;
                }
                if want(*name) {
                    found.push(at);
                }
                at += 1;
            }
            Node::Text { .. } => at += 1,
        }
    }
    found
}

/// `tag.get_text(" ", strip=True)` over the in-tree subtree of `idx`.
fn get_text_stripped(soup: &Soup, idx: usize) -> String {
    let mut out = String::new();
    let (mut at, hi) = (idx + 1, soup.end(idx));
    while at < hi {
        match &soup.nodes[at] {
            Node::Element { name, style, end, .. } => {
                at = if removed(*name, style.as_deref()) { *end as usize } else { at + 1 };
            }
            Node::Text { start, len, plain } => {
                if *plain {
                    let piece = py_strip(soup.str_of(*start, *len));
                    if !piece.is_empty() {
                        if !out.is_empty() {
                            out.push(' ');
                        }
                        out.push_str(piece);
                    }
                }
                at += 1;
            }
        }
    }
    out
}

/// `WHITESPACE_RE.sub(" ", text)` with `WHITESPACE_RE = [ \t\xa0]+`.
fn collapse_spaces(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut in_run = false;
    for ch in text.chars() {
        if matches!(ch, ' ' | '\t' | '\u{a0}') {
            if !in_run {
                out.push(' ');
            }
            in_run = true;
        } else {
            out.push(ch);
            in_run = false;
        }
    }
    out
}

/// `_table_to_text(table)`.
fn table_text(soup: &Soup, table: usize) -> String {
    let mut rows: Vec<String> = Vec::new();
    for tr in find_all(soup, table + 1, soup.end(table), |name| name == Name::Tr) {
        let mut cells: Vec<String> = Vec::new();
        for (position, cell) in find_all(soup, tr + 1, soup.end(tr), |name| matches!(name, Name::Td | Name::Th))
            .into_iter()
            .enumerate()
        {
            let text = collapse_spaces(&get_text_stripped(soup, cell));
            if matches!(text.as_str(), ")" | "%" | ")%" | "%)") {
                if let Some(last) = cells.last_mut() {
                    last.push_str(&text);
                }
                continue;
            }
            if text.is_empty() || text == "$" {
                continue;
            }
            let mut repeat = 1;
            if position > 0 && text.chars().count() <= 40 && span_header(&text) {
                let colspan = match &soup.nodes[cell] {
                    Node::Element { colspan, .. } => colspan.as_deref(),
                    Node::Text { .. } => None,
                };
                // int(cell.get("colspan", 1)); TypeError/ValueError give 1.
                repeat = match colspan {
                    None => 1,
                    Some(value) => py_int_clamped(value).unwrap_or(1),
                };
            }
            for _ in 0..repeat {
                cells.push(text.clone());
            }
        }
        if !cells.is_empty() {
            rows.push(cells.join(" | "));
        }
    }
    rows.join("\n")
}

/// Steps 1–3 and `soup.get_text()`.
fn soup_text(soup: &Soup) -> String {
    let mut out = String::with_capacity(soup.text.len() + soup.text.len() / 8);
    // Open elements still to close: (end index, emits "\n" when closed).
    let mut open: Vec<(usize, bool)> = Vec::new();
    let mut at = 1;
    let total = soup.nodes.len();
    while at < total {
        while let Some(&(end, block)) = open.last() {
            if at < end {
                break;
            }
            if block {
                out.push('\n');
            }
            open.pop();
        }
        match &soup.nodes[at] {
            Node::Text { start, len, plain } => {
                if *plain {
                    out.push_str(soup.str_of(*start, *len));
                }
                at += 1;
            }
            Node::Element { name, style, end, .. } => {
                let end = *end as usize;
                if removed(*name, style.as_deref()) {
                    at = end;
                    continue;
                }
                if *name == Name::Table {
                    out.push('\n');
                    out.push_str(&table_text(soup, at));
                    out.push('\n');
                    at = end;
                    continue;
                }
                let block = matches!(name, Name::Block | Name::Tr);
                if block {
                    out.push('\n');
                }
                open.push((end, block));
                at += 1;
            }
        }
    }
    while let Some((_, block)) = open.pop() {
        if block {
            out.push('\n');
        }
    }
    out
}

/// Step 4 after `get_text()`.
fn normalize(raw: &str) -> String {
    let text = raw.replace('\u{a0}', " ");
    let mut joined = String::with_capacity(text.len());
    for (i, line) in splitlines(&text).iter().enumerate() {
        if i > 0 {
            joined.push('\n');
        }
        joined.push_str(py_strip(&collapse_spaces(line.text(&text))));
    }
    let text = collapse_blank_lines(&joined);
    let text = sub_line_pattern(&text, toc_literal);
    let text = sub_line_pattern(&text, page_digits);
    py_strip(&text).to_string()
}

/// `BLANK_LINES_RE.sub("\n\n", text)` with `BLANK_LINES_RE = \n{3,}`.
fn collapse_blank_lines(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut run = 0usize;
    for ch in text.chars() {
        if ch == '\n' {
            run += 1;
            continue;
        }
        out.push_str(if run >= 3 { "\n\n" } else { &"\n\n"[..run] });
        run = 0;
        out.push(ch);
    }
    out.push_str(if run >= 3 { "\n\n" } else { &"\n\n"[..run] });
    out
}

/// End (byte offset) of the maximal run of `re` `\s` from `at`.
fn space_run(text: &str, at: usize) -> usize {
    text[at..].char_indices().find(|&(_, ch)| !is_space(ch)).map_or(text.len(), |(offset, _)| at + offset)
}

/// `re.sub("", text)` for `(?im)^\s*BODY\s*$`, where BODY never starts or ends
/// with whitespace and `body(text, at)` returns BODY's end if it matches at `at`.
///
/// Why one candidate per line start suffices: `^` holds only at 0 or after
/// `\n`. The leading `\s*` must stop where BODY starts, and BODY's first
/// character is not whitespace, so only the maximal run can work. The trailing
/// `\s*` is greedy and `$` needs the end of the string or a following `\n`, so
/// the match ends at the end of the string if the run reaches it, else at the
/// last `\n` inside the run (the run ends at a non-space, which is not `\n`).
/// After a match the scan resumes at its end, as `re.sub` does.
fn sub_line_pattern(text: &str, body: fn(&str, usize) -> Option<usize>) -> String {
    let bytes = text.as_bytes();
    let mut out = String::with_capacity(text.len());
    let mut copied = 0;
    let mut start = 0;
    loop {
        if start > text.len() {
            break;
        }
        if start == 0 || bytes[start - 1] == b'\n' {
            let lead = space_run(text, start);
            if let Some(after) = body(text, lead) {
                let tail = space_run(text, after);
                let end = if tail == text.len() { Some(tail) } else { text[after..tail].rfind('\n').map(|at| after + at) };
                if let Some(end) = end {
                    out.push_str(&text[copied..start]);
                    copied = end;
                    start = end;
                    // A match never ends after a `\n`, so `^` cannot hold here
                    // unless the match ended at 0; move to the next line start.
                    if start > 0 && bytes[start - 1] == b'\n' {
                        continue;
                    }
                }
            }
        }
        match text[start..].find('\n') {
            Some(offset) => start += offset + 1,
            None => break,
        }
    }
    out.push_str(&text[copied..]);
    out
}

/// Does `pattern` (ASCII; letters under IGNORECASE, other characters exact)
/// match at byte `at`? Returns the end.
fn literal_ignorecase(text: &str, at: usize, pattern: &str) -> Option<usize> {
    let mut chars = text[at..].char_indices();
    for want in pattern.bytes() {
        let (_, ch) = chars.next()?;
        let ok = if want.is_ascii_alphabetic() { letter_ignorecase(want.to_ascii_lowercase(), ch) } else { ch as u32 == want as u32 };
        if !ok {
            return None;
        }
    }
    Some(chars.next().map_or(text.len(), |(offset, _)| at + offset))
}

/// BODY of `TOC_LINE_RE`: `table of contents` (IGNORECASE).
fn toc_literal(text: &str, at: usize) -> Option<usize> {
    literal_ignorecase(text, at, "table of contents")
}

/// BODY of `PAGE_NUMBER_RE`: `\d{1,3}`. Greedy, then backtracking: a shorter
/// count leaves a digit next, where `\s*$` cannot match, so the digit run
/// must be 1 to 3 long.
fn page_digits(text: &str, at: usize) -> Option<usize> {
    let mut count = 0;
    let mut end = at;
    for (offset, ch) in text[at..].char_indices() {
        if !is_digit(ch) {
            break;
        }
        count += 1;
        end = at + offset + ch.len_utf8();
    }
    (1..=3).contains(&count).then_some(end)
}

/// `re.search(r"display\s*:\s*none", style, re.IGNORECASE)`. `\s*` before
/// `:` and before `n` can only take the maximal run (neither is whitespace).
fn display_none(style: &str) -> bool {
    style.char_indices().any(|(at, _)| {
        literal_ignorecase(style, at, "display").is_some_and(|after| {
            let colon = space_run(style, after);
            style[colon..].starts_with(':') && literal_ignorecase(style, space_run(style, colon + 1), "none").is_some()
        })
    })
}

/// `_SPAN_HEADER_RE.search(text)`:
/// `\b(?:months?|quarters?|years?|weeks?|ended|ending|as\s+of|change|<month
/// names>|(?:19|20)\d{2})\b|%` with IGNORECASE. Only whether a match exists
/// matters, so every alternative and both lengths of `s?` are tried at every
/// word start; `\s+` can only take the maximal run (`o` is not whitespace).
fn span_header(text: &str) -> bool {
    const WORDS: [&str; 19] = [
        "months", "quarters", "years", "weeks", "ended", "ending", "change", "january", "february", "march",
        "april", "may", "june", "july", "august", "september", "october", "november", "december",
    ];
    if text.contains('%') {
        return true;
    }
    let chars: Vec<char> = text.chars().collect();
    let word = |i: usize| i < chars.len() && is_word(chars[i]);
    let boundary = |i: usize| (i > 0 && word(i - 1)) != word(i);
    let matches_at = |i: usize, pattern: &str| -> Option<usize> {
        let mut j = i;
        for want in pattern.bytes() {
            if j >= chars.len() || !letter_ignorecase(want, chars[j]) {
                return None;
            }
            j += 1;
        }
        Some(j)
    };
    for i in 0..chars.len() {
        if !boundary(i) {
            continue;
        }
        let mut ends: Vec<usize> = Vec::new();
        for pattern in WORDS {
            if let Some(j) = matches_at(i, pattern) {
                ends.push(j);
            }
        }
        for optional in ["month", "quarter", "year", "week"] {
            if let Some(j) = matches_at(i, optional) {
                ends.push(j); // `s?` matching nothing
            }
        }
        if let Some(j) = matches_at(i, "as") {
            let mut k = j;
            while k < chars.len() && is_space(chars[k]) {
                k += 1;
            }
            if k > j {
                if let Some(end) = matches_at(k, "of") {
                    ends.push(end);
                }
            }
        }
        if i + 4 <= chars.len()
            && matches!((chars[i], chars[i + 1]), ('1', '9') | ('2', '0'))
            && is_digit(chars[i + 2])
            && is_digit(chars[i + 3])
        {
            ends.push(i + 4);
        }
        if ends.into_iter().any(boundary) {
            return true;
        }
    }
    false
}

/// `max(1, min(6, int(value)))`, or None where `int(value)` raises
/// `ValueError`. CPython maps Unicode whitespace to spaces and Unicode decimal
/// digits to ASCII first, then accepts `\s* [+-]? digit (_? digit)* \s*`; more
/// than 4,300 digits raise (the default `int` string limit).
fn py_int_clamped(value: &str) -> Option<usize> {
    let mapped: Vec<u8> = value
        .chars()
        .map(|ch| {
            if is_space(ch) {
                b' '
            } else if is_digit(ch) {
                b'0' + digit_value(ch)
            } else if ch.is_ascii() {
                ch as u8
            } else {
                b'?'
            }
        })
        .collect();
    let mut at = 0;
    let n = mapped.len();
    let ascii_space = |b: u8| matches!(b, b' ' | b'\t' | b'\n' | 0x0b | 0x0c | b'\r');
    while at < n && ascii_space(mapped[at]) {
        at += 1;
    }
    let negative = at < n && mapped[at] == b'-';
    if at < n && (mapped[at] == b'+' || mapped[at] == b'-') {
        at += 1;
    }
    let mut digits = 0usize;
    let mut value: u64 = 0;
    let mut previous_underscore = false;
    while at < n {
        let byte = mapped[at];
        if byte.is_ascii_digit() {
            digits += 1;
            value = value.saturating_mul(10).saturating_add(u64::from(byte - b'0')).min(1 << 40);
            previous_underscore = false;
        } else if byte == b'_' && digits > 0 && !previous_underscore {
            previous_underscore = true;
        } else {
            break;
        }
        at += 1;
    }
    if digits == 0 || previous_underscore || digits > 4300 {
        return None;
    }
    while at < n && ascii_space(mapped[at]) {
        at += 1;
    }
    if at != n {
        return None;
    }
    let value = if negative { 0 } else { value };
    Some(value.clamp(1, 6) as usize)
}

/// The value of a Unicode decimal digit: Nd digits come in complete runs of
/// ten starting at zero, so it is the offset into its run of digits mod 10.
fn digit_value(ch: char) -> u8 {
    if ch.is_ascii_digit() {
        return ch as u8 - b'0';
    }
    let mut code = ch as u32;
    let mut offset = 0u32;
    while code > 0 && char::from_u32(code - 1).is_some_and(is_digit) {
        code -= 1;
        offset += 1;
    }
    (offset % 10) as u8
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn int_parsing_follows_cpython() {
        assert_eq!(py_int_clamped("3"), Some(3));
        assert_eq!(py_int_clamped(" 2 "), Some(2));
        assert_eq!(py_int_clamped("+4"), Some(4));
        assert_eq!(py_int_clamped("-4"), Some(1));
        assert_eq!(py_int_clamped("0"), Some(1));
        assert_eq!(py_int_clamped("1_0"), Some(6));
        assert_eq!(py_int_clamped("1__0"), None);
        assert_eq!(py_int_clamped("_1"), None);
        assert_eq!(py_int_clamped("1_"), None);
        assert_eq!(py_int_clamped("2.0"), None);
        assert_eq!(py_int_clamped(""), None);
        assert_eq!(py_int_clamped("\u{0663}"), Some(3)); // ARABIC-INDIC DIGIT THREE
        assert_eq!(py_int_clamped("\u{2003}5\u{3000}"), Some(5));
        assert_eq!(py_int_clamped("99999999999999999999999"), Some(6));
        assert_eq!(py_int_clamped(&"1".repeat(4301)), None);
    }

    #[test]
    fn line_patterns_backtrack_like_re() {
        assert_eq!(sub_line_pattern("\n\nTABLE OF CONTENTS\n\nX", toc_literal), "\nX");
        assert_eq!(sub_line_pattern("a\nTable of Contents", toc_literal), "a\n");
        assert_eq!(sub_line_pattern("a\ntable of contents x\nb", toc_literal), "a\ntable of contents x\nb");
        assert_eq!(sub_line_pattern("12\nab\n1234\n7", page_digits), "\nab\n1234\n");
        assert_eq!(sub_line_pattern("x\n\n\u{0663}\n\ny", page_digits), "x\n\ny");
    }

    #[test]
    fn span_header_and_display_none() {
        assert!(span_header("Three Months Ended"));
        assert!(span_header("As  of"));
        assert!(span_header("2024"));
        assert!(!span_header("20245"));
        assert!(!span_header("Monthsx"));
        assert!(span_header("Year"));
        assert!(span_header("12%"));
        assert!(display_none("color:red; DISPLAY : None"));
        assert!(!display_none("display:block"));
    }
}
