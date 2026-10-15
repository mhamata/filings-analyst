//! Section split, exact to `fa.parse.split_items` and `fa.parse.split_press_release`.
//!
//! The input is the text `fa.parse.html_to_text` produces. Every regex of the
//! original is a hand-written matcher with Python `re` semantics (Unicode
//! `\s`, `\d`, `\w` and IGNORECASE from [`crate::pychar`], `^`/`$` as in
//! MULTILINE or not), and every `str` call follows CPython ([`crate::pystr`]).
//! Offsets and lengths that the original compares are code points.
//!
//! Each matcher documents the regex it replaces and why the first match the
//! backtracking engine finds is the one computed here.

use std::borrow::Cow;

use crate::canon;
use crate::pychar::{is_digit, is_space, is_word, letter_ignorecase};
use crate::pystr::{self, char_len, strip, strip_chars, Line};

/// `fa.parse.MIN_SECTION_CHARS`.
pub const MIN_SECTION_CHARS: usize = 200;

/// `fa.parse.Section`: `label` is "1A" for a 10-K, "PII-1A" for a 10-Q,
/// "PR-0" for a press release and "ALL" for the fallback.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Section<'a> {
    pub label: String,
    pub title: &'a str,
    pub text: Cow<'a, str>,
    pub ordinal: usize,
}

/// `fa.parse.TENK_TITLES`.
pub fn tenk_title(item: &str) -> Option<&'static str> {
    Some(match item {
        "1" => "Business",
        "1A" => "Risk Factors",
        "1B" => "Unresolved Staff Comments",
        "1C" => "Cybersecurity",
        "2" => "Properties",
        "3" => "Legal Proceedings",
        "4" => "Mine Safety Disclosures",
        "5" => "Market for Registrant's Common Equity",
        "6" => "[Reserved]",
        "7" => "Management's Discussion and Analysis",
        "7A" => "Quantitative and Qualitative Disclosures About Market Risk",
        "8" => "Financial Statements and Supplementary Data",
        "9" => "Changes in and Disagreements with Accountants",
        "9A" => "Controls and Procedures",
        "9B" => "Other Information",
        "9C" => "Disclosure Regarding Foreign Jurisdictions",
        "10" => "Directors, Executive Officers and Corporate Governance",
        "11" => "Executive Compensation",
        "12" => "Security Ownership",
        "13" => "Certain Relationships and Related Transactions",
        "14" => "Principal Accountant Fees",
        "15" => "Exhibits and Financial Statement Schedules",
        "16" => "Form 10-K Summary",
        _ => return None,
    })
}

// ----------------------------------------------------------------- cursors --

fn char_at(text: &str, at: usize) -> Option<char> {
    text.get(at..).and_then(|rest| rest.chars().next())
}

/// End of the run of characters satisfying `pred` from byte `at` (bounded by `limit`).
fn run_end(text: &str, mut at: usize, limit: usize, pred: impl Fn(char) -> bool) -> usize {
    while at < limit {
        match char_at(text, at) {
            Some(ch) if pred(ch) && at + ch.len_utf8() <= limit => at += ch.len_utf8(),
            _ => break,
        }
    }
    at
}

/// Match the ASCII `word` case-insensitively (`re.IGNORECASE`) at byte `at`;
/// returns the byte after the match.
fn word_ignorecase(text: &str, mut at: usize, limit: usize, word: &str) -> Option<usize> {
    for expected in word.bytes() {
        let ch = char_at(text, at).filter(|ch| at + ch.len_utf8() <= limit)?;
        let ok = if expected.is_ascii_lowercase() { letter_ignorecase(expected, ch) } else { ch as u32 == u32::from(expected) };
        if !ok {
            return None;
        }
        at += ch.len_utf8();
    }
    Some(at)
}

/// Strip the ASCII `word` as a suffix of `text`, case-insensitively.
fn strip_suffix_ignorecase<'a>(text: &'a str, word: &str) -> Option<&'a str> {
    let mut end = text.len();
    for expected in word.bytes().rev() {
        let ch = text[..end].chars().next_back()?;
        let ok = if expected.is_ascii_lowercase() { letter_ignorecase(expected, ch) } else { ch as u32 == u32::from(expected) };
        if !ok {
            return None;
        }
        end -= ch.len_utf8();
    }
    Some(&text[..end])
}

// ---------------------------------------------------------------- matchers --

