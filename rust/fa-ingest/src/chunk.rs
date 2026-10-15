//! Chunking, exact to `fa.chunking.SectionAwareSplitter.split_filing` (and
//! `split_text_with_headings`, `_paragraph_blocks`, `_is_subsection_heading`,
//! `_table_header_rows`, `_assign_parent_windows`, `make_header`,
//! `embedding_input`).
//!
//! Token counts, hard splits and overlap seeds use [`crate::bpe`] (tiktoken
//! `cl100k_base`), including its two edge behaviours: a token slice that cuts
//! a multi-byte character decodes with U+FFFD, and text that contains a
//! special token (`<|endoftext|>` ...) raises `ValueError`, which aborts the
//! whole filing exactly as the Python call does.

use crate::bpe::{check_special, cl100k, next_piece, Cl100k};
use crate::canon;
use crate::error::Error;
use crate::pychar::{is_digit, is_word};
use crate::pystr::{self, char_len, strip, strip_chars};

/// `SectionAwareSplitter(child_tokens, overlap_tokens, parent_tokens)`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SplitterConfig {
    pub child_tokens: i64,
    pub overlap_tokens: i64,
    pub parent_tokens: i64,
}

impl Default for SplitterConfig {
    /// The production settings (`fa/config.py`: 350, 50, 1500), the ones the goldens pin.
    fn default() -> Self {
        SplitterConfig { child_tokens: 350, overlap_tokens: 50, parent_tokens: 1500 }
    }
}

/// One input section (`fa.parse.Section` without its ordinal, which chunking ignores).
#[derive(Clone, Copy, Debug)]
pub struct SectionText<'a> {
    pub label: &'a str,
    pub title: &'a str,
    pub text: &'a str,
}

impl<'a> From<&'a crate::split::Section<'a>> for SectionText<'a> {
    fn from(section: &'a crate::split::Section<'a>) -> Self {
        SectionText { label: &section.label, title: section.title, text: &section.text }
    }
}

/// The filing identity `split_filing` puts in every header.
#[derive(Clone, Copy, Debug)]
pub struct FilingContext<'a> {
    pub company: &'a str,
    pub form: &'a str,
    pub report_date: Option<&'a str>,
    pub filing_date: &'a str,
    pub fiscal_label: Option<&'a str>,
}

/// One chunk row (the golden field order).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Chunk {
    pub ordinal: usize,
    pub section_label: String,
    pub section_title: String,
    pub subsection: String,
    pub parent_start: usize,
    pub parent_end: usize,
    pub token_count: usize,
    pub header: String,
    pub content: String,
}

impl Chunk {
    /// `fa.chunking.embedding_input`: what gets embedded.
    pub fn embedding_input(&self) -> String {
        format!("{}\n\n{}", self.header, self.content)
    }

    /// The golden keys before `content`, without the closing brace.
    fn write_fields(&self, out: &mut String) {
        out.push_str(&format!("{{\"ordinal\":{},\"section_label\":", self.ordinal));
        canon::write_str(out, &self.section_label);
        out.push_str(",\"section_title\":");
        canon::write_str(out, &self.section_title);
        out.push_str(",\"subsection\":");
        canon::write_str(out, &self.subsection);
        out.push_str(&format!(
            ",\"parent_start\":{},\"parent_end\":{},\"token_count\":{},\"header\":",
            self.parent_start, self.parent_end, self.token_count
        ));
        canon::write_str(out, &self.header);
    }

    /// `dumps(chunk)` with the golden keys in order.
    pub fn write_json(&self, out: &mut String) {
        self.write_fields(out);
        out.push_str(",\"content\":");
        canon::write_str(out, &self.content);
        out.push('}');
    }
}

/// Python truthiness of an optional string.
fn truthy(value: Option<&str>) -> Option<&str> {
    value.filter(|text| !text.is_empty())
}

/// `fa.chunking.make_header`.
pub fn make_header(
    company: &str,
    form: &str,
    report_date: Option<&str>,
    filing_date: &str,
    section_title: &str,
    fiscal_label: Option<&str>,
    subsection: Option<&str>,
) -> String {
    let mut period = match truthy(report_date) {
        Some(date) => format!("period ended {date}"),
        None => format!("filed {filing_date}"),
    };
    if let Some(label) = truthy(fiscal_label) {
        period = format!("{period}, {label}");
    }
    let mut header = format!("{company} | {form} ({period}) | {section_title}");
    if let Some(subsection) = truthy(subsection) {
        header = format!("{header} | {subsection}");
    }
    header
}

