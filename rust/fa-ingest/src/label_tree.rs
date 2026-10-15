//! The tree `BeautifulSoup(html, "html.parser")` builds, for the inline-XBRL
//! fiscal label (`fa.ingest.fiscal_label_for`).
//!
//! A port of CPython 3.14.6's `html.parser.HTMLParser.goahead` (the golden
//! interpreter) as BeautifulSoup drives it: `convert_charrefs=False`, the
//! whole document fed at once and then `close()`d (equivalent to one pass with
//! `end=True`), and bs4's handlers on top:
//!
//! - start tags: attributes into a dict (a repeated name keeps the last
//!   value), values unescaped as `_unescape_attrvalue` does; void elements
//!   (bs4's `empty_element_tags`) close at once and swallow one later end tag;
//!   `<x/>` closes `x`; `script`/`style`/`xmp`/`iframe`/`noembed`/`noframes`/
//!   `plaintext` switch to raw text, `textarea`/`title` to escapable raw text;
//! - end tags pop up to the most recent open element of that name, or nothing;
//! - `&#…;` and `&name;` become text through bs4's `handle_charref` (HTML5
//!   numeric rules with the Windows-1252 remap) and `handle_entityref` (the
//!   HTML5 table without semicolons, else the literal);
//! - comments, doctypes, declarations and processing instructions end the
//!   current string and are not text; `<![CDATA[…]]>` is text (`CData`);
//! - strings follow `endData` (ASCII-space runs collapse unless in
//!   `pre`/`textarea`) and the string containers (`template`, `rt`, `rp`,
//!   `script`, `style`) make strings `get_text()` skips.
//!
//! Only what the label reads is kept: every element's name, parent and
//! subtree, the attributes it consults (`name`, `id`, `contextref`, `format`,
//! `continuedat`, `xsi:nil`, `escape`, `scheme`, `xmlns:*`) and the text.
//! Python 3.12.10 (production) has an older `html.parser` (fewer raw-text
//! elements, other comment and attribute rules); it agrees on every cached
//! iXBRL document measured (docs/rust/S5.6-REPORT.md).

use html5ever::data::NAMED_ENTITIES;

#[derive(Debug)]
pub struct Element {
    pub name: Box<str>,
    pub parent: u32,
    pub end: u32,
    pub attrs: Vec<(Box<str>, Box<str>)>,
}

#[derive(Debug)]
pub enum Node {
    Element(Element),
    /// `text[start..start + len]`; `plain` is false inside a string container.
    Text { start: u32, len: u32, plain: bool },
}

/// The parsed document. Node 0 is the BeautifulSoup object (`[document]`).
#[derive(Debug)]
pub struct Tree {
    pub nodes: Vec<Node>,
    pub text: String,
}

impl Tree {
    pub fn element(&self, idx: usize) -> Option<&Element> {
        match &self.nodes[idx] {
            Node::Element(element) => Some(element),
            Node::Text { .. } => None,
        }
    }

    pub fn end(&self, idx: usize) -> usize {
        match &self.nodes[idx] {
            Node::Element(element) => element.end as usize,
            Node::Text { .. } => idx + 1,
        }
    }

    pub fn attr(&self, idx: usize, name: &str) -> Option<&str> {
        self.element(idx)?.attrs.iter().find(|(key, _)| &**key == name).map(|(_, value)| &**value)
    }

    /// `tag.parents`, nearest first, without the document.
    pub fn ancestors(&self, idx: usize) -> impl Iterator<Item = usize> + '_ {
        let mut at = idx;
        std::iter::from_fn(move || {
            let parent = self.element(at)?.parent as usize;
            if parent == 0 {
                return None;
            }
            at = parent;
            Some(parent)
        })
    }

    /// `tag.find_all(True)`: descendant elements in document order.
    pub fn descendants(&self, idx: usize) -> impl Iterator<Item = usize> + '_ {
        (idx + 1..self.end(idx)).filter(move |&at| self.element(at).is_some())
    }

    /// `tag.find_all(True, recursive=False)`.
    pub fn children(&self, idx: usize) -> Vec<usize> {
        let mut out = Vec::new();
        let mut at = idx + 1;
        while at < self.end(idx) {
            if self.element(at).is_some() {
                out.push(at);
            }
            at = self.end(at);
        }
        out
    }

    /// `tag.get_text(separator, strip=True)`.
    pub fn get_text_stripped(&self, idx: usize, separator: &str) -> String {
        let mut out = String::new();
        let mut first = true;
        for at in idx + 1..self.end(idx) {
            if let Node::Text { start, len, plain: true } = self.nodes[at] {
                let piece = crate::pychar::py_strip(&self.text[start as usize..(start + len) as usize]);
                if !piece.is_empty() {
                    if !first {
                        out.push_str(separator);
                    }
                    out.push_str(piece);
                    first = false;
                }
            }
        }
        out
    }
}