/// `PART_RE = (?im)^\s*part\s+(i{1,3}|iv)\b`, `.match(line)`; returns group 1.
///
/// `\s*` and `\s+` are followed by letters, so only their longest runs can
/// lead to a match. `i{1,3}` then `\b`: a shorter count leaves an `i` (a word
/// character) next, so only the whole run of `i`s (at most 3) can be followed
/// by a boundary; "iv" can only match when that run has length 1.
fn match_part(line: &str) -> Option<&str> {
    let end = line.len();
    let at = run_end(line, 0, end, is_space);
    let at = word_ignorecase(line, at, end, "part")?;
    let after = run_end(line, at, end, is_space);
    if after == at {
        return None;
    }
    let is_i = |ch: char| letter_ignorecase(b'i', ch);
    let run = run_end(line, after, end, is_i);
    let count = char_len(&line[after..run]);
    let boundary = |at: usize| char_at(line, at).map_or(true, |ch| !is_word(ch));
    if (1..=3).contains(&count) && boundary(run) {
        return Some(&line[after..run]);
    }
    if count >= 1 {
        let first = after + char_at(line, after)?.len_utf8();
        if let Some(v) = char_at(line, first).filter(|&ch| letter_ignorecase(b'v', ch)) {
            let next = first + v.len_utf8();
            if boundary(next) {
                return Some(&line[after..next]);
            }
        }
    }
    None
}

/// `ITEM_RE = (?im)^\s*item\s+(\d{1,2}[a-c]?)\s*[.:\-–—]?\s*(.{0,120})$`,
/// `.match(line)`; returns groups 1 and 2.
///
/// Group 2 can only end at a `\n` or the end of the line (`.` never crosses
/// `\n`), so it matches iff at most 120 characters remain before the first
/// `\n`. Every quantifier before it is greedy, and each non-greedy choice
/// starts group 2 earlier (more characters remaining), so the all-greedy
/// path is the only one that can succeed and it is tried first.
fn match_item(line: &str) -> Option<(&str, &str)> {
    let end = line.len();
    let at = run_end(line, 0, end, is_space);
    let at = word_ignorecase(line, at, end, "item")?;
    let digits = run_end(line, at, end, is_space);
    if digits == at {
        return None;
    }
    let first = char_at(line, digits).filter(|&ch| is_digit(ch))?;
    let mut label_end = digits + first.len_utf8();
    if let Some(second) = char_at(line, label_end).filter(|&ch| is_digit(ch)) {
        label_end += second.len_utf8();
    }
    // [a-c] under IGNORECASE matches only ASCII a-c / A-C (checked against CPython).
    if matches!(line.as_bytes().get(label_end), Some(b'a'..=b'c' | b'A'..=b'C')) {
        label_end += 1;
    }
    let mut at = run_end(line, label_end, end, is_space);
    if let Some(ch) = char_at(line, at).filter(|ch| matches!(ch, '.' | ':' | '-' | '\u{2013}' | '\u{2014}')) {
        at += ch.len_utf8();
    }
    let title_start = run_end(line, at, end, is_space);
    let title_end = line[title_start..].find('\n').map_or(end, |offset| title_start + offset);
    let title = &line[title_start..title_end];
    if char_len(title) > 120 {
        return None;
    }
    Some((&line[digits..label_end], title))
}

/// `str.upper()` of an Item or Part label (Unicode digits, `a`-`c`, and the
/// characters `i`/`v` match under IGNORECASE: `ı` uppercases to `I`, `İ` stays).
fn upper_label(text: &str) -> String {
    text.chars()
        .map(|ch| match ch {
            '\u{0131}' => 'I',
            other => other.to_ascii_uppercase(),
        })
        .collect()
}

/// `fullmatch` of `m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})`
/// over lowercase roman letters (membership: the language is finite and small).
fn roman_fullmatch(letters: &[u8]) -> bool {
    fn group(letters: &[u8], at: usize, pairs: &[&[u8]], optional: u8, repeated: u8) -> Vec<usize> {
        let mut ends = Vec::new();
        for pair in pairs {
            if letters[at..].starts_with(pair) {
                ends.push(at + pair.len());
            }
        }
        for skip_optional in [false, true] {
            let mut position = at;
            if !skip_optional {
                if letters.get(position) != Some(&optional) {
                    continue;
                }
                position += 1;
            }
            ends.push(position);
            for _ in 0..3 {
                if letters.get(position) != Some(&repeated) {
                    break;
                }
                position += 1;
                ends.push(position);
            }
        }
        ends
    }
    let mut thousands = vec![0];
    for count in 1..=3 {
        if letters.len() >= count && letters[..count].iter().all(|&letter| letter == b'm') {
            thousands.push(count);
        } else {
            break;
        }
    }
    thousands.iter().any(|&at| {
        group(letters, at, &[b"cm", b"cd"], b'd', b'c').into_iter().any(|at| {
            group(letters, at, &[b"xc", b"xl"], b'l', b'x').into_iter().any(|at| {
                group(letters, at, &[b"ix", b"iv"], b'v', b'i').into_iter().any(|at| at == letters.len())
            })
        })
    })
}