/// Python floor division.
fn floor_div(a: i64, b: i64) -> i64 {
    a.div_euclid(b) - if b < 0 && a.rem_euclid(b) != 0 { 1 } else { 0 }
}

/// Python `seq[start:stop]` bounds for `0 <= start` and any `stop`.
fn slice_to(len: usize, start: usize, stop: i64) -> std::ops::Range<usize> {
    let len_i = len as i64;
    let stop = if stop < 0 { (stop + len_i).max(0) } else { stop.min(len_i) } as usize;
    start.min(len)..stop.max(start.min(len))
}

/// Python `seq[start:]` bounds for any `start`.
fn slice_from(len: usize, start: i64) -> std::ops::Range<usize> {
    let len_i = len as i64;
    let start = if start < 0 { (start + len_i).max(0) } else { start.min(len_i) } as usize;
    start..len
}

/// `_NUMERIC_CELL_RE.fullmatch(cell)` with `\(?-?[\d,]+(?:\.\d+)?\)?%?`
/// (each optional part is a distinct character, so one left-to-right pass decides).
fn is_numeric_cell(cell: &str) -> bool {
    let mut chars = cell.chars().peekable();
    if chars.peek() == Some(&'(') {
        chars.next();
    }
    if chars.peek() == Some(&'-') {
        chars.next();
    }
    let mut body = 0;
    while chars.peek().is_some_and(|&ch| ch == ',' || is_digit(ch)) {
        chars.next();
        body += 1;
    }
    if body == 0 {
        return false;
    }
    if chars.peek() == Some(&'.') {
        let mut lookahead = chars.clone();
        lookahead.next();
        if lookahead.peek().is_some_and(|&ch| is_digit(ch)) {
            chars = lookahead;
            while chars.peek().is_some_and(|&ch| is_digit(ch)) {
                chars.next();
            }
        }
    }
    if chars.peek() == Some(&')') {
        chars.next();
    }
    if chars.peek() == Some(&'%') {
        chars.next();
    }
    chars.next().is_none()
}

/// `_paragraph_blocks`: split on blank lines, keeping consecutive pipe-table
/// rows (and blank lines inside a table) together. Blocks are slices of `text`.
pub fn paragraph_blocks(text: &str) -> Vec<&str> {
    let mut blocks = Vec::new();
    let mut current: Option<(usize, usize)> = None;
    let mut in_table = false;
    for (start, line) in pystr::split_newline(text) {
        let line_is_table = line.contains(" | ");
        if strip(line).is_empty() && !in_table {
            if let Some((first, last)) = current.take() {
                blocks.push(&text[first..last]);
            }
            continue;
        }
        if line_is_table != in_table {
            if let Some((first, last)) = current.take() {
                blocks.push(&text[first..last]);
            }
        }
        in_table = line_is_table;
        let end = start + line.len();
        current = Some(current.map_or((start, end), |(first, _)| (first, end)));
    }
    if let Some((first, last)) = current {
        blocks.push(&text[first..last]);
    }
    blocks.retain(|block| !strip(block).is_empty());
    blocks
}

/// `_is_subsection_heading`: a short standalone line without terminal
/// punctuation, not only digits and symbols, with an uppercase character.
pub fn is_subsection_heading(block: &str) -> bool {
    let line = strip(block);
    if line.contains('\n') || line.contains(" | ") {
        return false;
    }
    let length = char_len(line);
    if !(3 < length && length < 90) {
        return false;
    }
    if line.ends_with(['.', ';', ',', ')']) || line.chars().all(|ch| is_digit(ch) || !is_word(ch)) {
        return false;
    }
    line.chars().any(pystr::char_is_upper)
}

const MAX_HEADER_ROW_TOKENS: usize = 60;

/// `_table_header_rows`: the byte length of `"\n".join(header_rows)`, which
/// is a prefix of `block` (the rows are its first lines).
fn table_header_len(encoding: &Cl100k, block: &str) -> Result<usize, Error> {
    let lines: Vec<&str> = block.split('\n').collect();
    let numeric = lines.iter().any(|line| line.split('|').any(|cell| {
        let cell = strip(cell);
        !cell.is_empty() && is_numeric_cell(cell)
    }));
    if !numeric {
        return Ok(0);
    }
    let mut length: Option<usize> = None;
    for line in lines.iter().take(3) {
        if !line.contains(" | ")
            || line.split('|').map(strip).any(|cell| !cell.is_empty() && is_numeric_cell(cell))
            || encoding.count(line)? > MAX_HEADER_ROW_TOKENS
        {
            break;
        }
        length = Some(length.map_or(line.len(), |length| length + 1 + line.len()));
    }
    Ok(length.unwrap_or(0))
}

