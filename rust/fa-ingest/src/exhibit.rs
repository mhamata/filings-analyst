//! `EdgarClient.find_press_release` over one 8-K `index.json`.
//!
//! The six regular expressions are matched by hand with CPython `re`
//! semantics for str patterns: `\b`, `\s`, `\d` use the interpreter's own
//! character classes (pychar), IGNORECASE lets `i` match `İ`/`ı`, `s` match
//! `ſ` and `k` match the Kelvin sign, and `$` also matches before a final
//! newline. Ranks: 0 metadata `EX-99.1`, 1 metadata `EX-99`, 2 metadata
//! "earnings/press release", 3 name `ex99-1`, 4 name `ex99`, 5 name
//! `qNfyNNpr`; ties go to the smaller name.

use crate::error::{attribute_error, not_iterable, Error};
use crate::pychar::{is_digit, is_space, is_word, letter_ignorecase};
use crate::pyjson::{self, Value};

const METADATA_KEYS: [&str; 7] =
    ["document_type", "documentType", "exhibit_type", "exhibitType", "description", "title", "type"];

/// The chosen exhibit file name, or None (`find_press_release`).
pub fn pick_press_release(index_json: &[u8]) -> Result<Option<String>, Error> {
    let document = pyjson::parse(index_json)?;
    let directory = subscript(&document, "directory")?;
    let items = subscript(directory, "item")?;
    let items: &[Value<'_>] = match items {
        Value::Array(items) => items,
        Value::Object(object) if object.entries.is_empty() => &[],
        Value::Str(raw) if raw.is_empty() => &[],
        Value::Object(_) | Value::Str(_) => return Err(attribute_error("str", "get")),
        other => return Err(not_iterable(other.type_name())),
    };
    let mut best: Option<(u8, String)> = None;
    for item in items {
        let Value::Object(item) = item else {
            return Err(attribute_error(item.type_name(), "get"));
        };
        let text_of = |key: &str| -> Result<String, Error> {
            match item.get(key) {
                Some(value) if value.truthy() => value.py_str(),
                _ => Ok(String::new()),
            }
        };
        let name = text_of("name")?;
        let mut metadata = String::new();
        for (index, key) in METADATA_KEYS.iter().enumerate() {
            if index > 0 {
                metadata.push(' ');
            }
            metadata.push_str(&text_of(key)?);
        }
        let is_html = ascii_lower_ends_with(&name, ".htm")
            || ascii_lower_ends_with(&name, ".html")
            || text_of("type")?.eq_ignore_ascii_case("text/html");
        if name.is_empty() || !is_html {
            continue;
        }
        let Some(rank) = rank(&name, &metadata) else {
            continue;
        };
        let better = match &best {
            None => true,
            Some((best_rank, best_name)) => (rank, name.as_str()) < (*best_rank, best_name.as_str()),
        };
        if better {
            best = Some((rank, name));
        }
    }
    Ok(best.map(|(_, name)| name))
}

/// `value[key]` with Python's error classes.
fn subscript<'v, 'a>(value: &'v Value<'a>, key: &str) -> Result<&'v Value<'a>, Error> {
    match value {
        Value::Object(object) => object.get(key).ok_or_else(|| crate::error::key_error(key)),
        Value::Array(_) | Value::Str(_) => {
            Err(Error::py("TypeError", format!("{} indices must be integers or slices, not str", value.type_name())))
        }
        other => Err(Error::py("TypeError", format!("'{}' object is not subscriptable", other.type_name()))),
    }
}

/// `text.lower().endswith(suffix)` for an ASCII suffix. Exact because no
/// non-ASCII character lowercases to text containing `.`, `h`, `t`, `m` or `l`
/// (asserted by tools/gen_pychar.py).
fn ascii_lower_ends_with(text: &str, suffix: &str) -> bool {
    text.len() >= suffix.len()
        && text.is_char_boundary(text.len() - suffix.len())
        && text[text.len() - suffix.len()..].eq_ignore_ascii_case(suffix)
}

fn rank(name: &str, metadata: &str) -> Option<u8> {
    let metadata: Vec<char> = metadata.chars().collect();
    if search(&metadata, metadata_ex_99_1) {
        return Some(0);
    }
    if search(&metadata, metadata_ex_99) {
        return Some(1);
    }
    if search(&metadata, metadata_release) {
        return Some(2);
    }
    let name: Vec<char> = name.chars().collect();
    if search(&name, name_ex_99_1) {
        return Some(3);
    }
    if search(&name, name_ex_99) {
        return Some(4);
    }
    if search(&name, name_quarterly) {
        return Some(5);
    }
    None
}

/// `pattern.search(text) is not None`.
fn search(text: &[char], matches_at: fn(&[char], usize) -> bool) -> bool {
    (0..=text.len()).any(|start| matches_at(text, start))
}

/// `\b` at `pos`.
fn boundary(text: &[char], pos: usize) -> bool {
    let before = pos > 0 && is_word(text[pos - 1]);
    let after = pos < text.len() && is_word(text[pos]);
    before != after
}

/// Case-insensitive ASCII word at `pos`; the end position.
fn letters(text: &[char], pos: usize, word: &str) -> Option<usize> {
    let end = pos + word.len();
    if end > text.len() {
        return None;
    }
    word.bytes().zip(&text[pos..end]).all(|(letter, &ch)| letter_ignorecase(letter, ch)).then_some(end)
}

/// Exact characters at `pos`; the end position.
fn exact(text: &[char], pos: usize, chars: &str) -> Option<usize> {
    let mut at = pos;
    for expected in chars.chars() {
        if text.get(at) != Some(&expected) {
            return None;
        }
        at += 1;
    }
    Some(at)
}