/// The roman letter `ch` stands for under IGNORECASE (`İ`, `ı` match `i`).
fn roman_letter(ch: char) -> Option<u8> {
    b"ivxlcdm".iter().copied().find(|&letter| letter_ignorecase(letter, ch))
}

/// `_CONTENTS_PAGE_RE.search(title)`:
/// `(?:\|\s*|\.{2,}\s*)(?:\d{1,4}(?:\s*[-–]\s*\d{1,4})?|(?=[ivxlcdm])ROMAN)\s*$`,
/// IGNORECASE, no MULTILINE (and the title has no `\n`, so `$` is the end).
///
/// The page reference ends at the last non-space character. A number or
/// numeral is preceded by `\s*` then `|` or a dot, never by another digit or
/// letter, so it is the whole trailing run of digits (or roman letters); an
/// empty numeral is impossible because `(?=[ivxlcdm])` needs a letter that
/// `\s*$` cannot consume.
fn is_contents_entry(title: &str) -> bool {
    let core = title.trim_end_matches(is_space);
    // `\s*` then `|` or at least two dots right before byte `at`.
    let reference_before = |at: usize| {
        let head = core[..at].trim_end_matches(is_space);
        head.ends_with('|') || head.ends_with("..")
    };
    // Start byte and code-point length of the trailing run of `pred` in `text`.
    let trailing = |text: &str, pred: &dyn Fn(char) -> bool| {
        let start = text.trim_end_matches(pred).len();
        (start, char_len(&text[start..]))
    };
    // \d{1,4} alone, or \d{1,4}\s*[-–]\s*\d{1,4}.
    let (start, count) = trailing(core, &is_digit);
    if (1..=4).contains(&count) {
        if reference_before(start) {
            return true;
        }
        if let Some(dash) = core[..start].trim_end_matches(is_space).strip_suffix(['-', '\u{2013}']) {
            let (first, count) = trailing(dash.trim_end_matches(is_space), &is_digit);
            if (1..=4).contains(&count) && reference_before(first) {
                return true;
            }
        }
    }
    // A roman numeral: the whole trailing run of roman letters.
    let (start, _) = trailing(core, &|ch| roman_letter(ch).is_some());
    if start < core.len() && reference_before(start) {
        let letters: Vec<u8> = core[start..].chars().filter_map(roman_letter).collect();
        return roman_fullmatch(&letters);
    }
    false
}

/// `_CONTINUED_RE.sub("", title)` with `\s*\((?:continued|cont\.?)\)\s*$`,
/// IGNORECASE: only a match ending the title can exist, and the leftmost
/// start is the first character of the whitespace run before its `(`.
fn strip_continued(title: &str) -> &str {
    let core = title.trim_end_matches(is_space);
    let Some(inner) = core.strip_suffix(')') else { return title };
    let opening = strip_suffix_ignorecase(inner, "continued")
        .or_else(|| strip_suffix_ignorecase(inner, "cont."))
        .or_else(|| strip_suffix_ignorecase(inner, "cont"));
    match opening.and_then(|head| head.strip_suffix('(')) {
        Some(head) => head.trim_end_matches(is_space),
        None => title,
    }
}

/// `_EXPLICIT_SHORT_BODY_RE.fullmatch(text)`:
/// `(?:none|not applicable|\[?reserved\]?)[.]?`, IGNORECASE.
fn is_explicit_short_body(text: &str) -> bool {
    let end = text.len();
    let finish = |at: usize| at == end || (at + 1 == end && text.as_bytes()[at] == b'.');
    for word in ["none", "not applicable"] {
        if word_ignorecase(text, 0, end, word).is_some_and(finish) {
            return true;
        }
    }
    let start = usize::from(text.starts_with('['));
    match word_ignorecase(text, start, end, "reserved") {
        Some(at) => finish(at) || (text.as_bytes().get(at) == Some(&b']') && finish(at + 1)),
        None => false,
    }
}

