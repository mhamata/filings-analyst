//! A port of the token classes of Postgres' default text-search parser
//! (`wparser_def.c`, the `default` parser behind the `english` config) as far
//! as they occur in filing text.
//!
//! It is not the full state machine. The rules below were derived from
//! `ts_debug('english', ...)` on Postgres 17 and are checked against stored
//! `chunks.tsv` values (see `docs/rust/S5.9-REPORT.md` for the measured
//! agreement and the known differences). Tokens without a dictionary in the
//! `english` config (blanks, tags, entities, protocols) are not returned:
//! they take no position.

/// Postgres token types that carry a dictionary in the `english` config.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// ASCII letters only (`asciiword`); english_stem.
    AsciiWord,
    /// Letters including non-ASCII (`word`); english_stem.
    Word,
    /// Letters and digits (`numword`); simple.
    NumWord,
    /// Hyphenated, ASCII letters only (`asciihword`); english_stem.
    AsciiHWord,
    /// Hyphenated, letters including non-ASCII (`hword`); english_stem.
    HWord,
    /// Hyphenated with digits (`numhword`); simple.
    NumHWord,
    /// Part of a hyphenated word, ASCII letters (`hword_asciipart`); english_stem.
    HWordAsciiPart,
    /// Part of a hyphenated word, letters (`hword_part`); english_stem.
    HWordPart,
    /// Part of a hyphenated word with digits (`hword_numpart`); simple.
    HWordNumPart,
    /// Signed integer (`int`); simple.
    Int,
    /// Unsigned integer (`uint`); simple.
    UInt,
    /// Decimal (`float`); simple.
    Float,
    /// Scientific notation (`sfloat`); simple.
    SFloat,
    /// Dotted digits with two or more dots (`version`); simple.
    Version,
    /// Path-like token: `U.S`, `e.g`, `and/or`, `12/31/2025` (`file`); simple.
    File,
    /// Host name (`host`); simple.
    Host,
    /// Host plus path (`url`); simple.
    Url,
    /// The path of a URL (`url_path`); simple.
    UrlPath,
    /// Email address (`email`); simple.
    Email,
}

impl Kind {
    /// Whether the `english` config maps this type to `english_stem`
    /// (stop words, then the Snowball stemmer); the rest use `simple`.
    pub fn is_stemmed(self) -> bool {
        matches!(
            self,
            Kind::AsciiWord
                | Kind::Word
                | Kind::AsciiHWord
                | Kind::HWord
                | Kind::HWordAsciiPart
                | Kind::HWordPart
        )
    }
}

/// One parser token that reaches a dictionary (and so takes a position).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RawToken {
    pub kind: Kind,
    pub text: String,
}

fn is_alnum(c: char) -> bool {
    c.is_alphanumeric()
}

/// The maximal alphanumeric run starting at `i`; returns its end.
fn atom_end(chars: &[char], i: usize) -> usize {
    let mut j = i;
    while j < chars.len() && is_alnum(chars[j]) {
        j += 1;
    }
    j
}

fn has_letter(atom: &[char]) -> bool {
    atom.iter().any(|c| c.is_alphabetic())
}

fn has_digit(atom: &[char]) -> bool {
    atom.iter().any(|c| c.is_numeric())
}

fn all_digits(atom: &[char]) -> bool {
    !atom.is_empty() && atom.iter().all(|c| c.is_ascii_digit())
}

fn s(chars: &[char]) -> String {
    chars.iter().collect()
}

/// Tags (`<b>`, `</p>`): skipped without a position. Returns the end.
fn tag_end(chars: &[char], i: usize) -> Option<usize> {
    let mut j = i + 1;
    if j < chars.len() && matches!(chars[j], '/' | '!' | '?') {
        j += 1;
    }
    if j >= chars.len() || !chars[j].is_ascii_alphabetic() {
        return None;
    }
    let limit = (i + 512).min(chars.len());
    while j < limit {
        match chars[j] {
            '>' => return Some(j + 1),
            '<' => return None,
            _ => j += 1,
        }
    }
    None
}