/// A text with its cl100k tokens and the start of its last pre-tokenizer piece.
///
/// Only the last piece of a text can depend on what follows it (every other
/// piece is decided by at most one character past its own end, and a
/// whitespace run that reaches the end of the text is always the last piece;
/// see [`crate::bpe::next_piece`]). So `text + more` has the same pieces, and
/// the same tokens, up to `tail_byte`, and only the rest is re-encoded. The
/// chunker re-counts a growing chunk once per paragraph; this keeps that
/// exact while encoding each paragraph about twice instead of once per count.
struct Encoded {
    text: String,
    ids: Vec<u32>,
    /// Byte offset where the last piece starts.
    tail_byte: usize,
    /// Number of tokens before the last piece.
    tail_token: usize,
}

impl Encoded {
    /// `encode(text)`, raising `ValueError` on special-token text like tiktoken.
    fn new(encoding: &Cl100k, text: String) -> Result<Encoded, Error> {
        check_special(&text)?;
        let mut encoded = Encoded { text, ids: Vec::new(), tail_byte: 0, tail_token: 0 };
        encoded.encode_from(encoding, 0);
        Ok(encoded)
    }

    /// Encode `text[from..]`, `from` being a piece boundary with `ids` holding the tokens before it.
    fn encode_from(&mut self, encoding: &Cl100k, from: usize) {
        let bytes = self.text.as_bytes();
        let mut at = from;
        while at < bytes.len() {
            let end = next_piece(&self.text, at);
            self.tail_byte = at;
            self.tail_token = self.ids.len();
            encoding.encode_piece(&bytes[at..end], &mut self.ids);
            at = end;
        }
    }

    /// `text + suffix`, encoded from this text's last piece on. The parts were
    /// each checked for special tokens, and joining them cannot form one
    /// (the separators are newlines), as in the Python original.
    fn extended(&self, encoding: &Cl100k, suffix: &str) -> Encoded {
        let mut text = String::with_capacity(self.text.len() + suffix.len());
        text.push_str(&self.text);
        text.push_str(suffix);
        let mut ids = Vec::with_capacity(self.ids.len() + suffix.len() / 3 + 1);
        ids.extend_from_slice(&self.ids[..self.tail_token]);
        let mut out = Encoded { text, ids, tail_byte: self.tail_byte, tail_token: self.tail_token };
        out.encode_from(encoding, self.tail_byte);
        out
    }

    fn tokens(&self) -> i64 {
        self.ids.len() as i64
    }

    /// The chunk this text becomes (`current.strip()`), with its token count
    /// when stripping leaves the text unchanged.
    fn into_chunk(self, heading: &str) -> Child {
        let stripped = strip(&self.text);
        let token_count = (stripped.len() == self.text.len()).then_some(self.ids.len());
        Child { content: stripped.to_string(), subsection: heading.to_string(), token_count }
    }
}

/// One chunk of a section before headers and windows (`token_count` when already known).
struct Child {
    content: String,
    subsection: String,
    token_count: Option<usize>,
}

/// `SectionAwareSplitter.split_text_with_headings`: chunks of at most
/// `child_tokens` tokens paired with the subsection heading in force where
/// each starts.
pub fn split_text_with_headings(text: &str, config: &SplitterConfig) -> Result<Vec<(String, String)>, Error> {
    Ok(split_children(text, config)?.into_iter().map(|child| (child.content, child.subsection)).collect())
}

