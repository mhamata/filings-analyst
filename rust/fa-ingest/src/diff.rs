//! Heading comparison between two filings' sections, exact to the Python
//! engine: `fa.deltas.headings_of` and `compare` (with `fa.session_memory.similarity`)
//! and `api.services.changes.build_changes` (rows, the retained-pair recovery,
//! row ids, counts, reasons and messages of `ChangesOut`).
//!
//! The boundary is one call per comparison: [`changes_from_json`] takes the
//! engine input `ChangesInput.to_json()` and returns the compact JSON of
//! `ChangesOut.model_dump(mode="json")` (the golden `dumps`), byte for byte.
//! Typed pieces: [`headings_of`] → [`Heading`]s, [`compare`] → [`Compared`],
//! [`change_rows`] → [`Row`]s and [`Counts`].
//!
//! Python behaviours kept on purpose:
//! - lengths count code points; whitespace is `str.isspace` (also `\s`), `\w`
//!   and `\d` are Unicode, `item` matches under `re.IGNORECASE` (`İ`, `ı`);
//! - `isupper` and `casefold` come from the golden interpreter's tables
//!   (tools/gen_diff_tables.py);
//! - ties go to the first candidate (`score > best`) and `max()` keeps the
//!   first maximum; `round(x, 3)` rounds the exact binary value half to even.

use std::borrow::Cow;
use std::collections::HashSet;

use crate::canon;
use crate::error::Error;
use crate::pychar;
use crate::pyjson::{self, Object, Value};

#[path = "diff_tables.rs"]
mod tables;

/// Word overlap at or above which a heading is retained (`deltas.KEPT`).
pub const KEPT: f64 = 0.85;
/// Word overlap at or above which a heading is reworded (`deltas.REWORDED`).
pub const REWORDED: f64 = 0.5;
pub const MAX_CHUNKS: i64 = 2500;
pub const MAX_HEADINGS: i64 = 800;

// `session_memory._STOPWORDS`, sorted.
const STOPWORDS: [&str; 54] = ["a", "about", "after", "against", "also", "an", "and", "are", "as", "at", "be", "because", "been", "before", "between", "but", "by", "during", "for", "from", "how", "in", "into", "is", "it", "its", "of", "on", "or", "over", "per", "so", "than", "that", "the", "then", "these", "this", "those", "to", "under", "versus", "vs", "was", "were", "what", "when", "where", "which", "while", "who", "whom", "whose", "with"];

// ------------------------------------------------------------ characters --

fn in_ranges(table: &[(u32, u32)], ch: char) -> bool {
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

/// `str.isupper()` of one character.
pub fn is_upper(ch: char) -> bool {
    if ch.is_ascii() {
        return ch.is_ascii_uppercase();
    }
    in_ranges(tables::UPPER, ch)
}

/// `str.casefold()`.
pub fn casefold(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        if ch.is_ascii() {
            out.push(ch.to_ascii_lowercase());
            continue;
        }
        match tables::FOLD.binary_search_by_key(&(ch as u32), |&(code, _)| code) {
            Ok(index) => out.push_str(tables::FOLD[index].1),
            Err(_) => out.push(ch),
        }
    }
    out
}

/// `" ".join(text.split())`.
fn join_words(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for word in text.split(pychar::is_space).filter(|word| !word.is_empty()) {
        if !out.is_empty() {
            out.push(' ');
        }
        out.push_str(word);
    }
    out
}

/// `str.rstrip()`.
fn rstrip(text: &str) -> &str {
    text.trim_end_matches(pychar::is_space)
}

/// `re.split(r"\n\s*\n", text)`: from the leftmost newline whose following
/// whitespace run holds another newline, through the last newline of that run.
fn split_paragraphs(text: &str) -> Vec<&str> {
    let mut pieces = Vec::new();
    let mut start = 0;
    let mut position = 0;
    let bytes = text.as_bytes();
    while position < text.len() {
        if bytes[position] != b'\n' {
            position += 1;
            continue;
        }
        let mut end_of_match = None;
        for (offset, ch) in text[position + 1..].char_indices() {
            if !pychar::is_space(ch) {
                break;
            }
            if ch == '\n' {
                end_of_match = Some(position + 1 + offset + 1);
            }
        }
        match end_of_match {
            Some(end) => {
                pieces.push(&text[start..position]);
                start = end;
                position = end;
            }
            None => position += 1,
        }
    }
    pieces.push(&text[start..]);
    pieces
}

/// `re.compile(r"^\s*item\s+\d", re.IGNORECASE).match(text)`.
fn starts_with_item(text: &str) -> bool {
    let mut chars = text.chars().skip_while(|&ch| pychar::is_space(ch)).peekable();
    for letter in *b"item" {
        match chars.next() {
            Some(ch) if pychar::letter_ignorecase(letter, ch) => {}
            _ => return false,
        }
    }
    let mut spaces = 0;
    while chars.peek().is_some_and(|&ch| pychar::is_space(ch)) {
        chars.next();
        spaces += 1;
    }
    spaces > 0 && chars.next().is_some_and(pychar::is_digit)
}