/// `_SIGNATURES_RE.search(text, pos, endpos)` with `(?im)^\s*signatures\s*$`;
/// returns the match start (byte offset).
///
/// `^` holds at offset 0 and after each `\n` (not at `pos` itself otherwise);
/// the leading `\s*` may span blank lines, so the earliest such line start
/// wins. After "signatures", `\s*$` holds iff the whitespace that follows
/// (inside `endpos`) contains a `\n` or reaches `endpos`.
fn search_signatures(text: &str, pos: usize, endpos: usize) -> Option<usize> {
    let bytes = text.as_bytes();
    let mut candidate = pos;
    loop {
        if candidate == 0 || bytes[candidate - 1] == b'\n' {
            let word = run_end(text, candidate, endpos, is_space);
            if let Some(after) = word_ignorecase(text, word, endpos, "signatures") {
                let tail = run_end(text, after, endpos, is_space);
                if tail == endpos || text[after..tail].contains('\n') {
                    return Some(candidate);
                }
            }
        }
        // Next line start inside the search window.
        let next = text[candidate..endpos].find('\n')?;
        candidate += next + 1;
    }
}

// -------------------------------------------------------------- split_items --

struct Heading<'a> {
    byte: usize,
    char: usize,
    label: String,
    title: &'a str,
}

struct Span<'a> {
    label: String,
    start: (usize, usize),
    end: (usize, usize),
    title: &'a str,
}

/// `fa.parse.split_items(text, form)`.
pub fn split_items<'a>(text: &'a str, form: &str) -> Vec<Section<'a>> {
    let quarterly = form.starts_with("10-Q");
    let mut headings: Vec<Heading<'a>> = Vec::new();
    let mut part: Option<String> = None;
    let (mut byte, mut char) = (0usize, 0usize);
    for line in pystr::splitlines(text) {
        let full = line.with_end(text);
        if let Some(numeral) = match_part(full) {
            part = Some(upper_label(numeral));
        }
        if let Some((label, title)) = match_item(full) {
            if !is_contents_entry(title) {
                let mut label = upper_label(label);
                if quarterly {
                    label = format!("P{}-{label}", part.as_deref().filter(|part| !part.is_empty()).unwrap_or("I"));
                }
                headings.push(Heading { byte, char, label, title: strip_chars(title, " .:-") });
            }
        }
        byte += full.len();
        char += char_len(full);
    }
    let total = (text.len(), char);
    if headings.is_empty() {
        return vec![whole_document(text)];
    }

    // Consecutive headings with one label are one continued section.
    let mut runs: Vec<Heading<'a>> = Vec::new();
    for heading in headings {
        if runs.last().is_some_and(|last| last.label == heading.label) {
            continue;
        }
        let title = strip_chars(strip_continued(heading.title), " .:-");
        runs.push(Heading { title, ..heading });
    }

    let mut spans: Vec<Span<'a>> = Vec::new();
    for (index, run) in runs.iter().enumerate() {
        let start = (run.byte, run.char);
        let mut end = runs.get(index + 1).map_or(total, |next| (next.byte, next.char));
        if run.label == "16" && form.starts_with("10-K") {
            if let Some(signatures) = search_signatures(text, start.0, end.0) {
                end = (signatures, start.1 + char_len(&text[start.0..signatures]));
            }
        }
        match spans.iter_mut().find(|span| span.label == run.label) {
            None => spans.push(Span { label: run.label.clone(), start, end, title: run.title }),
            Some(span) => {
                if end.1 - start.1 > span.end.1 - span.start.1 {
                    span.start = start;
                    span.end = end;
                    span.title = run.title;
                }
            }
        }
    }
    spans.sort_by_key(|span| span.start.1);

    let mut sections = Vec::new();
    for (ordinal, span) in spans.into_iter().enumerate() {
        let body = strip(&text[span.start.0..span.end.0]);
        let remainder = strip(body.split_once('\n').map_or("", |(_, rest)| rest));
        if char_len(body) < MIN_SECTION_CHARS && !is_explicit_short_body(remainder) {
            continue;
        }
        let item = span.label.rsplit('-').next().unwrap_or("");
        let title = if span.title.is_empty() { tenk_title(item).unwrap_or("") } else { span.title };
        sections.push(Section { label: span.label, title, text: Cow::Borrowed(body), ordinal });
    }
    if sections.is_empty() {
        return vec![whole_document(text)];
    }
    sections
}