/// HTML entities (`&amp;`, `&#123;`): skipped without a position.
fn entity_end(chars: &[char], i: usize) -> Option<usize> {
    let mut j = i + 1;
    if j < chars.len() && chars[j] == '#' {
        j += 1;
        let start = j;
        while j < chars.len() && chars[j].is_ascii_alphanumeric() {
            j += 1;
        }
        return (j > start && j < chars.len() && chars[j] == ';').then_some(j + 1);
    }
    let start = j;
    while j < chars.len() && chars[j].is_ascii_alphabetic() {
        j += 1;
    }
    (j > start && j < chars.len() && chars[j] == ';').then_some(j + 1)
}

/// The end of a host label starting at `j`: alphanumeric runs joined by
/// single hyphens or underscores (`a8-kex991q3`, `gold-ex99_1`). Postgres'
/// host states (TPS_InHost, TPS_InHostDomain) take both `-` and `_` as
/// joiners, so an exhibit file name such as `gold-ex99_1.htm` is one host.
fn label_end(chars: &[char], j: usize) -> usize {
    let mut end = atom_end(chars, j);
    while end > j && end + 1 < chars.len() && matches!(chars[end], '-' | '_') && is_alnum(chars[end + 1]) {
        end = atom_end(chars, end + 1);
    }
    end
}

/// A dotted host starting at `i`: labels joined by single dots, at least
/// two labels, the last one all letters and at least two long.
/// Returns the end of the host.
fn host_end(chars: &[char], i: usize) -> Option<usize> {
    let mut labels = 0;
    let mut j = i;
    let mut last = (i, i);
    loop {
        let end = label_end(chars, j);
        if end == j {
            break;
        }
        labels += 1;
        last = (j, end);
        if end + 1 < chars.len() && chars[end] == '.' && is_alnum(chars[end + 1]) {
            j = end + 1;
        } else {
            j = end;
            break;
        }
    }
    let tld = &chars[last.0..last.1];
    (labels >= 2 && tld.len() >= 2 && tld.iter().all(|c| c.is_alphabetic())).then_some(j)
}

fn is_url_path_char(c: char) -> bool {
    !c.is_whitespace() && c != '"' && c != '<'
}

/// Parses `text` into the tokens Postgres would hand to dictionaries.
pub fn parse(text: &str) -> Vec<RawToken> {
    let chars: Vec<char> = text.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c == '<' {
            if let Some(end) = tag_end(&chars, i) {
                i = end;
                continue;
            }
            i += 1;
            continue;
        }
        if c == '&' {
            if let Some(end) = entity_end(&chars, i) {
                i = end;
                continue;
            }
            i += 1;
            continue;
        }
        if (c == '-' || c == '+') && i + 1 < chars.len() && chars[i + 1].is_ascii_digit() {
            let end = atom_end(&chars, i + 1);
            if all_digits(&chars[i + 1..end]) {
                i = number(&chars, i, i + 1, &mut out);
                continue;
            }
            i += 1;
            continue;
        }
        if c == '/' && i + 1 < chars.len() && is_alnum(chars[i + 1]) {
            i = file(&chars, i, &mut out);
            continue;
        }
        if is_alnum(c) {
            i = word(&chars, i, &mut out);
            continue;
        }
        i += 1;
    }
    out
}

/// A number starting at `digits` (`start` includes a leading minus sign):
/// int/uint, float, version or sfloat. Returns the end.
fn number(chars: &[char], start: usize, digits: usize, out: &mut Vec<RawToken>) -> usize {
    let mut j = digits;
    while j < chars.len() && chars[j].is_ascii_digit() {
        j += 1;
    }
    let mut dots = 0;
    while j + 1 < chars.len() && chars[j] == '.' && chars[j + 1].is_ascii_digit() {
        j += 1;
        while j < chars.len() && chars[j].is_ascii_digit() {
            j += 1;
        }
        dots += 1;
    }
    let signed = start != digits;
    let mut kind = match dots {
        0 if signed => Kind::Int,
        0 => Kind::UInt,
        1 => Kind::Float,
        _ => Kind::Version,
    };
    if dots <= 1 && j + 1 < chars.len() && matches!(chars[j], 'e' | 'E') {
        let mut k = j + 1;
        if k < chars.len() && matches!(chars[k], '+' | '-') {
            k += 1;
        }
        if k < chars.len() && chars[k].is_ascii_digit() {
            while k < chars.len() && chars[k].is_ascii_digit() {
                k += 1;
            }
            // `1.5e7` is one sfloat; `1.5e7x` is not a number token.
            if k >= chars.len() || !is_alnum(chars[k]) {
                kind = Kind::SFloat;
                j = k;
            }
        }
    }
    out.push(RawToken { kind, text: s(&chars[start..j]) });
    j
}