/// bs4's `HTMLTreeBuilder.DEFAULT_EMPTY_ELEMENT_TAGS`.
fn is_empty_element(name: &str) -> bool {
    matches!(
        name,
        "area" | "base" | "basefont" | "bgsound" | "br" | "col" | "command" | "embed" | "frame" | "hr" | "image"
            | "img" | "input" | "isindex" | "keygen" | "link" | "menuitem" | "meta" | "nextid" | "param" | "source"
            | "spacer" | "track" | "wbr"
    )
}

fn kept_attribute(name: &str) -> bool {
    matches!(name, "name" | "id" | "contextref" | "format" | "continuedat" | "xsi:nil" | "escape" | "scheme")
        || name.starts_with("xmlns:")
}

/// `[\t\n\r\f ]`
fn hws(byte: u8) -> bool {
    matches!(byte, b'\t' | b'\n' | b'\r' | 0x0c | b' ')
}

/// BeautifulSoup's tree builder state.
struct Builder {
    nodes: Vec<Node>,
    text: String,
    stack: Vec<usize>,
    pending: String,
    /// `current_data` is a list: `handle_data("")` still makes a string.
    has_pending: bool,
    preserve: u32,
    special: u32,
    already_closed: Vec<String>,
}

impl Builder {
    /// `BeautifulSoup.handle_data`.
    fn data(&mut self, text: &str) {
        self.pending.push_str(text);
        self.has_pending = true;
    }

    fn name_of(&self, idx: usize) -> &str {
        match &self.nodes[idx] {
            Node::Element(element) => &element.name,
            Node::Text { .. } => "",
        }
    }

    /// `endData(containerClass)`: `cdata` strings are text even inside containers.
    fn end_data(&mut self, kept: Option<bool>) {
        if !self.has_pending {
            return;
        }
        self.has_pending = false;
        let start = self.text.len();
        if self.preserve == 0 && self.pending.chars().all(|ch| matches!(ch, ' ' | '\n' | '\t' | '\x0c' | '\r')) {
            self.text.push(if self.pending.contains('\n') { '\n' } else { ' ' });
        } else {
            self.text.push_str(&self.pending);
        }
        self.pending.clear();
        let plain = match kept {
            None => self.special == 0,
            Some(cdata) => cdata,
        };
        if kept != Some(false) {
            self.nodes.push(Node::Text { start: start as u32, len: (self.text.len() - start) as u32, plain });
        } else {
            self.text.truncate(start);
        }
    }

    /// A string of a class `get_text()` never returns (comment, doctype, ...).
    fn non_text(&mut self, data: &str) {
        self.end_data(None);
        self.data(data);
        self.end_data(Some(false));
    }

    fn start(&mut self, name: String, attrs: Vec<(Box<str>, Box<str>)>) {
        self.end_data(None);
        let parent = *self.stack.last().expect("document") as u32;
        let idx = self.nodes.len();
        if matches!(name.as_str(), "pre" | "textarea") {
            self.preserve += 1;
        }
        if matches!(name.as_str(), "template" | "rt" | "rp" | "script" | "style") {
            self.special += 1;
        }
        self.nodes.push(Node::Element(Element { name: name.into_boxed_str(), parent, end: 0, attrs }));
        self.stack.push(idx);
    }

    fn pop(&mut self) {
        let idx = self.stack.pop().expect("open element");
        let total = self.nodes.len() as u32;
        let name = self.name_of(idx).to_string();
        if let Node::Element(element) = &mut self.nodes[idx] {
            element.end = total;
        }
        if matches!(name.as_str(), "pre" | "textarea") {
            self.preserve -= 1;
        }
        if matches!(name.as_str(), "template" | "rt" | "rp" | "script" | "style") {
            self.special -= 1;
        }
    }

    /// `BeautifulSoup.handle_endtag` (`_popToTag`).
    fn pop_to(&mut self, name: &str) {
        self.end_data(None);
        let Some(at) = self.stack.iter().skip(1).rposition(|&idx| self.name_of(idx) == name) else {
            return;
        };
        while self.stack.len() > at + 1 {
            self.pop();
        }
    }

    /// `BeautifulSoupHTMLParser.handle_starttag`.
    fn handle_starttag(&mut self, name: &str, attrs: Vec<(Box<str>, Box<str>)>, handle_empty: bool) {
        self.start(name.to_string(), attrs);
        if handle_empty && is_empty_element(name) {
            self.pop_to(name);
            self.already_closed.push(name.to_string());
        }
    }