fn whole_document(text: &str) -> Section<'_> {
    Section { label: "ALL".to_string(), title: "Full document", text: Cow::Borrowed(text), ordinal: 0 }
}

// ------------------------------------------------------ split_press_release --

/// `is_heading` inside `split_press_release`: a short ALL-CAPS or Title Case
/// line, not a table row, not ending in a period.
fn is_press_heading(line: &str) -> bool {
    let stripped = strip(line);
    if stripped.contains(" | ") {
        return false;
    }
    let length = char_len(stripped);
    if !(3 < length && length < 90) {
        return false;
    }
    (pystr::isupper(stripped) || pystr::istitle(stripped)) && !stripped.ends_with('.')
}

/// `"\n".join(buffer).strip()` for the consecutive lines `lines`: borrowed
/// when every terminator between them is `\n` (the join is then the source).
fn join_lines<'a>(text: &'a str, lines: &[Line]) -> Cow<'a, str> {
    let (first, last) = (lines[0], lines[lines.len() - 1]);
    if lines[..lines.len() - 1].iter().all(|line| line.terminator == 1 && text.as_bytes()[line.end] == b'\n') {
        return Cow::Borrowed(strip(&text[first.start..last.end]));
    }
    let joined: Vec<&str> = lines.iter().map(|line| line.text(text)).collect();
    Cow::Owned(strip(&joined.join("\n")).to_string())
}

/// `fa.parse.split_press_release(text)`.
pub fn split_press_release(text: &str) -> Vec<Section<'_>> {
    let lines = pystr::splitlines(text);
    let mut parts = Vec::new();
    let mut title: &str = "Press release";
    let mut ordinal = 0;
    let mut buffer_start = 0;
    let mut buffer_chars = 0usize;
    for (index, line) in lines.iter().enumerate() {
        let content = line.text(text);
        if is_press_heading(content) && buffer_chars > 400 {
            parts.push(Section {
                label: format!("PR-{ordinal}"),
                title,
                text: join_lines(text, &lines[buffer_start..index]),
                ordinal,
            });
            ordinal += 1;
            buffer_start = index + 1;
            buffer_chars = 0;
            title = strip(content);
        } else {
            buffer_chars += char_len(content);
        }
    }
    if buffer_start < lines.len() {
        parts.push(Section { label: format!("PR-{ordinal}"), title, text: join_lines(text, &lines[buffer_start..]), ordinal });
    }
    parts
}

/// The split `ingest_filing` applies: press releases (`ex99`) by heading,
/// filings by Item.
pub fn split_document<'a>(text: &'a str, doc_type: &str, form: &str) -> Vec<Section<'a>> {
    if doc_type == "ex99" {
        split_press_release(text)
    } else {
        split_items(text, form)
    }
}

// ------------------------------------------------------------------ goldens --

/// `dumps([{"label", "title", "ordinal", "text"} ...])`.
pub fn sections_json(sections: &[Section<'_>]) -> String {
    let mut out = String::with_capacity(sections.iter().map(|section| section.text.len() + 64).sum());
    out.push('[');
    for (index, section) in sections.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        out.push_str("{\"label\":");
        canon::write_str(&mut out, &section.label);
        out.push_str(",\"title\":");
        canon::write_str(&mut out, section.title);
        out.push_str(&format!(",\"ordinal\":{},\"text\":", section.ordinal));
        canon::write_str(&mut out, &section.text);
        out.push('}');
    }
    out.push(']');
    out
}