const ABBREVIATIONS: [&str; 10] = ["U.S", "Inc", "Corp", "Co", "Ltd", "No", "vs", "etc", "e.g", "i.e"];

/// `re.sub(r"\b(?:U\.S|Inc|Corp|Co|Ltd|No|vs|etc|e\.g|i\.e)\.", "X", text)`.
fn mask_abbreviations(chars: &[char]) -> Vec<char> {
    let word_at = |index: usize| index < chars.len() && pychar::is_word(chars[index]);
    let mut out = Vec::with_capacity(chars.len());
    let mut index = 0;
    while index < chars.len() {
        let boundary = (index > 0 && word_at(index - 1)) != word_at(index);
        let matched = boundary.then(|| {
            ABBREVIATIONS.iter().find_map(|abbreviation| {
                let length = abbreviation.chars().count();
                let fits = index + length < chars.len()
                    && abbreviation.chars().zip(&chars[index..]).all(|(want, &have)| want == have)
                    && chars[index + length] == '.';
                fits.then_some(length + 1)
            })
        });
        match matched.flatten() {
            Some(length) => {
                out.push('X');
                index += length;
            }
            None => {
                out.push(chars[index]);
                index += 1;
            }
        }
    }
    out
}

/// `re.search(r"[.!?]\s+[A-Z]", text)`.
fn has_sentence_break(chars: &[char]) -> bool {
    (0..chars.len()).any(|index| {
        if !matches!(chars[index], '.' | '!' | '?') {
            return false;
        }
        let mut next = index + 1;
        while next < chars.len() && pychar::is_space(chars[next]) {
            next += 1;
        }
        next > index + 1 && next < chars.len() && chars[next].is_ascii_uppercase()
    })
}

// -------------------------------------------------------------- headings --

/// One passage of a section, in reading order.
#[derive(Clone, Debug)]
pub struct Chunk<'a> {
    pub id: i64,
    /// `None` is SQL null (read as an empty passage).
    pub content: Option<Cow<'a, str>>,
}

/// A heading candidate (`deltas.Heading` without the accession).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Heading {
    pub text: String,
    pub normalized: String,
    pub chunk_id: i64,
}

