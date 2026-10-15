//! `cl100k_base` byte-pair encoding, token for token equal to tiktoken 0.14.0
//! (`tiktoken.get_encoding("cl100k_base")`).
//!
//! - Ranks: tiktoken's own `cl100k_base.tiktoken` (MIT, OpenAI), vendored as
//!   `data/cl100k_base.bpe.gz` by tools/gen_bpe.py: one length byte then the
//!   token bytes, in rank order. A unit test rebuilds the original file from
//!   it and checks the sha256 tiktoken pins. No network, no file I/O at run time.
//! - Pre-tokenizer: a hand-written scanner for tiktoken's cl100k pattern (see
//!   [`next_piece`]), with `\p{L}`, `\p{N}` and `\s` tables equal to the
//!   regex-syntax 0.8.11 tables compiled into tiktoken 0.14.0 (Unicode 16.0.0).
//! - Merge: tiktoken's `byte_pair_encode` (lowest rank first, leftmost on ties).
//! - [`Cl100k::encode`] is tiktoken's `encode` with its defaults: text that
//!   contains a special token raises `ValueError`. [`Cl100k::decode`] is
//!   `decode` with `errors="replace"` (maximal ill-formed subparts become
//!   U+FFFD, which is also what `String::from_utf8_lossy` does).
//!
//! No regex engine and no extra crates beyond an inflater: the wasm build
//! carries the 456 KB compressed ranks and a few KB of tables.

#[path = "bpe_tables.rs"]
mod tables;

use std::collections::HashMap;
use std::sync::OnceLock;

use crate::error::Error;
use crate::pyjson::FxBuildHasher;

/// Provenance of the vendored ranks: the sha256 tiktoken pins for
/// `cl100k_base.tiktoken`, and the sha256 of the packed form it was converted to.
pub use tables::{PACKED_SHA256, TIKTOKEN_FILE_SHA256};

static PACKED_GZ: &[u8] = include_bytes!("../data/cl100k_base.bpe.gz");

/// cl100k_base special tokens and their ids (tiktoken_ext/openai_public.py).
pub const SPECIAL_TOKENS: [(&str, u32); 5] = [
    ("<|endoftext|>", 100257),
    ("<|fim_prefix|>", 100258),
    ("<|fim_middle|>", 100259),
    ("<|fim_suffix|>", 100260),
    ("<|endofprompt|>", 100276),
];

const NO_RANK: u32 = u32::MAX;

/// The loaded encoding (see [`cl100k`]).
pub struct Cl100k {
    /// Token bytes by rank.
    tokens: Vec<&'static [u8]>,
    ranks: HashMap<&'static [u8], u32, FxBuildHasher>,
}

/// The process-wide `cl100k_base` encoding, loaded on first use (about 10 ms).
pub fn cl100k() -> &'static Cl100k {
    static ENCODING: OnceLock<Cl100k> = OnceLock::new();
    ENCODING.get_or_init(Cl100k::load)
}

/// Inflate the vendored gzip member (RFC 1952 header, raw deflate body).
fn gunzip(data: &[u8]) -> Vec<u8> {
    assert!(data.len() > 18 && data[0] == 0x1f && data[1] == 0x8b && data[2] == 8, "vendored ranks are not gzip");
    let flags = data[3];
    let mut at = 10;
    if flags & 0x04 != 0 {
        at += 2 + usize::from(u16::from_le_bytes([data[at], data[at + 1]]));
    }
    for bit in [0x08, 0x10] {
        if flags & bit != 0 {
            at += data[at..].iter().position(|&byte| byte == 0).expect("terminated field") + 1;
        }
    }
    if flags & 0x02 != 0 {
        at += 2;
    }
    miniz_oxide::inflate::decompress_to_vec(&data[at..data.len() - 8]).expect("vendored ranks inflate")
}