fn split_children(text: &str, config: &SplitterConfig) -> Result<Vec<Child>, Error> {
    let encoding = cl100k();
    let child = config.child_tokens;
    let overlap = config.overlap_tokens;
    let mut chunks: Vec<Child> = Vec::new();
    // `current` in the original; None is "".
    let mut current: Option<Encoded> = None;
    let mut current_heading = String::new();
    let mut heading = String::new();

    // `overlap_seed(previous_chunk, room)`: the decoded token tail of the previous chunk.
    let overlap_seed = |previous: &Encoded, room: i64| -> Result<String, Error> {
        if room <= 0 || overlap == 0 {
            return Ok(String::new());
        }
        let tail = slice_from(previous.ids.len(), -overlap.min(room));
        encoding.decode(&previous.ids[tail])
    };

    for block in paragraph_blocks(text) {
        if is_subsection_heading(block) {
            heading = strip(block).to_string();
        }
        let block_encoded = Encoded::new(encoding, block.to_string())?;
        let block_tokens = block_encoded.tokens();
        if block_tokens > child {
            // A huge paragraph or table: hard split by tokens, no overlap seed.
            if let Some(previous) = current.take() {
                if !strip(&previous.text).is_empty() {
                    chunks.push(previous.into_chunk(&current_heading));
                }
            }
            let mut header_len = if block.contains(" | ") { table_header_len(encoding, block)? } else { 0 };
            let mut header_tokens = if header_len > 0 { encoding.count(&block[..header_len])? as i64 + 1 } else { 0 };
            if header_tokens > floor_div(child, 3) {
                header_len = 0;
                header_tokens = 0;
            }
            let header_text = &block[..header_len];
            let ids = if header_len > 0 {
                encoding.encode(block[header_len..].trim_start_matches('\n'))?
            } else {
                block_encoded.ids
            };
            let width = child - header_tokens;
            let step = (width - overlap).max(floor_div(width, 2)).max(1) as usize;
            let mut start = 0;
            while start < ids.len() {
                let mut fragment = encoding.decode(&ids[slice_to(ids.len(), start, start as i64 + width)])?;
                if header_len > 0 {
                    fragment = format!("{header_text}\n{fragment}");
                }
                chunks.push(Child { content: fragment, subsection: heading.clone(), token_count: None });
                start += step;
            }
            continue;
        }

        current = Some(match current.take() {
            None => {
                current_heading = heading.clone();
                block_encoded
            }
            Some(previous) => {
                let candidate = previous.extended(encoding, &format!("\n\n{block}"));
                if candidate.tokens() <= child {
                    candidate
                } else {
                    let seed = overlap_seed(&previous, child - block_tokens - 2)?;
                    chunks.push(previous.into_chunk(&current_heading));
                    let next = if seed.is_empty() {
                        block_encoded
                    } else {
                        let seeded = Encoded::new(encoding, format!("{seed}\n\n{block}"))?;
                        // Re-tokenization drift.
                        if seeded.tokens() > child { block_encoded } else { seeded }
                    };
                    current_heading = heading.clone();
                    next
                }
            }
        });
    }
    if let Some(previous) = current {
        if !strip(&previous.text).is_empty() {
            chunks.push(previous.into_chunk(&current_heading));
        }
    }
    chunks.retain(|chunk| !strip(&chunk.content).is_empty());
    Ok(chunks)
}

/// `SectionAwareSplitter.split_filing`: sections in, chunk rows out, with
/// headers and parent windows that never cross a section.
pub fn split_filing(
    sections: &[SectionText<'_>],
    filing: &FilingContext<'_>,
    config: &SplitterConfig,
) -> Result<Vec<Chunk>, Error> {
    let encoding = cl100k();
    let mut chunks: Vec<Chunk> = Vec::new();
    for section in sections {
        let section_title = strip_chars(&format!("{}: {}", section.label, section.title), ": ").to_string();
        let children = split_children(section.text, config)?;
        let first = chunks.len();
        let mut token_counts = Vec::with_capacity(children.len());
        for child in &children {
            token_counts.push(match child.token_count {
                Some(count) => count,
                None => encoding.count(&child.content)?,
            });
        }
        for (index, (child, &token_count)) in children.into_iter().zip(&token_counts).enumerate() {
            let shown = (child.subsection != section.title).then_some(child.subsection.as_str());
            let header = make_header(
                filing.company,
                filing.form,
                filing.report_date,
                filing.filing_date,
                &section_title,
                filing.fiscal_label,
                shown,
            );
            chunks.push(Chunk {
                ordinal: first + index,
                section_label: section.label.to_string(),
                section_title: section.title.to_string(),
                subsection: child.subsection,
                parent_start: 0,
                parent_end: 0,
                token_count,
                header,
                content: child.content,
            });
        }
        assign_parent_windows(&mut chunks[first..], &token_counts, first, config.parent_tokens);
    }
    Ok(chunks)
}

/// `_assign_parent_windows`: consecutive children grouped into windows of at
/// most `parent_tokens` tokens; an oversized child is its own window.
fn assign_parent_windows(chunks: &mut [Chunk], token_counts: &[usize], first_ordinal: usize, parent_tokens: i64) {
    let mut i = 0;
    while i < chunks.len() {
        let (mut j, mut total) = (i, 0i64);
        while j < chunks.len() && total + token_counts[j] as i64 <= parent_tokens {
            total += token_counts[j] as i64;
            j += 1;
        }
        let j = j.max(i + 1);
        for chunk in &mut chunks[i..j] {
            chunk.parent_start = first_ordinal + i;
            chunk.parent_end = first_ordinal + j - 1;
        }
        i = j;
    }
}

// ------------------------------------------------------------------ goldens --

/// `dumps(chunks)` (the list of chunk dicts).
pub fn chunks_json(chunks: &[Chunk]) -> String {
    let mut out = String::with_capacity(chunks.iter().map(|chunk| chunk.content.len() + chunk.header.len() + 160).sum());
    out.push('[');
    for (index, chunk) in chunks.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        chunk.write_json(&mut out);
    }
    out.push(']');
    out
}