/// Positions after an optional `[set]?` (greedy first; existence is all that matters).
fn optional(text: &[char], pos: usize, set: &str) -> impl Iterator<Item = usize> {
    let taken = text.get(pos).is_some_and(|ch| set.contains(*ch)).then_some(pos + 1);
    taken.into_iter().chain(std::iter::once(pos))
}

/// After `(?:EX|EXHIBIT)` at `pos` (both alternatives).
fn ex_prefix(text: &[char], pos: usize) -> impl Iterator<Item = usize> + '_ {
    ["ex", "exhibit"].into_iter().filter_map(move |word| letters(text, pos, word))
}

/// `(?=[-_.]|$)` without MULTILINE.
fn name_lookahead(text: &[char], pos: usize) -> bool {
    pos == text.len()
        || (pos + 1 == text.len() && text[pos] == '\n')
        || text.get(pos).is_some_and(|ch| "-_.".contains(*ch))
}

/// `\b(?:EX|EXHIBIT)[-_. ]?99\.1\b`, IGNORECASE.
fn metadata_ex_99_1(text: &[char], pos: usize) -> bool {
    boundary(text, pos)
        && ex_prefix(text, pos).any(|after| {
            optional(text, after, "-_. ")
                .any(|at| exact(text, at, "99.1").is_some_and(|end| boundary(text, end)))
        })
}

/// `\b(?:EX|EXHIBIT)[-_. ]?99(?:\b|\.)`, IGNORECASE.
fn metadata_ex_99(text: &[char], pos: usize) -> bool {
    boundary(text, pos)
        && ex_prefix(text, pos).any(|after| {
            optional(text, after, "-_. ").any(|at| {
                exact(text, at, "99").is_some_and(|end| boundary(text, end) || text.get(end) == Some(&'.'))
            })
        })
}

/// `\b(?:earnings|press)\s+release\b`, IGNORECASE.
fn metadata_release(text: &[char], pos: usize) -> bool {
    if !boundary(text, pos) {
        return false;
    }
    ["earnings", "press"].into_iter().filter_map(|word| letters(text, pos, word)).any(|after| {
        let mut at = after;
        while text.get(at).is_some_and(|ch| is_space(*ch)) {
            at += 1;
        }
        // `\s+` then `r`: no backtracking can help, since `r` is never whitespace.
        at > after && letters(text, at, "release").is_some_and(|end| boundary(text, end))
    })
}

/// `(?:ex|exhibit)[-_.]?99[-_.]?1(?=[-_.]|$)`, IGNORECASE.
fn name_ex_99_1(text: &[char], pos: usize) -> bool {
    ex_prefix(text, pos).any(|after| {
        optional(text, after, "-_.").any(|at| {
            exact(text, at, "99").is_some_and(|end| {
                optional(text, end, "-_.").any(|one| exact(text, one, "1").is_some_and(|last| name_lookahead(text, last)))
            })
        })
    })
}

/// `(?:ex|exhibit)[-_.]?99`, IGNORECASE.
fn name_ex_99(text: &[char], pos: usize) -> bool {
    ex_prefix(text, pos).any(|after| optional(text, after, "-_.").any(|at| exact(text, at, "99").is_some()))
}

/// `(?:^|[-_.])q[1-4]fy\d{2,4}pr(?=[-_.]|$)`, IGNORECASE.
fn name_quarterly(text: &[char], pos: usize) -> bool {
    let starts: Vec<usize> = if pos == 0 { vec![0] } else { Vec::new() }
        .into_iter()
        .chain(text.get(pos).is_some_and(|ch| "-_.".contains(*ch)).then_some(pos + 1))
        .collect();
    starts.into_iter().any(|start| {
        let Some(after_q) = letters(text, start, "q") else {
            return false;
        };
        if !text.get(after_q).is_some_and(|ch| ('1'..='4').contains(ch)) {
            return false;
        }
        let Some(after_fy) = letters(text, after_q + 1, "fy") else {
            return false;
        };
        (2..=4).any(|count| {
            let digits_end = after_fy + count;
            digits_end <= text.len()
                && text[after_fy..digits_end].iter().all(|ch| is_digit(*ch))
                && letters(text, digits_end, "pr").is_some_and(|end| name_lookahead(text, end))
        })
    })
}

#[cfg(test)]
mod tests {
    use super::pick_press_release;

    fn pick(items: &str) -> Option<String> {
        pick_press_release(format!("{{\"directory\":{{\"item\":{items}}}}}").as_bytes()).unwrap()
    }

    #[test]
    fn ranks_and_ties() {
        assert_eq!(pick(r#"[{"name":"zz.htm","type":"EX-99.1"},{"name":"ex99-1.htm"}]"#).as_deref(), Some("zz.htm"));
        assert_eq!(pick(r#"[{"name":"ex99-1b.htm"},{"name":"ex99-1.htm"},{"name":"ex99_1a.htm"}]"#).as_deref(), Some("ex99-1.htm"));
        assert_eq!(pick(r#"[{"name":"ex99-10.htm"},{"name":"ex99-1.htm"}]"#).as_deref(), Some("ex99-1.htm"));
        assert_eq!(pick(r#"[{"name":"q3fy26pr.htm"},{"name":"form8-k.htm"}]"#).as_deref(), Some("q3fy26pr.htm"));
        assert_eq!(pick(r#"[{"name":"ex991","type":"text/html"}]"#).as_deref(), Some("ex991"));
        assert_eq!(pick(r#"[{"name":"ex99-1.pdf"}]"#), None);
    }

    #[test]
    fn python_ignorecase_dotless_i() {
        assert_eq!(pick(r#"[{"name":"a.htm","description":"EXHıBIT 99.1"}]"#).as_deref(), Some("a.htm"));
    }
}