/// A token starting with an alphanumeric character. Returns the end.
fn word(chars: &[char], i: usize, out: &mut Vec<RawToken>) -> usize {
    // Email: local part, '@', host.
    let mut local = i;
    while local < chars.len() && (is_alnum(chars[local]) || matches!(chars[local], '.' | '_' | '+' | '-')) {
        local += 1;
    }
    if local < chars.len() && chars[local] == '@' && local + 1 < chars.len() {
        if let Some(end) = host_end(chars, local + 1) {
            out.push(RawToken { kind: Kind::Email, text: s(&chars[i..end]) });
            return end;
        }
    }
    let a0_end = atom_end(chars, i);
    let a0 = &chars[i..a0_end];
    // Protocols (`https://`) take no position; the URL follows.
    if a0_end + 2 < chars.len() && chars[a0_end] == ':' && chars[a0_end + 1] == '/' && chars[a0_end + 2] == '/' {
        let lower = s(a0).to_lowercase();
        if matches!(lower.as_str(), "http" | "https" | "ftp") {
            return a0_end + 3;
        }
    }
    let next = chars.get(a0_end).copied();
    let after = chars.get(a0_end + 1).copied();
    if all_digits(a0) && next == Some('.') && after.is_some_and(|c| c.is_ascii_digit()) {
        return number(chars, i, i, out);
    }
    // A host label may continue with '-' or '_' (`foo_bar.baz`, `ex99_1.htm`).
    if matches!(next, Some('.') | Some('-') | Some('_')) && after.is_some_and(is_alnum) {
        if let Some(host) = host_end(chars, i) {
            return url_or_host(chars, i, host, out);
        }
    }
    if all_digits(a0) {
        if matches!(next, Some('.') | Some('/')) && after.is_some_and(is_alnum) {
            return file(chars, i, out);
        }
        out.push(RawToken { kind: Kind::UInt, text: s(a0) });
        return a0_end;
    }
    // Hyphenated word: every part must contain a letter.
    if next == Some('-') && after.is_some_and(is_alnum) {
        let a1_end = atom_end(chars, a0_end + 1);
        if has_letter(&chars[a0_end + 1..a1_end]) {
            return hyphenated(chars, i, out);
        }
    }
    if matches!(next, Some('.') | Some('/')) && after.is_some_and(is_alnum) {
        return file(chars, i, out);
    }
    let kind = if has_digit(a0) {
        Kind::NumWord
    } else if a0.iter().all(|c| c.is_ascii_alphabetic()) {
        Kind::AsciiWord
    } else {
        Kind::Word
    };
    out.push(RawToken { kind, text: s(a0) });
    a0_end
}

fn hyphenated(chars: &[char], i: usize, out: &mut Vec<RawToken>) -> usize {
    let mut parts: Vec<(usize, usize)> = Vec::new();
    let mut j = i;
    // Where parsing resumes. Postgres has already consumed a hyphen that is
    // followed by a part without letters (`pre-COVID-19`): that hyphen becomes
    // a blank, so the digits come back as `19`, not as the signed int `-19`.
    let mut resume;
    loop {
        let end = atom_end(chars, j);
        parts.push((j, end));
        resume = end;
        if end + 1 < chars.len() && chars[end] == '-' && is_alnum(chars[end + 1]) {
            let next_end = atom_end(chars, end + 1);
            if has_letter(&chars[end + 1..next_end]) {
                j = end + 1;
                continue;
            }
            resume = end + 1;
        }
        j = end;
        break;
    }
    let whole = &chars[i..j];
    let any_digit = parts.iter().any(|&(a, b)| has_digit(&chars[a..b]));
    let all_ascii = whole.iter().all(|c| c.is_ascii());
    let kind = if any_digit {
        Kind::NumHWord
    } else if all_ascii {
        Kind::AsciiHWord
    } else {
        Kind::HWord
    };
    out.push(RawToken { kind, text: s(whole) });
    for (a, b) in parts {
        let part = &chars[a..b];
        let kind = if has_digit(part) {
            Kind::HWordNumPart
        } else if part.iter().all(|c| c.is_ascii_alphabetic()) {
            Kind::HWordAsciiPart
        } else {
            Kind::HWordPart
        };
        out.push(RawToken { kind, text: s(part) });
    }
    resume
}