/// `deltas.headings_of`: the single-sentence paragraphs of 30 to 320
/// characters that start uppercase, end with `.` or `?`, hold no table pipe
/// and are not an `Item N` line; first occurrence of each normalized form.
pub fn headings_of(chunks: &[Chunk<'_>]) -> Vec<Heading> {
    let mut out = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    let mut previous_tail = '.';
    for chunk in chunks {
        let content = chunk.content.as_deref().unwrap_or("");
        let mut paragraphs = split_paragraphs(content);
        // A chunk that opens mid-sentence continues the previous chunk's paragraph.
        if !matches!(previous_tail, '.' | '?' | '!' | ':') {
            paragraphs.remove(0);
        }
        previous_tail = rstrip(content).chars().last().unwrap_or('.');
        for paragraph in paragraphs {
            let text = join_words(paragraph);
            let chars: Vec<char> = text.chars().collect();
            // `_PAGE_HEADER_RE` needs a `|`, which the pipe test already excludes.
            if !(30..=320).contains(&chars.len()) || text.contains('|') || starts_with_item(&text) {
                continue;
            }
            if !is_upper(chars[0]) || !(text.ends_with('.') || text.ends_with('?')) {
                continue;
            }
            if has_sentence_break(&mask_abbreviations(&chars[..chars.len() - 1])) {
                continue;
            }
            let normalized = join_words(&casefold(&text).replace('\u{2019}', "'"));
            if !seen.insert(normalized.clone()) {
                continue;
            }
            out.push(Heading { text, normalized, chunk_id: chunk.id });
        }
    }
    out
}

// ------------------------------------------------------------ similarity --

/// The content words of a normalized heading (`session_memory._tokens`), sorted and unique.
pub fn tokens(normalized: &str) -> Vec<&str> {
    let bytes = normalized.as_bytes();
    let starts = |byte: u8| byte.is_ascii_lowercase() || byte.is_ascii_digit();
    let continues = |byte: u8| starts(byte) || matches!(byte, b'.' | b'%' | b'$' | b'\'' | b'-');
    let mut out = Vec::new();
    let mut index = 0;
    while index < bytes.len() {
        if !starts(bytes[index]) {
            index += 1;
            continue;
        }
        let start = index;
        while index < bytes.len() && continues(bytes[index]) {
            index += 1;
        }
        let word = &normalized[start..index];
        if STOPWORDS.binary_search(&word).is_err() {
            out.push(word);
        }
    }
    out.sort_unstable();
    out.dedup();
    out
}

/// Jaccard overlap of two sorted unique token lists (`session_memory.similarity`).
pub fn jaccard(a: &[&str], b: &[&str]) -> f64 {
    if a.is_empty() || b.is_empty() {
        return 0.0;
    }
    let (mut i, mut j, mut shared) = (0, 0, 0usize);
    while i < a.len() && j < b.len() {
        match a[i].cmp(b[j]) {
            std::cmp::Ordering::Less => i += 1,
            std::cmp::Ordering::Greater => j += 1,
            std::cmp::Ordering::Equal => {
                shared += 1;
                i += 1;
                j += 1;
            }
        }
    }
    shared as f64 / (a.len() + b.len() - shared) as f64
}

/// `session_memory.similarity(a, b)`.
pub fn similarity(a: &str, b: &str) -> f64 {
    jaccard(&tokens(a), &tokens(b))
}

/// `round(x, 3)`: the exact binary value rounded half to even, read back as the nearest float.
pub fn round3(x: f64) -> f64 {
    if !x.is_finite() || x == 0.0 {
        return x;
    }
    let bits = x.abs().to_bits();
    let exponent = ((bits >> 52) & 0x7ff) as i32;
    let fraction = bits & ((1u64 << 52) - 1);
    let (mantissa, power) = if exponent == 0 { (fraction, -1074) } else { (fraction | (1u64 << 52), exponent - 1075) };
    if power >= 0 {
        return x; // at least 2^52: already a whole number
    }
    let scaled = u128::from(mantissa) * 1000;
    let shift = (-power) as u32;
    let thousandths = if shift >= 127 {
        0
    } else {
        let whole = scaled >> shift;
        let rest = scaled & ((1u128 << shift) - 1);
        let half = 1u128 << (shift - 1);
        if rest > half || (rest == half && whole & 1 == 1) { whole + 1 } else { whole }
    };
    let value = thousandths as f64 / 1000.0;
    if x < 0.0 { -value } else { value }
}

// --------------------------------------------------------------- compare --

/// `deltas.compare`: indices into the latest and prior heading lists.
#[derive(Clone, Debug, PartialEq)]
pub struct Compared {
    pub new: Vec<usize>,
    pub removed: Vec<usize>,
    /// (prior index, latest index, rounded overlap)
    pub reworded: Vec<(usize, usize, f64)>,
    pub kept: usize,
}

fn token_lists(headings: &[Heading]) -> Vec<Vec<&str>> {
    headings.iter().map(|heading| tokens(&heading.normalized)).collect()
}

fn compare_tokens(latest: &[Vec<&str>], prior: &[Vec<&str>]) -> Compared {
    let mut matched = vec![false; prior.len()];
    let mut result = Compared { new: Vec::new(), removed: Vec::new(), reworded: Vec::new(), kept: 0 };
    for (index, heading) in latest.iter().enumerate() {
        let mut best: Option<usize> = None;
        let mut best_score = 0.0;
        for (candidate, words) in prior.iter().enumerate() {
            if matched[candidate] {
                continue;
            }
            let score = jaccard(heading, words);
            if score > best_score {
                best = Some(candidate);
                best_score = score;
            }
        }
        match best {
            Some(found) if best_score >= KEPT => {
                result.kept += 1;
                matched[found] = true;
            }
            Some(found) if best_score >= REWORDED => {
                result.reworded.push((found, index, round3(best_score)));
                matched[found] = true;
            }
            _ => result.new.push(index),
        }
    }
    result.removed = (0..prior.len()).filter(|&index| !matched[index]).collect();
    result
}

/// `deltas.compare(latest, prior)`.
pub fn compare(latest: &[Heading], prior: &[Heading]) -> Compared {
    compare_tokens(&token_lists(latest), &token_lists(prior))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status {
    Added,
    Removed,
    Reworded,
    Unchanged,
}

impl Status {
    pub fn as_str(self) -> &'static str {
        match self {
            Status::Added => "added",
            Status::Removed => "removed",
            Status::Reworded => "reworded",
            Status::Unchanged => "unchanged",
        }
    }
}

/// One `ChangeRow`: indices into the latest and prior heading lists.
#[derive(Clone, Debug, PartialEq)]
pub struct Row {
    pub id: String,
    pub status: Status,
    pub latest: Option<usize>,
    pub prior: Option<usize>,
    pub similarity: Option<f64>,
}

/// `ChangeCounts`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Counts {
    pub added: usize,
    pub removed: usize,
    pub reworded: usize,
    pub unchanged: usize,
    pub latest_headings: usize,
    pub prior_headings: usize,
}

fn row_id(latest_accession: &str, prior_accession: &str, status: Status, newest: &str, older: &str) -> String {
    let identity = format!("{latest_accession}:{prior_accession}:{}:{newest}:{older}", status.as_str());
    canon::sha256_hex(identity.as_bytes())[..16].to_string()
}