impl Cl100k {
    fn load() -> Cl100k {
        let packed: &'static [u8] = Box::leak(gunzip(PACKED_GZ).into_boxed_slice());
        assert_eq!(packed.len(), tables::PACKED_LEN, "vendored ranks length");
        let mut tokens = Vec::with_capacity(tables::TOKENS);
        let mut at = 0;
        while at < packed.len() {
            let length = usize::from(packed[at]);
            tokens.push(&packed[at + 1..at + 1 + length]);
            at += 1 + length;
        }
        assert_eq!(tokens.len(), tables::TOKENS, "vendored ranks count");
        let mut ranks = HashMap::with_capacity_and_hasher(tokens.len(), FxBuildHasher::default());
        for (rank, token) in tokens.iter().enumerate() {
            ranks.insert(*token, rank as u32);
        }
        Cl100k { tokens, ranks }
    }

    #[inline]
    fn rank(&self, bytes: &[u8]) -> u32 {
        self.ranks.get(bytes).copied().unwrap_or(NO_RANK)
    }

    /// tiktoken `encode_ordinary`: every piece of the pre-tokenizer, merged.
    pub fn encode_ordinary_into(&self, text: &str, out: &mut Vec<u32>) {
        let bytes = text.as_bytes();
        let mut at = 0;
        while at < bytes.len() {
            let end = next_piece(text, at);
            self.encode_piece(&bytes[at..end], out);
            at = end;
        }
    }

    /// The tokens of one pre-tokenizer piece ([`next_piece`]): its rank when
    /// the whole piece is a token, else the byte-pair merge.
    pub fn encode_piece(&self, piece: &[u8], out: &mut Vec<u32>) {
        match self.ranks.get(piece) {
            Some(&rank) => out.push(rank),
            None => self.byte_pair_encode(piece, out),
        }
    }

    /// tiktoken `encode(text)` with the default `disallowed_special="all"`.
    pub fn encode(&self, text: &str) -> Result<Vec<u32>, Error> {
        check_special(text)?;
        let mut out = Vec::with_capacity(text.len() / 4 + 1);
        self.encode_ordinary_into(text, &mut out);
        Ok(out)
    }

    /// `len(encode(text))` (`fa.chunking.count_tokens`).
    pub fn count(&self, text: &str) -> Result<usize, Error> {
        Ok(self.encode(text)?.len())
    }

    /// tiktoken `decode_bytes`.
    pub fn decode_bytes(&self, ids: &[u32]) -> Result<Vec<u8>, Error> {
        let mut out = Vec::with_capacity(ids.len() * 4);
        for &id in ids {
            match self.tokens.get(id as usize) {
                Some(token) => out.extend_from_slice(token),
                None => match SPECIAL_TOKENS.iter().find(|(_, special)| *special == id) {
                    Some((text, _)) => out.extend_from_slice(text.as_bytes()),
                    None => return Err(Error::py("KeyError", format!("{id}"))),
                },
            }
        }
        Ok(out)
    }

    /// tiktoken `decode(ids)` (`errors="replace"`).
    pub fn decode(&self, ids: &[u32]) -> Result<String, Error> {
        let bytes = self.decode_bytes(ids)?;
        Ok(match String::from_utf8(bytes) {
            Ok(text) => text,
            Err(error) => String::from_utf8_lossy(error.as_bytes()).into_owned(),
        })
    }

    /// tiktoken `byte_pair_encode` / `_byte_pair_merge`: repeatedly merge the
    /// adjacent pair with the lowest rank (the leftmost one on ties).
    fn byte_pair_encode(&self, piece: &[u8], out: &mut Vec<u32>) {
        if piece.len() == 1 {
            out.push(self.rank(piece));
        } else if piece.len() > LARGE_PIECE {
            self.byte_pair_merge_heap(piece, out);
        } else {
            self.byte_pair_merge_linear(piece, out);
        }
    }