    /// `BeautifulSoupHTMLParser.handle_endtag` (from an end tag in the markup).
    fn handle_endtag(&mut self, name: &str) {
        if let Some(at) = self.already_closed.iter().position(|closed| closed == name) {
            self.already_closed.remove(at);
        } else {
            self.pop_to(name);
        }
    }

    fn handle_charref(&mut self, name: &str) {
        let (character, extra) = dereference_numeric(name);
        self.data(&character);
        self.data(&extra);
    }

    fn handle_entityref(&mut self, name: &str) {
        match entity(name) {
            Some(text) => self.data(&text),
            None => self.data(&format!("&{name}")),
        }
    }

    /// `unknown_decl`: `CDATA[...]` is a `CData` string, anything else a `Declaration`.
    fn unknown_decl(&mut self, data: &str) {
        let upper_cdata = data.chars().take(6).flat_map(char::to_uppercase).collect::<String>() == "CDATA[";
        self.end_data(None);
        if upper_cdata {
            self.data(&data[data.char_indices().nth(6).map_or(data.len(), |(at, _)| at)..]);
            self.end_data(Some(true));
        } else {
            self.data(data);
            self.end_data(Some(false));
        }
    }
}

/// `EntitySubstitution.HTML_ENTITY_TO_CHARACTER.get(name)`: the HTML5 table
/// without the semicolon.
fn entity(name: &str) -> Option<String> {
    let key = format!("{name};");
    let &(first, second) = NAMED_ENTITIES.get(key.as_str())?;
    let mut out = String::new();
    out.extend(char::from_u32(first));
    if second != 0 {
        out.extend(char::from_u32(second));
    }
    Some(out)
}

/// Windows-1252 bytes 0x80–0x9F that bs4 and `html.unescape` remap.
fn windows_1252(code: u32) -> Option<char> {
    let mapped = match code {
        0x80 => 0x20AC, 0x82 => 0x201A, 0x83 => 0x0192, 0x84 => 0x201E, 0x85 => 0x2026, 0x86 => 0x2020,
        0x87 => 0x2021, 0x88 => 0x02C6, 0x89 => 0x2030, 0x8A => 0x0160, 0x8B => 0x2039, 0x8C => 0x0152,
        0x8E => 0x017D, 0x91 => 0x2018, 0x92 => 0x2019, 0x93 => 0x201C, 0x94 => 0x201D, 0x95 => 0x2022,
        0x96 => 0x2013, 0x97 => 0x2014, 0x98 => 0x02DC, 0x99 => 0x2122, 0x9A => 0x0161, 0x9B => 0x203A,
        0x9C => 0x0153, 0x9E => 0x017E, 0x9F => 0x0178,
        _ => return None,
    };
    char::from_u32(mapped)
}

/// `UnicodeDammit.numeric_character_reference`.
fn numeric_reference(code: u128) -> char {
    if code == 0 || code > 0x10FFFF || (0xD800..=0xDFFF).contains(&code) {
        return '\u{FFFD}';
    }
    let code = code as u32;
    if (0x80..=0x9F).contains(&code) {
        if let Some(ch) = windows_1252(code) {
            return ch;
        }
    }
    char::from_u32(code).unwrap_or('\u{FFFD}')
}

/// `BeautifulSoupHTMLParser._dereference_numeric_character_reference(name)`:
/// the character and any data that followed the reference.
fn dereference_numeric(name: &str) -> (String, String) {
    let (digits, radix, lowercase_only) = match name.strip_prefix(['x', 'X']) {
        Some(rest) => (rest, 16, true),
        None => (name, 10, false),
    };
    let value = |text: &str| -> Option<u128> {
        if text.is_empty() {
            return None;
        }
        let mut value: u128 = 0;
        for ch in text.chars() {
            value = value.saturating_mul(radix).saturating_add(u128::from(ch.to_digit(radix as u32)?)).min(u128::from(u64::MAX));
        }
        Some(value)
    };
    if let Some(code) = value(digits) {
        return (numeric_reference(code).to_string(), String::new());
    }
    // `^([0-9]+)(.*)` or `^([0-9a-f]+)(.*)`: `.` stops at a newline.
    let run = digits
        .char_indices()
        .find(|&(_, ch)| !(ch.is_ascii_digit() || (lowercase_only && matches!(ch, 'a'..='f'))))
        .map_or(digits.len(), |(at, _)| at);
    if run == 0 {
        return (String::new(), digits.to_string());
    }
    let rest = &digits[run..];
    let line = rest.find('\n').map_or(rest, |at| &rest[..at]);
    (numeric_reference(value(&digits[..run]).unwrap_or(0)).to_string(), line.to_string())
}