/// `changes._compare`: added, removed, reworded, then the retained pairs
/// recovered from the remaining headings in the engine's greedy order.
pub fn change_rows(
    latest_accession: &str,
    prior_accession: &str,
    newest: &[Heading],
    older: &[Heading],
) -> Result<(Vec<Row>, Counts), Error> {
    let newest_tokens = token_lists(newest);
    let older_tokens = token_lists(older);
    let compared = compare_tokens(&newest_tokens, &older_tokens);
    let row = |status: Status, latest: Option<usize>, prior: Option<usize>, similarity: Option<f64>| Row {
        id: row_id(
            latest_accession,
            prior_accession,
            status,
            latest.map_or("", |index| newest[index].text.as_str()),
            prior.map_or("", |index| older[index].text.as_str()),
        ),
        status,
        latest,
        prior,
        similarity,
    };
    let mut rows: Vec<Row> = Vec::with_capacity(newest.len() + compared.removed.len());
    rows.extend(compared.new.iter().map(|&index| row(Status::Added, Some(index), None, None)));
    rows.extend(compared.removed.iter().map(|&index| row(Status::Removed, None, Some(index), None)));
    rows.extend(
        compared.reworded.iter().map(|&(previous, current, score)| row(Status::Reworded, Some(current), Some(previous), Some(score))),
    );
    let mut excluded_latest = vec![false; newest.len()];
    let mut excluded_prior = vec![false; older.len()];
    for &index in &compared.new {
        excluded_latest[index] = true;
    }
    for &index in &compared.removed {
        excluded_prior[index] = true;
    }
    for &(previous, current, _) in &compared.reworded {
        excluded_latest[current] = true;
        excluded_prior[previous] = true;
    }
    let mut remaining: Vec<usize> = (0..older.len()).filter(|&index| !excluded_prior[index]).collect();
    for current in (0..newest.len()).filter(|&index| !excluded_latest[index]) {
        let mut best: Option<(usize, f64)> = None;
        for (position, &candidate) in remaining.iter().enumerate() {
            let score = jaccard(&newest_tokens[current], &older_tokens[candidate]);
            if best.map_or(true, |(_, top)| score > top) {
                best = Some((position, score));
            }
        }
        let Some((position, score)) = best else {
            return Err(Error::py("ValueError", "max() iterable argument is empty".to_string()));
        };
        let previous = remaining.remove(position);
        rows.push(row(Status::Unchanged, Some(current), Some(previous), Some(round3(score))));
    }
    let counts = Counts {
        added: compared.new.len(),
        removed: compared.removed.len(),
        reworded: compared.reworded.len(),
        unchanged: compared.kept,
        latest_headings: newest.len(),
        prior_headings: older.len(),
    };
    Ok((rows, counts))
}

// ---------------------------------------------------------------- scopes --

/// One (form, item) comparison's sections and wording (`changes.SCOPES`).
pub struct Scope {
    pub form: &'static str,
    pub item: &'static str,
    /// (filing form, section label read from it)
    pub sections: &'static [(&'static str, &'static str)],
    pub method: &'static str,
    pub insufficient_selected: &'static str,
    pub insufficient_latest: &'static str,
    pub passage_limit: &'static str,
    pub missing_section: &'static str,
    pub no_headings: &'static str,
    pub heading_limit: &'static str,
    pub ready_selected: &'static str,
    pub ready_latest: &'static str,
    pub ready_suffix: &'static str,
    pub ready_synthetic: &'static str,
}

impl Scope {
    fn section(&self, form: &str) -> Result<&'static str, Error> {
        self.sections
            .iter()
            .find(|(name, _)| *name == form)
            .map(|(_, label)| *label)
            .ok_or_else(|| Error::py("KeyError", format!("'{form}'")))
    }
}

const REVIEW_RISKS_PASSAGES: &str =
    "This comparison exceeds the bounded passage limit. Open the two filings to review their risk factors.";
const REVIEW_RISKS_HEADINGS: &str =
    "This comparison exceeds the bounded heading limit. Open the two filings to review their risk factors.";
const ANNUAL_SELECTED: &str = "No earlier indexed annual fiscal period is available for this selected filing.";
const ANNUAL_LATEST: &str = "Changes need two indexed 10-Ks for different fiscal periods.";
const ANNUAL_READY_SELECTED: &str =
    "Compared the selected 10-K with the preceding indexed fiscal period filed by its filing date. ";
const ANNUAL_READY_LATEST: &str = "Compared the two latest indexed 10-K fiscal periods. ";
const SYNTHETIC_HEADINGS: &str = "Synthetic heading changes for demonstrating the workspace; not real SEC disclosures.";