/// A host, or a URL (host plus a path running to the next space) emitted
/// as url, host and url_path.
fn url_or_host(chars: &[char], i: usize, host: usize, out: &mut Vec<RawToken>) -> usize {
    if host + 1 < chars.len() && chars[host] == '/' && is_url_path_char(chars[host + 1]) {
        let mut end = host + 1;
        while end < chars.len() && is_url_path_char(chars[end]) {
            end += 1;
        }
        out.push(RawToken { kind: Kind::Url, text: s(&chars[i..end]) });
        out.push(RawToken { kind: Kind::Host, text: s(&chars[i..host]) });
        out.push(RawToken { kind: Kind::UrlPath, text: s(&chars[host..end]) });
        return end;
    }
    out.push(RawToken { kind: Kind::Host, text: s(&chars[i..host]) });
    host
}

/// Path-like tokens (`U.S`, `e.g`, `and/or`, `/DE`, `2015/c131-10`):
/// alphanumeric runs joined by single `.` or `/`, and by `-` once a `.` or
/// `/` has been seen.
fn file(chars: &[char], i: usize, out: &mut Vec<RawToken>) -> usize {
    let mut j = if chars[i] == '/' { i } else { atom_end(chars, i) };
    let mut seen_separator = chars[i] == '/';
    if chars[i] == '/' {
        j = atom_end(chars, i + 1);
    }
    while j + 1 < chars.len() && is_alnum(chars[j + 1]) {
        match chars[j] {
            '.' | '/' => seen_separator = true,
            '-' if seen_separator => {}
            _ => break,
        }
        j = atom_end(chars, j + 1);
    }
    out.push(RawToken { kind: Kind::File, text: s(&chars[i..j]) });
    j
}

#[cfg(test)]
mod tests {
    use super::*;

    fn kinds(text: &str) -> Vec<(Kind, String)> {
        parse(text).into_iter().map(|t| (t.kind, t.text)).collect()
    }

    #[test]
    fn splits_hyphenated_words_into_the_whole_and_its_parts() {
        assert_eq!(
            kinds("year-over-year"),
            vec![
                (Kind::AsciiHWord, "year-over-year".into()),
                (Kind::HWordAsciiPart, "year".into()),
                (Kind::HWordAsciiPart, "over".into()),
                (Kind::HWordAsciiPart, "year".into()),
            ]
        );
    }

    #[test]
    fn treats_a_minus_before_digits_as_a_signed_integer() {
        assert_eq!(kinds("COVID-19"), vec![(Kind::AsciiWord, "COVID".into()), (Kind::Int, "-19".into())]);
    }

    #[test]
    fn reads_dotted_abbreviations_as_files_and_domains_as_hosts() {
        assert_eq!(kinds("U.S. www.sec.gov."), vec![(Kind::File, "U.S".into()), (Kind::Host, "www.sec.gov".into())]);
    }

    #[test]
    fn splits_a_url_into_url_host_and_path() {
        assert_eq!(
            kinds("https://www.sec.gov/x.htm"),
            vec![
                (Kind::Url, "www.sec.gov/x.htm".into()),
                (Kind::Host, "www.sec.gov".into()),
                (Kind::UrlPath, "/x.htm".into()),
            ]
        );
    }

    #[test]
    fn skips_tags_and_entities_without_a_token() {
        assert_eq!(kinds("<b>tag</b> &amp;"), vec![(Kind::AsciiWord, "tag".into())]);
    }
}