/// The golden `sha256` of a section list (`digest([section_full(s) ...])`).
pub fn sections_digest(sections: &[Section<'_>]) -> String {
    canon::sha256_hex(sections_json(sections).as_bytes())
}

/// The tier M `split_sections` result: `{"fn", "count", "sha256", "labels"}`.
pub fn golden_tier_m_result(doc_type: &str, sections: &[Section<'_>]) -> String {
    let mut out = String::from("{\"fn\":");
    canon::write_str(&mut out, if doc_type == "ex99" { "split_press_release" } else { "split_items" });
    out.push_str(&format!(",\"count\":{},\"sha256\":\"{}\",\"labels\":[", sections.len(), sections_digest(sections)));
    for (index, section) in sections.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        canon::write_str(&mut out, &section.label);
    }
    out.push_str("]}");
    out
}

/// The tier S `split_sections` result (`count`, `sha256`, and per section its
/// code-point and UTF-8 offsets found with `text.find(section.text, cursor)`).
pub fn golden_tier_s_result(text: &str, sections: &[Section<'_>], full: bool) -> String {
    let mut out = format!("{{\"count\":{},\"sha256\":\"{}\",\"sections\":[", sections.len(), sections_digest(sections));
    let mut cursor = (0usize, 0usize);
    for (index, section) in sections.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        out.push_str("{\"label\":");
        canon::write_str(&mut out, &section.label);
        out.push_str(",\"title\":");
        canon::write_str(&mut out, section.title);
        out.push_str(&format!(",\"ordinal\":{}", section.ordinal));
        let found = text[cursor.0..].find(section.text.as_ref()).map(|offset| cursor.0 + offset);
        let full_text = match found {
            None => {
                out.push_str(",\"start\":null,\"end\":null,\"byte_start\":null,\"byte_end\":null");
                true
            }
            Some(byte_start) => {
                let start = cursor.1 + char_len(&text[cursor.0..byte_start]);
                let end = start + char_len(&section.text);
                let byte_end = byte_start + section.text.len();
                out.push_str(&format!(",\"start\":{start},\"end\":{end},\"byte_start\":{byte_start},\"byte_end\":{byte_end}"));
                cursor = (byte_end, end);
                full
            }
        };
        out.push_str(&format!(
            ",\"chars\":{},\"sha256\":\"{}\"",
            char_len(&section.text),
            canon::sha256_hex(section.text.as_bytes())
        ));
        if full_text {
            out.push_str(",\"text\":");
            canon::write_str(&mut out, &section.text);
        }
        out.push('}');
    }
    out.push_str("]}");
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn item_regex_groups() {
        assert_eq!(match_item("Item 1A. Risk Factors\n"), Some(("1A", "Risk Factors")));
        assert_eq!(match_item("  ITEM 7 — MD&A"), Some(("7", "MD&A")));
        assert_eq!(match_item("Item 123 Foo\n"), Some(("12", "3 Foo")));
        assert_eq!(match_item("Item 1A\n"), Some(("1A", "")));
        assert_eq!(match_item("Itemized 1"), None);
        assert_eq!(match_item(&format!("Item 2. {}\n", "x".repeat(121))), None);
        assert_eq!(match_item(&format!("Item 2. {}\n", "x".repeat(120))).map(|m| m.0), Some("2"));
    }

    #[test]
    fn part_regex_groups() {
        assert_eq!(match_part("PART II\n"), Some("II"));
        assert_eq!(match_part("Part IV — Other"), Some("IV"));
        assert_eq!(match_part("Part IIII"), None);
        assert_eq!(match_part("Part Iran"), None);
        assert_eq!(match_part("part ı."), Some("ı"));
    }

    #[test]
    fn contents_entries() {
        assert!(is_contents_entry("Risk Factors | 12"));
        assert!(is_contents_entry("Risk Factors ..... 12 - 14"));
        assert!(is_contents_entry("Risk Factors | xiv "));
        assert!(!is_contents_entry("Risk Factors 12"));
        assert!(!is_contents_entry("Risk Factors | 12345"));
        assert!(!is_contents_entry("Risk Factors | iiii"));
        assert!(is_contents_entry("Exhibits | mcmxc"));
    }

    #[test]
    fn continued_and_short_bodies() {
        assert_eq!(strip_continued("Financial Statements (Continued)"), "Financial Statements");
        assert_eq!(strip_continued("Legal (cont.) "), "Legal");
        assert_eq!(strip_continued("Legal (cont) (other)"), "Legal (cont) (other)");
        assert!(is_explicit_short_body("None."));
        assert!(is_explicit_short_body("[Reserved]"));
        assert!(is_explicit_short_body("Not applicable"));
        assert!(!is_explicit_short_body("None of the above."));
    }

    #[test]
    fn signatures_search_starts_at_the_blank_lines() {
        let text = "Item 16. Summary\nNone.\n\nSIGNATURES\nBy: x\n";
        let found = search_signatures(text, 0, text.len()).unwrap();
        assert_eq!(&text[found..found + 1], "\n");
        assert_eq!(search_signatures("x signatures\n", 0, 13), None);
    }
}