pub static SCOPES: [Scope; 3] = [
    Scope {
        form: "10-K",
        item: "1A",
        sections: &[("10-K", "1A")],
        method: "Compares single-sentence risk-heading candidates extracted from indexed Item 1A passages. \
Matching uses word overlap: at least 85% is grouped as similar or unchanged, 50–85% as reworded. \
This is a heading comparison, not a complete redline; added or removed wording does not prove a risk appeared or disappeared.",
        insufficient_selected: ANNUAL_SELECTED,
        insufficient_latest: ANNUAL_LATEST,
        passage_limit: REVIEW_RISKS_PASSAGES,
        missing_section: "Item 1A passages are not indexed for both filings. No change counts can be inferred from missing text.",
        no_headings: "The heading extractor could not identify comparable risk headings in both filings. Open their Item 1A text to review the wording.",
        heading_limit: REVIEW_RISKS_HEADINGS,
        ready_selected: ANNUAL_READY_SELECTED,
        ready_latest: ANNUAL_READY_LATEST,
        ready_suffix: "Counts describe extracted Item 1A heading candidates only; indexed text may be incomplete and intervening filings may be missing.",
        ready_synthetic: SYNTHETIC_HEADINGS,
    },
    Scope {
        form: "10-K",
        item: "7",
        sections: &[("10-K", "7")],
        method: "Compares single-sentence paragraph candidates extracted from indexed Item 7 (MD&A) passages: short headings and \
one-sentence explanations. Matching uses word overlap: at least 85% is grouped as similar or unchanged, 50–85% as \
reworded. This is a sentence-candidate comparison, not a complete redline; changed figures or wording do not by \
themselves describe a trend, and added or removed wording does not prove a discussion appeared or disappeared.",
        insufficient_selected: ANNUAL_SELECTED,
        insufficient_latest: ANNUAL_LATEST,
        passage_limit: "This comparison exceeds the bounded passage limit. Open the two filings to review their MD&A.",
        missing_section: "Item 7 (MD&A) passages are not indexed for both filings. No change counts can be inferred from missing text.",
        no_headings: "The extractor could not identify comparable single-sentence MD&A candidates in both filings. \
Open their Item 7 text to review the wording.",
        heading_limit: "This comparison exceeds the bounded sentence-candidate limit. Open the two filings to review their MD&A.",
        ready_selected: ANNUAL_READY_SELECTED,
        ready_latest: ANNUAL_READY_LATEST,
        ready_suffix: "Counts describe extracted Item 7 sentence candidates only; indexed text may be incomplete and intervening \
filings may be missing.",
        ready_synthetic: "Synthetic MD&A sentence changes for demonstrating the workspace; not real SEC disclosures.",
    },
    Scope {
        form: "10-Q",
        item: "1A",
        sections: &[("10-Q", "PII-1A"), ("10-K", "1A")],
        method: "Compares single-sentence risk-heading candidates extracted from indexed 10-Q Part II Item 1A passages with those of \
the most recent earlier periodic report (10-Q Part II Item 1A or 10-K Item 1A) whose indexed passages contain heading \
candidates. Matching uses word overlap: at least 85% is grouped as similar or unchanged, 50–85% as reworded. This is a \
heading comparison, not a complete redline; a 10-Q may present only changes to previously disclosed risk factors, so \
added or removed wording does not prove a risk appeared or disappeared.",
        insufficient_selected: "No earlier indexed periodic report (10-Q or 10-K) is available for this selected filing.",
        insufficient_latest: "Changes need an indexed 10-Q and an earlier indexed periodic report for a different fiscal period.",
        passage_limit: REVIEW_RISKS_PASSAGES,
        missing_section: "Risk-factor passages (10-Q Part II Item 1A or 10-K Item 1A) are not indexed for both filings. \
No change counts can be inferred from missing text.",
        no_headings: "The heading extractor could not identify comparable risk headings in both filings. A 10-Q often refers to \
the annual report's risk factors instead of repeating them; open the risk-factor text to review the wording.",
        heading_limit: REVIEW_RISKS_HEADINGS,
        ready_selected: "Compared the selected 10-Q with the most recent earlier periodic report whose indexed risk factors contain heading candidates",
        ready_latest: "Compared the latest indexed 10-Q with the most recent earlier periodic report whose indexed risk factors contain heading candidates",
        ready_suffix: "Counts describe extracted risk-heading candidates only; a 10-Q may list only changes to previously disclosed \
risk factors, so a heading absent from the 10-Q does not show that a risk was removed. Indexed text may be incomplete.",
        ready_synthetic: SYNTHETIC_HEADINGS,
    },
];

/// The scope for a (form, item) pair, as `changes.SCOPES[(form, item)]`.
pub fn scope(form: &str, item: &str) -> Result<&'static Scope, Error> {
    SCOPES
        .iter()
        .find(|scope| scope.form == form && scope.item == item)
        .ok_or_else(|| Error::py("KeyError", format!("('{form}', '{item}')")))
}

// ----------------------------------------------------------------- input --

/// A compared filing: its `FilingIdentity` JSON, passed through unchanged.
#[derive(Clone, Debug)]
pub struct Filing<'a> {
    pub identity: Value<'a>,
    pub accession: String,
    pub form: String,
    pub report_date: Option<String>,
}

/// `ChangesInput` (see `api/services/changes.py`).
#[derive(Clone, Debug)]
pub struct ChangesInput<'a> {
    pub ticker: String,
    pub form: String,
    pub item: String,
    pub selected: bool,
    pub synthetic: bool,
    pub skipped: i64,
    pub max_chunks: i64,
    pub max_headings: i64,
    pub pair: Vec<Filing<'a>>,
    pub chunk_sets: Vec<Vec<Chunk<'a>>>,
}

fn field<'v, 'a>(object: &'v Object<'a>, key: &str) -> Result<&'v Value<'a>, Error> {
    object.get(key).ok_or_else(|| Error::py("KeyError", format!("'{key}'")))
}

fn string(value: &Value<'_>, what: &str) -> Result<String, Error> {
    match value {
        Value::Str(raw) => Ok(raw.decode()?.into_owned()),
        _ => Err(Error::Contract(format!("{what} is not a string"))),
    }
}