    /// tiktoken's `_byte_pair_merge` as written (a vector of parts, a linear
    /// scan for the minimum).
    fn byte_pair_merge_linear(&self, piece: &[u8], out: &mut Vec<u32>) {
        // (start, rank of the pair starting here)
        let mut parts: Vec<(usize, u32)> = Vec::with_capacity(piece.len() + 1);
        let mut min_rank = (NO_RANK, usize::MAX);
        for i in 0..piece.len() - 1 {
            let rank = self.rank(&piece[i..i + 2]);
            if rank < min_rank.0 {
                min_rank = (rank, i);
            }
            parts.push((i, rank));
        }
        parts.push((piece.len() - 1, NO_RANK));
        parts.push((piece.len(), NO_RANK));
        let get_rank = |parts: &[(usize, u32)], i: usize| {
            if i + 3 < parts.len() {
                self.rank(&piece[parts[i].0..parts[i + 3].0])
            } else {
                NO_RANK
            }
        };
        while min_rank.0 != NO_RANK {
            let i = min_rank.1;
            if i > 0 {
                parts[i - 1].1 = get_rank(&parts, i - 1);
            }
            parts[i].1 = get_rank(&parts, i);
            parts.remove(i + 1);
            min_rank = (NO_RANK, usize::MAX);
            for (i, &(_, rank)) in parts[..parts.len() - 1].iter().enumerate() {
                if rank < min_rank.0 {
                    min_rank = (rank, i);
                }
            }
        }
        for window in parts.windows(2) {
            out.push(self.rank(&piece[window[0].0..window[1].0]));
        }
    }

    /// The same merge order for long pieces in O(n log n): a heap keyed by
    /// (rank, start) pops exactly the pair the linear scan would pick (lowest
    /// rank, then leftmost), and stale entries are skipped.
    fn byte_pair_merge_heap(&self, piece: &[u8], out: &mut Vec<u32>) {
        use std::cmp::Reverse;
        use std::collections::BinaryHeap;
        let n = piece.len();
        // Linked list of part starts: next[i] / prev[i] over byte offsets, n = end.
        let mut next: Vec<usize> = (1..=n).collect();
        let mut prev: Vec<usize> = (0..n).map(|i| i.wrapping_sub(1)).collect();
        let mut alive = vec![true; n];
        // Current rank of the pair starting at i (NO_RANK if none).
        let mut pair_rank = vec![NO_RANK; n];
        let mut heap = BinaryHeap::with_capacity(n);
        for i in 0..n - 1 {
            let rank = self.rank(&piece[i..i + 2]);
            pair_rank[i] = rank;
            if rank != NO_RANK {
                heap.push(Reverse((rank, i)));
            }
        }
        let pair_end = |next: &[usize], i: usize| -> Option<usize> {
            let second = next[i];
            if second >= n {
                return None;
            }
            Some(next[second])
        };
        while let Some(Reverse((rank, i))) = heap.pop() {
            if !alive[i] || pair_rank[i] != rank {
                continue;
            }
            // Merge part i with its successor.
            let second = next[i];
            alive[second] = false;
            next[i] = next[second];
            if next[i] < n {
                prev[next[i]] = i;
            }
            // Re-rank the pair starting at i and the pair ending at i.
            pair_rank[i] = match pair_end(&next, i) {
                Some(end) => self.rank(&piece[i..end]),
                None => NO_RANK,
            };
            if pair_rank[i] != NO_RANK {
                heap.push(Reverse((pair_rank[i], i)));
            }
            let before = prev[i];
            if before != usize::MAX {
                pair_rank[before] = match pair_end(&next, before) {
                    Some(end) => self.rank(&piece[before..end]),
                    None => NO_RANK,
                };
                if pair_rank[before] != NO_RANK {
                    heap.push(Reverse((pair_rank[before], before)));
                }
            }
        }
        let mut start = 0;
        while start < n {
            let end = next[start];
            out.push(self.rank(&piece[start..end]));
            start = end;
        }
    }
}

/// Pieces longer than this many bytes use the heap merge (identical output).
const LARGE_PIECE: usize = 256;

/// tiktoken's disallowed-special check: `ValueError` if `text` contains a special token.
pub fn check_special(text: &str) -> Result<(), Error> {
    if !text.contains("<|") {
        return Ok(());
    }
    // The leftmost occurrence is the one tiktoken reports.
    let found = SPECIAL_TOKENS.iter().filter_map(|(token, _)| text.find(token).map(|at| (at, *token))).min();
    match found {
        Some((_, token)) => Err(Error::py(
            "ValueError",
            format!("Encountered text corresponding to disallowed special token '{token}'."),
        )),
        None => Ok(()),
    }
}