/// `html.unescape` of one attribute reference (`_replace_attr_charref`).
fn unescape_reference(reference: &str) -> String {
    // `&#...` or a known `&name[;]`; html.unescape's `_replace_charref`.
    let body = &reference[1..];
    if let Some(number) = body.strip_prefix('#') {
        let trimmed = number.trim_end_matches([';', '=']);
        let suffix = &number[trimmed.len()..];
        let (digits, radix) = match trimmed.strip_prefix(['x', 'X']) {
            Some(hex) => (hex, 16u32),
            None => (trimmed, 10u32),
        };
        let mut value: u128 = 0;
        for ch in digits.chars() {
            value = value.saturating_mul(u128::from(radix)).saturating_add(u128::from(ch.to_digit(radix).unwrap_or(0))).min(u128::from(u64::MAX));
        }
        // html.unescape keeps a trailing "=" (not part of the reference); ";" is consumed.
        let kept = suffix.trim_start_matches(';');
        let ch = match value {
            0x00 => Some('\u{FFFD}'),
            0x0D => Some('\r'),
            0x80..=0x9F => windows_1252(value as u32).or(char::from_u32(value as u32)),
            v if (0xD800..=0xDFFF).contains(&v) || v > 0x10FFFF => Some('\u{FFFD}'),
            v if invalid_codepoint(v as u32) => None,
            v => char::from_u32(v as u32),
        };
        return ch.map(String::from).unwrap_or_default() + kept;
    }
    let name = body.trim_end_matches('=');
    let suffix = &body[name.len()..];
    let lookup = |key: &str| NAMED_ENTITIES.get(key).map(|&(first, second)| {
        let mut out = String::new();
        out.extend(char::from_u32(first));
        if second != 0 {
            out.extend(char::from_u32(second));
        }
        out
    });
    if let Some(text) = lookup(name) {
        return text + suffix;
    }
    // Longest known prefix (no-semicolon legacy names), as html.unescape does.
    for cut in (2..name.len()).rev() {
        if name.is_char_boundary(cut) {
            if let Some(text) = lookup(&name[..cut]) {
                return text + &name[cut..] + suffix;
            }
        }
    }
    reference.to_string()
}

/// `html._invalid_codepoints`.
fn invalid_codepoint(code: u32) -> bool {
    matches!(code, 0x1..=0x8 | 0xB | 0xE..=0x1F | 0x7F..=0x9F | 0xFDD0..=0xFDEF) || (code & 0xFFFE) == 0xFFFE && code <= 0x10FFFF
}

/// `_unescape_attrvalue` (3.14): `attr_charref.sub(_replace_attr_charref, value)`
/// with `attr_charref = &(#[0-9]+|#[xX][0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*)[;=]?`.
fn unescape_attribute(value: &str) -> String {
    if !value.contains('&') {
        return value.to_string();
    }
    let bytes = value.as_bytes();
    let mut out = String::new();
    let mut copied = 0;
    let mut at = 0;
    while let Some(offset) = value[at..].find('&') {
        let start = at + offset;
        let mut end = start + 1;
        let numeric = bytes.get(end) == Some(&b'#');
        if numeric {
            end += 1;
            if matches!(bytes.get(end), Some(b'x' | b'X')) && bytes.get(end + 1).is_some_and(u8::is_ascii_hexdigit) {
                end += 1;
                while bytes.get(end).is_some_and(u8::is_ascii_hexdigit) {
                    end += 1;
                }
            } else if bytes.get(end).is_some_and(u8::is_ascii_digit) {
                while bytes.get(end).is_some_and(u8::is_ascii_digit) {
                    end += 1;
                }
            } else {
                at = start + 1;
                continue;
            }
        } else if bytes.get(end).is_some_and(u8::is_ascii_alphabetic) {
            while bytes.get(end).is_some_and(u8::is_ascii_alphanumeric) {
                end += 1;
            }
        } else {
            at = start + 1;
            continue;
        }
        if matches!(bytes.get(end), Some(b';' | b'=')) {
            end += 1;
        }
        let reference = &value[start..end];
        if numeric || (!reference.ends_with('=') && NAMED_ENTITIES.get(&reference[1..]).is_some()) {
            out.push_str(&value[copied..start]);
            out.push_str(&unescape_reference(reference));
            copied = end;
        }
        at = end;
    }
    out.push_str(&value[copied..]);
    out
}