fn integer(value: &Value<'_>, what: &str) -> Result<i64, Error> {
    match value {
        Value::Int(text) => text.parse().map_err(|_| Error::unsupported(&format!("{what} outside 64 bits"))),
        _ => Err(Error::Contract(format!("{what} is not an integer"))),
    }
}

fn boolean(value: &Value<'_>, what: &str) -> Result<bool, Error> {
    match value {
        Value::Bool(flag) => Ok(*flag),
        _ => Err(Error::Contract(format!("{what} is not a boolean"))),
    }
}

fn array<'v, 'a>(value: &'v Value<'a>, what: &str) -> Result<&'v [Value<'a>], Error> {
    match value {
        Value::Array(items) => Ok(items),
        _ => Err(Error::Contract(format!("{what} is not a list"))),
    }
}

fn object<'v, 'a>(value: &'v Value<'a>, what: &str) -> Result<&'v Object<'a>, Error> {
    value.as_object().ok_or_else(|| Error::Contract(format!("{what} is not an object")))
}

impl<'a> Filing<'a> {
    pub fn from_value(identity: &Value<'a>) -> Result<Self, Error> {
        let fields = object(identity, "pair entry")?;
        let report_date = match field(fields, "report_date")? {
            Value::Null => None,
            value => Some(string(value, "report_date")?),
        };
        Ok(Filing {
            identity: identity.clone(),
            accession: string(field(fields, "accession")?, "accession")?,
            form: string(field(fields, "form")?, "form")?,
            report_date,
        })
    }

    fn fields(&self) -> &Object<'a> {
        self.identity.as_object().expect("checked in from_value")
    }
}

impl<'a> Chunk<'a> {
    pub fn from_value(value: &Value<'a>) -> Result<Self, Error> {
        let fields = object(value, "chunk")?;
        let content = match field(fields, "content")? {
            Value::Null => None,
            Value::Str(raw) => Some(raw.decode()?),
            _ => return Err(Error::Contract("chunk content is not a string".to_string())),
        };
        Ok(Chunk { id: integer(field(fields, "id")?, "chunk id")?, content })
    }
}

impl<'a> ChangesInput<'a> {
    /// Read `ChangesInput.to_json()` from a parsed document.
    pub fn from_value(document: &Value<'a>) -> Result<Self, Error> {
        let fields = object(document, "input")?;
        let pair = array(field(fields, "pair")?, "pair")?.iter().map(Filing::from_value).collect::<Result<Vec<_>, _>>()?;
        let chunk_sets = array(field(fields, "chunks")?, "chunks")?
            .iter()
            .map(|set| array(set, "chunk set")?.iter().map(Chunk::from_value).collect::<Result<Vec<_>, _>>())
            .collect::<Result<Vec<_>, _>>()?;
        Ok(ChangesInput {
            ticker: string(field(fields, "ticker")?, "ticker")?,
            form: string(field(fields, "form")?, "form")?,
            item: string(field(fields, "item")?, "item")?,
            selected: boolean(field(fields, "selected")?, "selected")?,
            synthetic: boolean(field(fields, "synthetic")?, "synthetic")?,
            skipped: integer(field(fields, "skipped")?, "skipped")?,
            max_chunks: integer(field(fields, "max_chunks")?, "max_chunks")?,
            max_headings: integer(field(fields, "max_headings")?, "max_headings")?,
            pair,
            chunk_sets,
        })
    }
}

// ---------------------------------------------------------------- output --

/// Why a comparison is or is not available (`ChangesOut.reason`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reason {
    Ready,
    InsufficientFilings,
    MissingSection,
    NoHeadings,
    LimitExceeded,
}

impl Reason {
    pub fn as_str(self) -> &'static str {
        match self {
            Reason::Ready => "ready",
            Reason::InsufficientFilings => "insufficient_filings",
            Reason::MissingSection => "missing_section",
            Reason::NoHeadings => "no_headings",
            Reason::LimitExceeded => "limit_exceeded",
        }
    }
}

/// A ready comparison: both filings' headings and the rows that index them.
pub struct Comparison {
    pub newest: Vec<Heading>,
    pub older: Vec<Heading>,
    pub rows: Vec<Row>,
    pub counts: Counts,
}

/// The engine's result before serialization.
pub struct Changes {
    pub reason: Reason,
    pub message: String,
    pub comparison: Option<Comparison>,
}

fn ready_message(scope: &Scope, input: &ChangesInput<'_>) -> String {
    if input.synthetic {
        return scope.ready_synthetic.to_string();
    }
    let lead = if input.selected { scope.ready_selected } else { scope.ready_latest };
    if scope.form != "10-Q" {
        return format!("{lead}{}", scope.ready_suffix);
    }
    let prior = &input.pair[1];
    let period = prior.report_date.as_deref().unwrap_or("an unreported period");
    let passed = if input.skipped != 0 {
        let plural = input.skipped != 1;
        format!(
            "{} nearer periodic report{} without risk-heading candidates {} passed over. ",
            input.skipped,
            if plural { "s" } else { "" },
            if plural { "were" } else { "was" }
        )
    } else {
        String::new()
    };
    format!("{lead} (the {} for the period ended {period}). {passed}{}", prior.form, scope.ready_suffix)
}

