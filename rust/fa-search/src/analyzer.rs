//! `to_tsvector('english', text)`: the parser port, the `english_stem`
//! dictionary (Postgres' `english.stop` list, then Snowball English) for word
//! types, `simple` (lowercase) for the rest, and Postgres' position rules.

use std::collections::{BTreeMap, HashSet};
use std::sync::OnceLock;

use rust_stemmers::{Algorithm, Stemmer};

use crate::pgparse::{self, Kind};

/// Postgres `src/backend/snowball/stopwords/english.stop` (127 words).
pub const ENGLISH_STOP_WORDS: [&str; 127] = [
    "i", "me", "my", "myself", "we", "our", "ours", "ourselves", "you", "your", "yours", "yourself",
    "yourselves", "he", "him", "his", "himself", "she", "her", "hers", "herself", "it", "its", "itself",
    "they", "them", "their", "theirs", "themselves", "what", "which", "who", "whom", "this", "that",
    "these", "those", "am", "is", "are", "was", "were", "be", "been", "being", "have", "has", "had",
    "having", "do", "does", "did", "doing", "a", "an", "the", "and", "but", "if", "or", "because", "as",
    "until", "while", "of", "at", "by", "for", "with", "about", "against", "between", "into", "through",
    "during", "before", "after", "above", "below", "to", "from", "up", "down", "in", "out", "on", "off",
    "over", "under", "again", "further", "then", "once", "here", "there", "when", "where", "why", "how",
    "all", "any", "both", "each", "few", "more", "most", "other", "some", "such", "no", "nor", "not",
    "only", "own", "same", "so", "than", "too", "very", "s", "t", "can", "will", "just", "don", "should",
    "now",
];

/// Postgres `MAXENTRYPOS - 1`: positions above it are clamped.
pub const MAX_POSITION: u32 = 16383;
/// Postgres keeps at most `MAXNUMPOS - 1` positions per lexeme.
pub const MAX_POSITIONS_PER_LEXEME: usize = 255;
/// Postgres skips words of `MAXSTRLEN` bytes or more.
const MAX_WORD_BYTES: usize = 2047;
/// The Snowball dictionary leaves words over 1000 bytes unstemmed.
const MAX_STEM_BYTES: usize = 1000;

fn stemmer() -> &'static Stemmer {
    static STEMMER: OnceLock<Stemmer> = OnceLock::new();
    STEMMER.get_or_init(|| Stemmer::create(Algorithm::English))
}

pub fn is_stop_word(lower: &str) -> bool {
    static SET: OnceLock<HashSet<&'static str>> = OnceLock::new();
    SET.get_or_init(|| ENGLISH_STOP_WORDS.iter().copied().collect()).contains(lower)
}

/// The lexeme a dictionary makes of one token, or `None` for a stop word.
pub fn lexize(kind: Kind, text: &str) -> Option<String> {
    let lower = text.to_lowercase();
    if !kind.is_stemmed() {
        return Some(lower);
    }
    if lower.is_empty() || is_stop_word(&lower) {
        return None;
    }
    if lower.len() > MAX_STEM_BYTES {
        return Some(lower);
    }
    Some(stemmer().stem(&lower).into_owned())
}

/// One lexeme occurrence with its Postgres position (1-based).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Lexeme {
    pub text: String,
    pub position: u32,
}

/// Every lexeme occurrence of `text` in position order, before Postgres'
/// per-lexeme position cap (stop words take a position but emit nothing).
pub fn parse_lexemes(text: &str) -> Vec<Lexeme> {
    let mut out = Vec::new();
    let mut position: u32 = 0;
    for token in pgparse::parse(text) {
        if token.text.len() >= MAX_WORD_BYTES {
            continue;
        }
        position += 1;
        if let Some(lexeme) = lexize(token.kind, &token.text) {
            out.push(Lexeme { text: lexeme, position: position.min(MAX_POSITION) });
        }
    }
    out
}

/// A tsvector: lexeme -> sorted unique positions, capped as Postgres does.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct TsVector {
    pub entries: BTreeMap<String, Vec<u32>>,
}