/// Python `str.lower()` (tag and attribute names).
fn py_lower(text: &str) -> String {
    if text.is_ascii() {
        text.to_ascii_lowercase()
    } else {
        text.to_lowercase()
    }
}

struct Parser<'a> {
    raw: &'a str,
    s: &'a [u8],
    out: Builder,
    cdata: Option<String>,
    escapable: bool,
}

impl<'a> Parser<'a> {
    fn n(&self) -> usize {
        self.s.len()
    }

    fn starttag_open(&self, i: usize) -> bool {
        self.s.get(i) == Some(&b'<') && self.s.get(i + 1).is_some_and(u8::is_ascii_alphabetic)
    }

    /// `locatetagend.match(rawdata, p).end()` (`p` at the tag name).
    fn locate_tag_end(&self, mut p: usize) -> usize {
        let (s, n) = (self.s, self.n());
        p += 1;
        while p < n && !(hws(s[p]) || s[p] == b'/' || s[p] == b'>') {
            p += 1;
        }
        while p < n && (hws(s[p]) || s[p] == b'/') {
            p += 1;
        }
        loop {
            if p >= n || !(matches!(s[p - 1], b'\'' | b'"' | b'/') || hws(s[p - 1])) {
                break;
            }
            if hws(s[p]) || s[p] == b'/' || s[p] == b'>' {
                break;
            }
            p += 1;
            while p < n && !(hws(s[p]) || matches!(s[p], b'/' | b'=' | b'>')) {
                p += 1;
            }
            if let Some((_, after)) = self.attr_value(p) {
                p = after;
            }
            while p < n && (hws(s[p]) || s[p] == b'/') {
                p += 1;
            }
        }
        if p < n && s[p] == b'>' {
            p += 1;
        }
        p
    }

    /// The optional `[\t\n\r\f ]*=[\t\n\r\f ]*('[^']*'|"[^"]*"|(?!['"])[^>\t\n\r\f ]*)`
    /// group at `p`: (value range as written, end). An unterminated quote
    /// backtracks to an empty bare value before the last whitespace after
    /// `=`, or fails when `=` is followed directly by the quote.
    fn attr_value(&self, p: usize) -> Option<((usize, usize), usize)> {
        let (s, n) = (self.s, self.n());
        let mut q = p;
        while q < n && hws(s[q]) {
            q += 1;
        }
        if q >= n || s[q] != b'=' {
            return None;
        }
        q += 1;
        let after_equals = q;
        while q < n && hws(s[q]) {
            q += 1;
        }
        if q < n && (s[q] == b'\'' || s[q] == b'"') {
            if let Some(close) = s[q + 1..].iter().position(|&byte| byte == s[q]) {
                let end = q + 1 + close + 1;
                return Some(((q, end), end));
            }
            if q > after_equals {
                return Some(((q - 1, q - 1), q - 1));
            }
            return None;
        }
        let start = q;
        while q < n && !(hws(s[q]) || s[q] == b'>') {
            q += 1;
        }
        Some(((start, q), q))
    }

    /// `tagfind_tolerant.match(rawdata, p)`: (name end, match end).
    fn tagfind(&self, p: usize) -> (usize, usize) {
        let (s, n) = (self.s, self.n());
        let mut q = p + 1;
        while q < n && !(hws(s[q]) || s[q] == b'/' || s[q] == b'>') {
            q += 1;
        }
        let name_end = q;
        (name_end, self.skip_space_or_slash(q))
    }

    /// `(?:[\t\n\r\f ]|/(?!>))*`
    fn skip_space_or_slash(&self, mut q: usize) -> usize {
        let (s, n) = (self.s, self.n());
        while q < n && (hws(s[q]) || (s[q] == b'/' && s.get(q + 1) != Some(&b'>'))) {
            q += 1;
        }
        q
    }