/// `changes.build_changes` without serialization.
pub fn build_changes(input: &ChangesInput<'_>) -> Result<Changes, Error> {
    let scope = scope(&input.form, &input.item)?;
    let message = if input.selected { scope.insufficient_selected } else { scope.insufficient_latest };
    let unavailable = |reason: Reason, message: &str| Changes { reason, message: message.to_string(), comparison: None };
    if input.pair.len() < 2 {
        return Ok(unavailable(Reason::InsufficientFilings, message));
    }
    if input.chunk_sets.iter().any(|chunks| chunks.len() as i64 > input.max_chunks) {
        return Ok(unavailable(Reason::LimitExceeded, scope.passage_limit));
    }
    if input.chunk_sets.iter().any(|chunks| chunks.is_empty()) {
        return Ok(unavailable(Reason::MissingSection, scope.missing_section));
    }
    if input.chunk_sets.len() != 2 {
        return Err(Error::py("ValueError", "expected two chunk sets for two filings".to_string()));
    }
    let newest = headings_of(&input.chunk_sets[0]);
    let older = headings_of(&input.chunk_sets[1]);
    if newest.is_empty() || older.is_empty() {
        return Ok(unavailable(Reason::NoHeadings, scope.no_headings));
    }
    if newest.len().max(older.len()) as i64 > input.max_headings {
        return Ok(unavailable(Reason::LimitExceeded, scope.heading_limit));
    }
    // KeyError for a form the scope does not read, as `scope.sections[form]`.
    scope.section(&input.pair[0].form)?;
    scope.section(&input.pair[1].form)?;
    let (rows, counts) = change_rows(&input.pair[0].accession, &input.pair[1].accession, &newest, &older)?;
    let comparison = Comparison { newest, older, rows, counts };
    Ok(Changes { reason: Reason::Ready, message: ready_message(scope, input), comparison: Some(comparison) })
}

fn write_key(out: &mut String, key: &str) {
    canon::write_str(out, key);
    out.push(':');
}

fn write_heading(out: &mut String, heading: &Heading, filing: &Filing<'_>, item: &str) -> Result<(), Error> {
    let fields = filing.fields();
    out.push('{');
    write_key(out, "text");
    canon::write_str(out, &heading.text);
    out.push(',');
    write_key(out, "accession");
    canon::write_str(out, &filing.accession);
    out.push(',');
    write_key(out, "document_id");
    canon::write_value(out, field(fields, "document_id")?)?;
    out.push(',');
    write_key(out, "chunk_id");
    out.push_str(&heading.chunk_id.to_string());
    out.push(',');
    write_key(out, "item");
    canon::write_str(out, item);
    out.push(',');
    write_key(out, "source_url");
    canon::write_value(out, field(fields, "source_url")?)?;
    out.push('}');
    Ok(())
}

/// `build_changes(input).model_dump(mode="json")` as the golden compact JSON.
pub fn changes_json(input: &ChangesInput<'_>) -> Result<String, Error> {
    render(input, &build_changes(input)?)
}