/// The golden `sha256` of a chunk list (`digest(chunks)`).
pub fn chunks_digest(chunks: &[Chunk]) -> String {
    canon::sha256_hex(chunks_json(chunks).as_bytes())
}

/// The tier M `chunking` result: `{"count", "sha256", "tokens"}` or `{"error"}`.
pub fn golden_tier_m_result(result: &Result<Vec<Chunk>, Error>) -> String {
    match result {
        Ok(chunks) => format!(
            "{{\"count\":{},\"sha256\":\"{}\",\"tokens\":{}}}",
            chunks.len(),
            chunks_digest(chunks),
            chunks.iter().map(|chunk| chunk.token_count).sum::<usize>()
        ),
        Err(error) => {
            let mut out = String::from("{\"error\":");
            canon::write_str(&mut out, error.class());
            out.push('}');
            out
        }
    }
}

/// The tier S `chunking` result: count, digest, and per chunk its fields with
/// `chars` and `sha256` of the content (and the content when `full`).
pub fn golden_tier_s_result(chunks: &[Chunk], full: bool) -> String {
    let mut out = format!("{{\"count\":{},\"sha256\":\"{}\",\"chunks\":[", chunks.len(), chunks_digest(chunks));
    for (index, chunk) in chunks.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        chunk.write_fields(&mut out);
        out.push_str(&format!(
            ",\"chars\":{},\"sha256\":\"{}\"",
            char_len(&chunk.content),
            canon::sha256_hex(chunk.content.as_bytes())
        ));
        if full {
            out.push_str(",\"content\":");
            canon::write_str(&mut out, &chunk.content);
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
    fn numeric_cells() {
        for cell in ["1,234", "(1,234)", "-5", "12.5%", "(3.25)%", "١٢٣"] {
            assert!(is_numeric_cell(cell), "{cell}");
        }
        for cell in ["", "1.", "$5", "12%%", "a1", ".5", "1.2.3"] {
            assert!(!is_numeric_cell(cell), "{cell}");
        }
    }

    #[test]
    fn subsection_headings() {
        assert!(is_subsection_heading("Services"));
        assert!(is_subsection_heading("  iPhone Revenue\n"));
        assert!(!is_subsection_heading("services"));
        assert!(!is_subsection_heading("Net sales."));
        assert!(!is_subsection_heading("2025 (1)"));
        assert!(!is_subsection_heading("12-34 %"));
        assert!(!is_subsection_heading("Revenue | 2025"));
    }

    #[test]
    fn blocks_keep_tables_together() {
        let text = "Intro line\n\nA | 1\n\nB | 2\nOutro\n\n\nEnd";
        assert_eq!(paragraph_blocks(text), ["Intro line", "A | 1", "B | 2", "Outro", "End"]);
    }

    #[test]
    fn headers() {
        assert_eq!(
            make_header("Apple Inc.", "10-Q", Some("2026-06-27"), "2026-07-30", "PI-2: MD&A", Some("Q3 FY2026"), Some("Services")),
            "Apple Inc. | 10-Q (period ended 2026-06-27, Q3 FY2026) | PI-2: MD&A | Services"
        );
        assert_eq!(make_header("X", "8-K", None, "2026-01-02", "PR-0: Press release", None, Some("")), "X | 8-K (filed 2026-01-02) | PR-0: Press release");
    }

    #[test]
    fn python_slices() {
        assert_eq!(slice_from(10, -3), 7..10);
        assert_eq!(slice_from(2, -3), 0..2);
        assert_eq!(slice_to(10, 4, 8), 4..8);
        assert_eq!(slice_to(10, 4, 20), 4..10);
        assert_eq!(floor_div(-7, 2), -4);
        assert_eq!(floor_div(7, 2), 3);
    }
}