    fn parse_starttag(&mut self, i: usize) -> Option<usize> {
        let endpos = self.locate_tag_end(i + 1);
        if self.s[endpos - 1] != b'>' {
            return None;
        }
        let (name_end, mut k) = self.tagfind(i + 1);
        let tag = py_lower(&self.raw[i + 1..name_end]);
        let mut attrs: Vec<(Box<str>, Box<str>)> = Vec::new();
        while k < endpos {
            let s = self.s;
            // attrfind_tolerant: lookbehind, then a name.
            if !(matches!(s[k - 1], b'\'' | b'"' | b'/') || hws(s[k - 1])) || hws(s[k]) || s[k] == b'/' || s[k] == b'>' {
                break;
            }
            let mut q = k + 1;
            while q < s.len() && !(hws(s[q]) || matches!(s[q], b'/' | b'=' | b'>')) {
                q += 1;
            }
            let name = py_lower(&self.raw[k..q]);
            let value = match self.attr_value(q) {
                None => None,
                Some(((vs, ve), after)) => {
                    q = after;
                    let mut text = &self.raw[vs..ve];
                    if text.len() >= 2 && ((text.starts_with('\'') && text.ends_with('\'')) || (text.starts_with('"') && text.ends_with('"'))) {
                        text = &text[1..text.len() - 1];
                    }
                    Some(if text.is_empty() { String::new() } else { unescape_attribute(text) })
                }
            };
            k = self.skip_space_or_slash(q);
            if kept_attribute(&name) {
                let value = value.unwrap_or_default();
                match attrs.iter_mut().find(|(key, _)| **key == *name) {
                    Some(slot) => slot.1 = value.into_boxed_str(),
                    None => attrs.push((name.into_boxed_str(), value.into_boxed_str())),
                }
            }
        }
        let end = crate::pychar::py_strip(&self.raw[k..endpos]);
        if end != ">" && end != "/>" {
            self.out.data(&self.raw[i..endpos]);
            return Some(endpos);
        }
        if end.ends_with("/>") {
            self.out.handle_starttag(&tag, attrs, false);
            self.out.pop_to(&tag);
        } else {
            self.out.handle_starttag(&tag, attrs, true);
            match tag.as_str() {
                "script" | "style" | "xmp" | "iframe" | "noembed" | "noframes" | "plaintext" => {
                    self.cdata = Some(tag);
                    self.escapable = false;
                }
                "textarea" | "title" => {
                    self.cdata = Some(tag);
                    self.escapable = true;
                }
                _ => {}
            }
        }
        Some(endpos)
    }

    fn parse_endtag(&mut self, i: usize) -> Option<usize> {
        let s = self.s;
        if !s[i + 2..].contains(&b'>') {
            return None;
        }
        if !s.get(i + 2).is_some_and(u8::is_ascii_alphabetic) {
            if s.get(i + 2) == Some(&b'>') {
                return Some(i + 3);
            }
            return self.parse_bogus_comment(i);
        }
        let j = self.locate_tag_end(i + 2);
        if s[j - 1] != b'>' {
            return None;
        }
        let (name_end, _) = self.tagfind(i + 2);
        let tag = py_lower(&self.raw[i + 2..name_end]);
        self.out.handle_endtag(&tag);
        self.cdata = None;
        self.escapable = true;
        Some(j)
    }

    fn parse_bogus_comment(&mut self, i: usize) -> Option<usize> {
        let pos = i + 2 + self.s[i + 2..].iter().position(|&byte| byte == b'>')?;
        let data = &self.raw[i + 2..pos];
        self.out.non_text(data);
        Some(pos + 1)
    }

    fn parse_comment(&mut self, i: usize) -> Option<usize> {
        let s = self.s;
        // commentclose `--!?>` searched from i+4, else commentabruptclose `-?>` at i+4.
        let mut at = i + 4;
        let mut found = None;
        while let Some(offset) = s[at.min(s.len())..].windows(2).position(|pair| pair == b"--") {
            let dash = at + offset;
            if s.get(dash + 2) == Some(&b'>') {
                found = Some((dash, dash + 3));
                break;
            }
            if s.get(dash + 2) == Some(&b'!') && s.get(dash + 3) == Some(&b'>') {
                found = Some((dash, dash + 4));
                break;
            }
            at = dash + 1;
        }
        if found.is_none() {
            if s.get(i + 4) == Some(&b'>') {
                found = Some((i + 4, i + 5));
            } else if s.get(i + 4) == Some(&b'-') && s.get(i + 5) == Some(&b'>') {
                found = Some((i + 4, i + 6));
            }
        }
        let (start, end) = found?;
        let data = &self.raw[i + 4..start];
        self.out.non_text(data);
        Some(end)
    }

    fn parse_html_declaration(&mut self, i: usize) -> Option<usize> {
        let s = self.s;
        if s[i..].starts_with(b"<!--") {
            return self.parse_comment(i);
        }
        if s[i..].starts_with(b"<![CDATA[") {
            let close = i + 9 + s[i + 9..].windows(3).position(|w| w == b"]]>")?;
            let data = &self.raw[i + 3..close];
            self.out.unknown_decl(data);
            return Some(close + 3);
        }
        if s.len() >= i + 9 && s[i..i + 9].eq_ignore_ascii_case(b"<!doctype") {
            let gt = i + 9 + s[i + 9..].iter().position(|&byte| byte == b'>')?;
            let data = &self.raw[i + 2..gt];
            self.out.non_text(data);
            return Some(gt + 1);
        }
        self.parse_bogus_comment(i)
    }