/// The compact JSON of a computed comparison (`ChangesOut.model_dump(mode="json")`).
pub fn render(input: &ChangesInput<'_>, changes: &Changes) -> Result<String, Error> {
    let scope = scope(&input.form, &input.item)?;
    let mut out = String::new();
    out.push('{');
    write_key(&mut out, "ticker");
    canon::write_str(&mut out, &input.ticker);
    out.push(',');
    write_key(&mut out, "form");
    canon::write_str(&mut out, &input.form);
    out.push(',');
    write_key(&mut out, "item");
    canon::write_str(&mut out, &input.item);
    for (key, index) in [("latest", 0), ("prior", 1)] {
        out.push(',');
        write_key(&mut out, key);
        match input.pair.get(index) {
            Some(filing) => canon::write_value(&mut out, &filing.identity)?,
            None => out.push_str("null"),
        }
    }
    out.push(',');
    write_key(&mut out, "comparison_available");
    out.push_str(if changes.reason == Reason::Ready { "true" } else { "false" });
    out.push(',');
    write_key(&mut out, "reason");
    canon::write_str(&mut out, changes.reason.as_str());
    out.push(',');
    write_key(&mut out, "counts");
    match &changes.comparison {
        None => out.push_str("null"),
        Some(Comparison { counts, .. }) => {
            let values = [
                ("added", counts.added),
                ("removed", counts.removed),
                ("reworded", counts.reworded),
                ("unchanged", counts.unchanged),
                ("latest_headings", counts.latest_headings),
                ("prior_headings", counts.prior_headings),
            ];
            out.push('{');
            for (index, (key, value)) in values.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                write_key(&mut out, key);
                out.push_str(&value.to_string());
            }
            out.push('}');
        }
    }
    out.push(',');
    write_key(&mut out, "rows");
    out.push('[');
    if let Some(Comparison { newest, older, rows, .. }) = &changes.comparison {
        let latest_item = scope.section(&input.pair[0].form)?;
        let prior_item = scope.section(&input.pair[1].form)?;
        for (index, row) in rows.iter().enumerate() {
            if index > 0 {
                out.push(',');
            }
            out.push('{');
            write_key(&mut out, "id");
            canon::write_str(&mut out, &row.id);
            out.push(',');
            write_key(&mut out, "status");
            canon::write_str(&mut out, row.status.as_str());
            out.push(',');
            write_key(&mut out, "latest");
            match row.latest {
                Some(position) => write_heading(&mut out, &newest[position], &input.pair[0], latest_item)?,
                None => out.push_str("null"),
            }
            out.push(',');
            write_key(&mut out, "prior");
            match row.prior {
                Some(position) => write_heading(&mut out, &older[position], &input.pair[1], prior_item)?,
                None => out.push_str("null"),
            }
            out.push(',');
            write_key(&mut out, "similarity");
            match row.similarity {
                Some(score) => canon::write_float(&mut out, score)?,
                None => out.push_str("null"),
            }
            out.push('}');
        }
    }
    out.push(']');
    let ready = changes.reason == Reason::Ready;
    let strings = [
        ("source", if input.synthetic { "DEMO · SYNTHETIC" } else { "SEC · INDEXED HEADINGS" }),
    ];
    for (key, value) in strings {
        out.push(',');
        write_key(&mut out, key);
        canon::write_str(&mut out, value);
    }
    out.push(',');
    write_key(&mut out, "is_synthetic");
    out.push_str(if input.synthetic { "true" } else { "false" });
    out.push(',');
    write_key(&mut out, "availability");
    canon::write_str(&mut out, if ready { "healthy" } else { "degraded" });
    out.push(',');
    write_key(&mut out, "coverage");
    canon::write_str(&mut out, if input.synthetic { "synthetic" } else { "indexed_headings" });
    out.push(',');
    write_key(&mut out, "message");
    canon::write_str(&mut out, &changes.message);
    out.push(',');
    write_key(&mut out, "method");
    canon::write_str(&mut out, scope.method);
    out.push('}');
    Ok(out)
}

/// The one-call boundary: `ChangesInput.to_json()` bytes in, `ChangesOut` compact JSON out.
pub fn changes_from_json(input: &[u8]) -> Result<String, Error> {
    let document = pyjson::parse(input)?;
    changes_json(&ChangesInput::from_value(&document)?)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paragraphs_split_like_python_re_split() {
        assert_eq!(split_paragraphs("a\n \nb"), vec!["a", "b"]);
        assert_eq!(split_paragraphs("a\n\n\n b\nc"), vec!["a", " b\nc"]);
        assert_eq!(split_paragraphs("a\n \t \n \n x"), vec!["a", " x"]);
        assert_eq!(split_paragraphs("a\n b"), vec!["a\n b"]);
        assert_eq!(split_paragraphs("\n\n"), vec!["", ""]);
        assert_eq!(split_paragraphs(""), vec![""]);
        assert_eq!(split_paragraphs("x\n\u{2003}\n"), vec!["x", ""]);
    }

    #[test]
    fn abbreviations_and_sentence_breaks_follow_the_regexes() {
        let mask = |text: &str| mask_abbreviations(&text.chars().collect::<Vec<_>>()).into_iter().collect::<String>();
        assert_eq!(mask("U.S. Steel Corp. sells"), "X Steel X sells");
        assert_eq!(mask("Corporation. Co. No. 5"), "Corporation. X X 5");
        assert_eq!(mask("canvs. e.g. i.e. etc."), "canvs. X X X");
        let breaks = |text: &str| has_sentence_break(&text.chars().collect::<Vec<_>>());
        assert!(breaks("One. Two"));
        assert!(!breaks("One.Two"));
        assert!(!breaks("One. two"));
        assert!(breaks("Why?  Now"));
    }

    #[test]
    fn item_lines_match_case_insensitively_with_unicode_digits() {
        assert!(starts_with_item("ITEM 1A. Risk Factors and more text here"));
        assert!(starts_with_item("\u{130}tem \u{663} something"));
        assert!(!starts_with_item("Items 1 and 2"));
        assert!(!starts_with_item("Item A"));
    }

    #[test]
    fn rounding_matches_python_half_even_on_the_exact_value() {
        assert_eq!(round3(0.5625), 0.562);
        assert_eq!(round3(0.6875), 0.688);
        assert_eq!(round3(2.0 / 3.0), 0.667);
        assert_eq!(round3(0.0005), 0.001); // 0.0005 is slightly above the tie in binary
        assert_eq!(round3(1.0), 1.0);
    }

    #[test]
    fn similarity_is_jaccard_over_content_words() {
        assert_eq!(similarity("the company's costs rose", "company's costs fell"), 0.5);
        assert_eq!(similarity("the of", "costs"), 0.0);
        assert_eq!(tokens("u.s. 10-k’s rates, 5% and $3"), vec!["10-k", "3", "5%", "rates", "s", "u.s."]);
    }
}