impl TsVector {
    pub fn from_lexemes(lexemes: &[Lexeme]) -> Self {
        let mut entries: BTreeMap<String, Vec<u32>> = BTreeMap::new();
        for lexeme in lexemes {
            entries.entry(lexeme.text.clone()).or_default().push(lexeme.position);
        }
        for positions in entries.values_mut() {
            positions.sort_unstable();
            positions.dedup();
            // uniqueWORD: stop at 255 positions or once the clamp value is reached.
            if let Some(clamp) = positions.iter().position(|&p| p == MAX_POSITION) {
                positions.truncate(clamp + 1);
            }
            positions.truncate(MAX_POSITIONS_PER_LEXEME);
        }
        TsVector { entries }
    }

    /// `cnt_length`: the number of stored positions (the length ts_rank_cd
    /// normalizes by).
    pub fn cnt_length(&self) -> u32 {
        self.entries.values().map(|p| p.len().max(1) as u32).sum()
    }

    /// The `tsvector::text` form, for comparison with Postgres.
    pub fn to_pg_text(&self) -> String {
        let mut out = String::new();
        // Postgres orders lexemes bytewise (length breaks prefix ties), which
        // is the BTreeMap order of Rust strings.
        for (lexeme, positions) in &self.entries {
            if !out.is_empty() {
                out.push(' ');
            }
            out.push_str(&quote_lexeme(lexeme));
            out.push(':');
            let joined: Vec<String> = positions.iter().map(|p| p.to_string()).collect();
            out.push_str(&joined.join(","));
        }
        out
    }
}

/// Postgres quoting of a lexeme in tsvector/tsquery text.
pub fn quote_lexeme(lexeme: &str) -> String {
    let mut out = String::with_capacity(lexeme.len() + 2);
    out.push('\'');
    for c in lexeme.chars() {
        if c == '\'' || c == '\\' {
            out.push(c);
        }
        out.push(c);
    }
    out.push('\'');
    out
}

/// `to_tsvector('english', text)`.
pub fn to_tsvector(text: &str) -> TsVector {
    TsVector::from_lexemes(&parse_lexemes(text))
}

/// The tokens the index stores for `text`: every kept (lexeme, position)
/// in position order, plus `cnt_length`.
pub fn index_tokens(text: &str) -> (Vec<Lexeme>, u32) {
    let vector = to_tsvector(text);
    let mut tokens: Vec<Lexeme> = vector
        .entries
        .iter()
        .flat_map(|(lexeme, positions)| positions.iter().map(|&p| Lexeme { text: lexeme.clone(), position: p }))
        .collect();
    tokens.sort_by(|a, b| a.position.cmp(&b.position).then_with(|| a.text.cmp(&b.text)));
    (tokens, vector.cnt_length())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stop_words_take_a_position_but_emit_no_lexeme() {
        assert_eq!(to_tsvector("the fat cat").to_pg_text(), "'cat':3 'fat':2");
    }

    #[test]
    fn stems_words_with_snowball_english() {
        assert_eq!(to_tsvector("Generously quoted tariffs").to_pg_text(), "'generous':1 'quot':2 'tariff':3");
    }

    #[test]
    fn keeps_numbers_and_hosts_lowercased_but_unstemmed() {
        assert_eq!(to_tsvector("$1,234.5 WWW.SEC.GOV").to_pg_text(), "'1':1 '234.5':2 'www.sec.gov':3");
    }

    // Expected values from Postgres 17: to_tsvector('english', ...).
    #[test]
    fn reads_underscored_file_names_as_one_host() {
        assert_eq!(
            to_tsvector("gold-ex99_1.htm EX-99.1 foo_bar.baz abc_def").to_pg_text(),
            "'-99.1':3 'abc':5 'def':6 'ex':2 'foo_bar.baz':4 'gold-ex99_1.htm':1"
        );
    }

    #[test]
    fn digits_after_a_hyphenated_word_are_unsigned() {
        assert_eq!(
            to_tsvector("pre-COVID-19 production, COVID-19").to_pg_text(),
            "'-19':7 '19':4 'covid':3,6 'pre':2 'pre-covid':1 'product':5"
        );
    }

    #[test]
    fn caps_a_lexeme_at_255_positions() {
        let text = "risk ".repeat(300);
        let vector = to_tsvector(&text);
        assert_eq!(vector.entries["risk"].len(), 255);
        assert_eq!(vector.cnt_length(), 255);
    }

    #[test]
    fn stop_word_list_is_the_postgres_list() {
        assert_eq!(ENGLISH_STOP_WORDS.len(), 127);
        assert!(is_stop_word("s") && is_stop_word("don") && !is_stop_word("company"));
    }
}