    fn parse_pi(&mut self, i: usize) -> Option<usize> {
        let gt = i + 2 + self.s[i + 2..].iter().position(|&byte| byte == b'>')?;
        let data = &self.raw[i + 2..gt];
        self.out.non_text(data);
        Some(gt + 1)
    }

    /// The raw-text `interesting` search: `</elem(?=[\t\n\r\f />])` (ASCII,
    /// IGNORECASE), plus `&` when escapable; `\z` for `plaintext`.
    fn cdata_search(&self, i: usize, elem: &str) -> Option<usize> {
        let s = self.s;
        if elem == "plaintext" {
            return Some(s.len());
        }
        let name = elem.as_bytes();
        let mut at = i;
        while at < s.len() {
            let next = s[at..].iter().position(|&byte| byte == b'<' || (self.escapable && byte == b'&'))? + at;
            if s[next] == b'&' {
                return Some(next);
            }
            if s.get(next + 1) == Some(&b'/')
                && s.len() >= next + 2 + name.len()
                && s[next + 2..next + 2 + name.len()].eq_ignore_ascii_case(name)
                && s.get(next + 2 + name.len()).is_some_and(|&byte| hws(byte) || byte == b'/' || byte == b'>')
            {
                return Some(next);
            }
            at = next + 1;
        }
        None
    }

    fn goahead(&mut self) {
        let n = self.n();
        let mut i = 0;
        while i < n {
            let j = match self.cdata.clone() {
                Some(elem) => match self.cdata_search(i, &elem) {
                    Some(j) => j,
                    None => break,
                },
                None => self.s[i..].iter().position(|&byte| byte == b'<' || byte == b'&').map_or(n, |at| i + at),
            };
            if i < j {
                self.out.data(&self.raw[i..j]);
            }
            i = j;
            if i == n {
                break;
            }
            let s = self.s;
            if s[i] == b'<' {
                let k = if self.starttag_open(i) {
                    self.parse_starttag(i)
                } else if s[i..].starts_with(b"</") {
                    self.parse_endtag(i)
                } else if s[i..].starts_with(b"<!--") {
                    self.parse_comment(i)
                } else if s[i..].starts_with(b"<?") {
                    self.parse_pi(i)
                } else if s[i..].starts_with(b"<!") {
                    self.parse_html_declaration(i)
                } else {
                    self.out.data("<");
                    Some(i + 1)
                };
                i = match k {
                    Some(k) => k,
                    None => {
                        self.incomplete(i);
                        n
                    }
                };
            } else if s[i..].starts_with(b"&#") {
                // charref `&#(?:[0-9]+|[xX][0-9a-fA-F]+)[^0-9a-fA-F]`
                let mut q = i + 2;
                let hex = matches!(s.get(q), Some(b'x' | b'X'));
                if hex {
                    q += 1;
                }
                let digits_start = q;
                while q < n && (if hex { s[q].is_ascii_hexdigit() } else { s[q].is_ascii_digit() }) {
                    q += 1;
                }
                let has_digits = q > digits_start;
                if has_digits && q < n && !s[q].is_ascii_hexdigit() {
                    let name = &self.raw[i + 2..q];
                    self.out.handle_charref(name);
                    i = if s[q] == b';' { q + 1 } else { q };
                    continue;
                }
                // incomplete_charref `&#(?:[0-9]|[xX][0-9a-fA-F])`
                let incomplete = s.get(i + 2).is_some_and(u8::is_ascii_digit)
                    || (matches!(s.get(i + 2), Some(b'x' | b'X')) && s.get(i + 3).is_some_and(u8::is_ascii_hexdigit));
                if incomplete {
                    let rest = &self.raw[i + 2..];
                    self.out.handle_charref(rest);
                    i = n;
                    break;
                } else if i + 3 < n {
                    self.out.data("&#");
                    i += 2;
                } else {
                    break;
                }
            } else {
                // entityref `&([a-zA-Z][-.a-zA-Z0-9]*)[^a-zA-Z0-9]`
                if s.get(i + 1).is_some_and(u8::is_ascii_alphabetic) {
                    let mut q = i + 2;
                    while q < n && (s[q].is_ascii_alphanumeric() || s[q] == b'-' || s[q] == b'.') {
                        q += 1;
                    }
                    // At the end of the input the regex backtracks to the last
                    // `-` or `.` in the name, which then serves as the terminator.
                    let terminator = if q < n { Some(q) } else { (i + 2..q).rev().find(|&at| matches!(s[at], b'-' | b'.')) };
                    if let Some(q) = terminator {
                        let name = &self.raw[i + 1..q];
                        self.out.handle_entityref(name);
                        i = if s[q] == b';' { q + 1 } else { q };
                        continue;
                    }
                    // incomplete `&[a-zA-Z#]`: the rest is the name.
                    let rest = &self.raw[i + 1..];
                    self.out.handle_entityref(rest);
                    i = n;
                    break;
                } else if i + 1 < n {
                    self.out.data("&");
                    i += 1;
                } else {
                    break;
                }
            }
        }
        if i < n {
            self.out.data(&self.raw[i..n]);
        }
    }