// ------------------------------------------------------------ pre-tokenizer --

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

/// `\p{L}`
#[inline]
fn is_letter(ch: char) -> bool {
    if ch.is_ascii() {
        ch.is_ascii_alphabetic()
    } else {
        in_table(tables::LETTER, ch)
    }
}

/// `\p{N}`
#[inline]
fn is_number(ch: char) -> bool {
    if ch.is_ascii() {
        ch.is_ascii_digit()
    } else {
        in_table(tables::NUMBER, ch)
    }
}

/// `\s` (regex crate: `\p{White_Space}`; unlike Python, not `\x1c`-`\x1f`).
#[inline]
fn is_white(ch: char) -> bool {
    if ch.is_ascii() {
        matches!(ch, '\t'..='\r' | ' ')
    } else {
        in_table(tables::WHITE_SPACE, ch)
    }
}

/// `[^\s\p{L}\p{N}]`
#[inline]
fn is_other(ch: char) -> bool {
    !is_white(ch) && !is_letter(ch) && !is_number(ch)
}

#[inline]
fn char_at(text: &str, at: usize) -> Option<char> {
    text.get(at..).and_then(|rest| rest.chars().next())
}

fn run_end(text: &str, mut at: usize, pred: impl Fn(char) -> bool) -> usize {
    while let Some(ch) = char_at(text, at) {
        if !pred(ch) {
            break;
        }
        at += ch.len_utf8();
    }
    at
}

/// End (byte offset) of the piece of tiktoken's cl100k pattern that starts at `at`:
///
/// ```text
/// '(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+| ?[^\s\p{L}\p{N}]++[\r\n]*+|\s++$|\s*[\r\n]|\s+(?!\S)|\s
/// ```
///
/// Every character starts a match (it is a letter, number, space or other),
/// so pieces tile the text and `find_iter` is a left-to-right scan. The
/// alternatives are tried in order:
/// 1. `'` then `s d m t` (with `S D M T` and `ſ`, regex-syntax's simple case
///    folding) or `ll ve re` in either case;
/// 2. a letter run, optionally after one character that is not `\r`, `\n`,
///    a letter or a number;
/// 3. one to three numbers;
/// 4. an optional space, a run of "other" characters, then any `\r`/`\n`;
/// 5. whitespace to the end of the text;
/// 6. whitespace up to and including its last `\r` or `\n`;
/// 7. whitespace except its last character (when that run has two or more);
/// 8. one whitespace character.
pub fn next_piece(text: &str, at: usize) -> usize {
    let bytes = text.as_bytes();
    let ch = char_at(text, at).expect("piece start on a char boundary");
    let after = at + ch.len_utf8();
    let next = char_at(text, after);
    if ch == '\'' {
        if let Some(second) = next {
            if matches!(second, 's' | 'S' | '\u{017F}' | 'd' | 'D' | 'm' | 'M' | 't' | 'T') {
                return after + second.len_utf8();
            }
            let third_at = after + second.len_utf8();
            if let Some(third) = char_at(text, third_at) {
                let pair = (second.to_ascii_lowercase(), third.to_ascii_lowercase());
                if second.is_ascii() && third.is_ascii() && matches!(pair, ('l', 'l') | ('v', 'e') | ('r', 'e')) {
                    return third_at + 1;
                }
            }
        }
    }
    if is_letter(ch) {
        return run_end(text, after, is_letter);
    }
    let number = is_number(ch);
    if ch != '\r' && ch != '\n' && !number {
        if let Some(second) = next.filter(|&second| is_letter(second)) {
            return run_end(text, after + second.len_utf8(), is_letter);
        }
    }
    if number {
        let mut end = after;
        for _ in 0..2 {
            match char_at(text, end) {
                Some(more) if is_number(more) => end += more.len_utf8(),
                _ => break,
            }
        }
        return end;
    }
    let other_run = |from: usize| {
        let end = run_end(text, from, is_other);
        end + bytes[end..].iter().take_while(|&&byte| byte == b'\r' || byte == b'\n').count()
    };
    if ch == ' ' {
        if let Some(second) = next.filter(|&second| is_other(second)) {
            return other_run(after + second.len_utf8());
        }
    } else if !is_white(ch) {
        return other_run(after);
    }
    // Whitespace.
    let end = run_end(text, after, is_white);
    if end == bytes.len() {
        return end;
    }
    if let Some(last) = bytes[at..end].iter().rposition(|&byte| byte == b'\r' || byte == b'\n') {
        return at + last + 1;
    }
    if end > after {
        // Two or more: all but the last whitespace character.
        let mut last = end - 1;
        while !text.is_char_boundary(last) {
            last -= 1;
        }
        return last;
    }
    after
}