    /// goahead's `k < 0` branch with `end=True`: the rest of the input is
    /// consumed (as a comment, declaration, or nothing).
    fn incomplete(&mut self, i: usize) {
        let s = self.s;
        let n = s.len();
        if self.starttag_open(i) {
            return;
        }
        if s[i..].starts_with(b"</") {
            if i + 2 == n {
                self.out.data("</");
            } else if s.get(i + 2).is_some_and(u8::is_ascii_alphabetic) {
            } else {
                let data = &self.raw[i + 2..];
                self.out.non_text(data);
            }
        } else if s[i..].starts_with(b"<!--") {
            let mut j = n;
            for suffix in [&b"--!"[..], b"--", b"-"] {
                if n >= i + 4 + suffix.len() && s.ends_with(suffix) {
                    j -= suffix.len();
                    break;
                }
            }
            let data = &self.raw[i + 4..j];
            self.out.non_text(data);
        } else if s[i..].starts_with(b"<![CDATA[") {
            let data = &self.raw[i + 3..];
            self.out.unknown_decl(data);
        } else if s[i..].starts_with(b"<!") || s[i..].starts_with(b"<?") {
            // A doctype, other declaration or processing instruction: none is text.
            let data = &self.raw[i + 2..];
            self.out.non_text(data);
        }
    }
}

/// Parse `html` as `BeautifulSoup(html, "html.parser")` does.
pub fn parse(html: &str) -> Tree {
    let builder = Builder {
        nodes: vec![Node::Element(Element { name: "[document]".into(), parent: 0, end: 0, attrs: Vec::new() })],
        text: String::new(),
        stack: vec![0],
        pending: String::new(),
        has_pending: false,
        preserve: 0,
        special: 0,
        already_closed: Vec::new(),
    };
    let mut parser = Parser { raw: html, s: html.as_bytes(), out: builder, cdata: None, escapable: true };
    parser.goahead();
    let mut out = parser.out;
    out.end_data(None);
    while out.stack.len() > 1 {
        out.pop();
    }
    let total = out.nodes.len() as u32;
    if let Node::Element(root) = &mut out.nodes[0] {
        root.end = total;
    }
    Tree { nodes: out.nodes, text: out.text }
}

/// The tree as canonical JSON, for comparison with BeautifulSoup's
/// (scripts/fa_ingest_html_parity.py `fuzz`): a pre-order list of
/// `["S",name,[[k,v],...]]` (kept attributes in first-seen order), `["E"]`
/// when an element closes, and `["D",text,plain]` for each string.
pub fn dump_json(tree: &Tree) -> String {
    let mut out = String::from("[");
    let mut closers: Vec<usize> = Vec::new();
    let mut first = true;
    let mut item = |out: &mut String| {
        if !first {
            out.push(',');
        }
        first = false;
    };
    for idx in 1..tree.nodes.len() {
        while closers.last().is_some_and(|&end| idx >= end) {
            closers.pop();
            item(&mut out);
            out.push_str("[\"E\"]");
        }
        item(&mut out);
        match &tree.nodes[idx] {
            Node::Element(element) => {
                out.push_str("[\"S\",");
                crate::canon::write_str(&mut out, &element.name);
                out.push_str(",[");
                for (i, (key, value)) in element.attrs.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    out.push('[');
                    crate::canon::write_str(&mut out, key);
                    out.push(',');
                    crate::canon::write_str(&mut out, value);
                    out.push(']');
                }
                out.push_str("]]");
                closers.push(element.end as usize);
            }
            Node::Text { start, len, plain } => {
                out.push_str("[\"D\",");
                crate::canon::write_str(&mut out, &tree.text[*start as usize..(*start + *len) as usize]);
                out.push_str(if *plain { ",true]" } else { ",false]" });
            }
        }
    }
    while closers.pop().is_some() {
        item(&mut out);
        out.push_str("[\"E\"]");
    }
    out.push(']');
    out
}