#[cfg(test)]
mod tests {
    use super::*;
    use sha2::{Digest, Sha256};

    fn pieces(text: &str) -> Vec<&str> {
        let mut out = Vec::new();
        let mut at = 0;
        while at < text.len() {
            let end = next_piece(text, at);
            out.push(&text[at..end]);
            at = end;
        }
        out
    }

    #[test]
    fn vendored_ranks_rebuild_tiktokens_file() {
        const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        let packed = gunzip(PACKED_GZ);
        assert_eq!(crate::canon::sha256_hex(&packed), tables::PACKED_SHA256);
        let encoding = cl100k();
        let mut hasher = Sha256::new();
        let mut line = Vec::new();
        for (rank, token) in encoding.tokens.iter().enumerate() {
            line.clear();
            for chunk in token.chunks(3) {
                let word = chunk.iter().enumerate().fold(0u32, |word, (i, &byte)| word | u32::from(byte) << (16 - 8 * i));
                for i in 0..4 {
                    line.push(if i <= chunk.len() { ALPHABET[(word >> (18 - 6 * i) & 63) as usize] } else { b'=' });
                }
            }
            line.extend_from_slice(format!(" {rank}\n").as_bytes());
            hasher.update(&line);
        }
        assert_eq!(crate::canon::hex(&hasher.finalize()), tables::TIKTOKEN_FILE_SHA256);
    }

    #[test]
    fn pre_tokenizer_pieces() {
        assert_eq!(pieces("Hello world's 12345 tokens!!\n\n  end  "), [
            "Hello", " world", "'s", " ", "123", "45", " tokens", "!!\n\n", " ", " end", "  "
        ]);
        assert_eq!(pieces("a\r\n\r\n b"), ["a", "\r\n\r\n", " b"]);
        assert_eq!(pieces("x   \ty"), ["x", "   ", "\ty"]);
        assert_eq!(pieces("'LL 'sound"), ["'LL", " '", "sound"]);
    }

    #[test]
    fn known_tokens() {
        let encoding = cl100k();
        // tiktoken 0.14.0: enc.encode("hello world") == [15339, 1917]
        assert_eq!(encoding.encode("hello world").unwrap(), [15339, 1917]);
        assert!(encoding.encode("a <|endoftext|> b").is_err());
        let ids = encoding.encode("🧾").unwrap();
        assert!(ids.len() > 1);
        assert_eq!(encoding.decode(&ids[..1]).unwrap(), "\u{FFFD}");
    }

    #[test]
    fn heap_merge_equals_linear_merge() {
        let encoding = cl100k();
        // Deterministic pseudo-random pieces over a small alphabet (many repeated pairs).
        let mut state = 0x2545_f491_4f6c_dd1du64;
        for length in (2..400).step_by(7) {
            for alphabet in [&b"ab"[..], b"the quick", b"\x00\xff\xe2\x80", b"0123456789,."] {
                let piece: Vec<u8> = (0..length)
                    .map(|_| {
                        state ^= state << 13;
                        state ^= state >> 7;
                        state ^= state << 17;
                        alphabet[(state % alphabet.len() as u64) as usize]
                    })
                    .collect();
                let (mut linear, mut heap) = (Vec::new(), Vec::new());
                encoding.byte_pair_merge_linear(&piece, &mut linear);
                encoding.byte_pair_merge_heap(&piece, &mut heap);
                assert_eq!(linear, heap, "{piece:?}");
            }
        }
    }
}
